from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src.models.base import FormaPagamento
from src.schemas.financeiro import CondicaoPagamentoDTO, LancamentoFinanceiroVisaoDTO
from src.schemas.vendas import eh_pagamento_a_vista

FORMAS_PAGAMENTO_OS_VALIDAS: frozenset[FormaPagamento] = frozenset(
    {
        FormaPagamento.DINHEIRO,
        FormaPagamento.PIX,
        FormaPagamento.CARTAO_DEBITO,
        FormaPagamento.CARTAO_CREDITO,
        FormaPagamento.BOLETO,
        FormaPagamento.CREDIARIO,
    }
)


def _limpar_opcional(valor: Optional[str]) -> Optional[str]:
    if valor is None:
        return None
    limpo = valor.strip()
    return limpo if limpo else None


def _converter_decimal_nao_negativo(valor: object, nome_campo: str = "Valor") -> Decimal:
    if isinstance(valor, bool):
        raise ValueError(f"{nome_campo} inválido.")
    if isinstance(valor, float):
        valor = str(valor)
    try:
        dec = Decimal(str(valor)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"{nome_campo} monetário inválido.") from exc
    if dec < Decimal("0.00"):
        raise ValueError(f"{nome_campo} não pode ser negativo.")
    return dec


class AberturaOSDTO(BaseModel):
    """Contrato de recepção e abertura de Ordem de Serviço (RN-OFI-01 / RN-OFI-02)."""

    cliente_id: uuid.UUID
    bicicleta_id: uuid.UUID
    mecanico_id: uuid.UUID
    problema_relatado: str
    previsao_entrega: Optional[datetime] = None
    observacoes: Optional[str] = None

    @field_validator("problema_relatado")
    @classmethod
    def validar_problema(cls, v: str) -> str:
        limpo = (v or "").strip()
        if len(limpo) < 5:
            raise ValueError(
                "Descreva o problema relatado pelo cliente (mínimo de 5 caracteres)."
            )
        return limpo

    @field_validator("observacoes")
    @classmethod
    def limpar_obs(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)


class AtualizarDiagnosticoOSDTO(BaseModel):
    """Atualização técnica de diagnóstico, observações, previsão ou mecânico responsável."""

    diagnostico_tecnico: Optional[str] = None
    observacoes: Optional[str] = None
    previsao_entrega: Optional[datetime] = None
    mecanico_id: Optional[uuid.UUID] = None

    @field_validator("diagnostico_tecnico", "observacoes")
    @classmethod
    def limpar_textos(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)


class ItemServicoOSWriteDTO(BaseModel):
    """Inclusão de mão de obra na Ordem de Serviço (preço obtido de servico.preco_base)."""

    servico_id: uuid.UUID
    quantidade: int = 1
    observacao: Optional[str] = None

    @field_validator("quantidade")
    @classmethod
    def validar_quantidade(cls, v: int) -> int:
        if isinstance(v, bool) or int(v) <= 0:
            raise ValueError("A quantidade do serviço deve ser um inteiro maior que zero.")
        return int(v)

    @field_validator("observacao")
    @classmethod
    def limpar_observacao(cls, v: Optional[str]) -> Optional[str]:
        limpo = _limpar_opcional(v)
        if limpo and len(limpo) > 255:
            return limpo[:255]
        return limpo


class ItemPecaOSWriteDTO(BaseModel):
    """Inclusão de peça unitária (REVENDA) na Ordem de Serviço (RN-OFI-03 / RN-CAD-04)."""

    produto_id: uuid.UUID
    quantidade: int = 1

    @field_validator("quantidade")
    @classmethod
    def validar_quantidade(cls, v: int) -> int:
        if isinstance(v, bool) or int(v) <= 0:
            raise ValueError("A quantidade da peça deve ser um inteiro maior que zero.")
        return int(v)


class TransicaoStatusOSDTO(BaseModel):
    """Observação opcional de auditoria ao avançar etapa da OS (RN-OFI-06)."""

    observacao: Optional[str] = None

    @field_validator("observacao")
    @classmethod
    def limpar_obs(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)


class EntregaOSDTO(BaseModel):
    """Contrato para encerramento e faturamento da OS no status ENTREGUE (RN-OFI-05)."""

    desconto: Decimal = Decimal("0.00")
    condicao_pagamento: CondicaoPagamentoDTO = Field(
        default_factory=lambda: CondicaoPagamentoDTO(forma_pagamento=FormaPagamento.PIX)
    )
    observacoes_financeiras: Optional[str] = None

    @field_validator("desconto", mode="before")
    @classmethod
    def validar_desconto(cls, v: object) -> Decimal:
        if v is None or v == "":
            return Decimal("0.00")
        return _converter_decimal_nao_negativo(v, "O desconto")

    @field_validator("observacoes_financeiras")
    @classmethod
    def limpar_obs(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)

    @model_validator(mode="after")
    def validar_modalidade_pagamento(self) -> "EntregaOSDTO":
        forma = self.condicao_pagamento.forma_pagamento
        if forma is None:
            raise ValueError("Selecione a forma de pagamento para entregar e faturar a OS.")
        if forma not in FORMAS_PAGAMENTO_OS_VALIDAS:
            permitidas = ", ".join(sorted(f.value for f in FORMAS_PAGAMENTO_OS_VALIDAS))
            raise ValueError(
                f"Forma de pagamento '{forma.value}' não permitida para OS. "
                f"Opções válidas: {permitidas}."
            )
        if eh_pagamento_a_vista(forma) and self.condicao_pagamento.total_parcelas != 1:
            raise ValueError(
                "Pagamentos à vista (Dinheiro, PIX ou Cartão de Débito) exigem parcela única (1x)."
            )
        return self


class CancelamentoOSDTO(BaseModel):
    """Justificativa obrigatória para cancelamento ou estorno de Ordem de Serviço."""

    motivo: str

    @field_validator("motivo")
    @classmethod
    def validar_motivo(cls, v: str) -> str:
        limpo = (v or "").strip()
        if len(limpo) < 5:
            raise ValueError(
                "Informe o motivo do cancelamento/estorno da OS (mínimo de 5 caracteres)."
            )
        return limpo


class ResumoOficinaDTO(BaseModel):
    """Indicadores operacionais da fila e produção da Oficina."""

    aguardando_fila: int
    em_manutencao: int
    prontas_retirada: int
    entregues_mes: int
    receita_entregues_mes: Decimal


class OSServicoVisaoDTO(BaseModel):
    """Projeção de serviço de mão de obra aplicado na OS."""

    id: uuid.UUID
    servico_id: uuid.UUID
    servico_codigo: str
    servico_nome: str
    tempo_estimado_min: Optional[int]
    quantidade: int
    preco_unitario: Decimal
    subtotal: Decimal
    observacao: Optional[str]


class OSPecaVisaoDTO(BaseModel):
    """Projeção de peça unitária vinculada à OS respeitando sigilo de custo (RN-AUTH-02)."""

    id: uuid.UUID
    produto_id: uuid.UUID
    produto_sku: str
    produto_nome: str
    produto_unidade: str
    estoque_atual_produto: int
    quantidade: int
    preco_unitario: Decimal
    subtotal: Decimal
    estoque_baixado: bool
    custo_unitario_momento: Optional[Decimal] = None


class OSHistoricoVisaoDTO(BaseModel):
    """Linha imutável de transição de status para auditoria de SLA (RN-OFI-06)."""

    id: uuid.UUID
    status_anterior: Optional[str]
    status_novo: str
    usuario_nome: str
    observacao: Optional[str]
    criado_em: datetime


class OrdemServicoVisaoDTO(BaseModel):
    """Projeção resumida para listagens paginadas de Ordens de Serviço."""

    id: uuid.UUID
    codigo: str
    cliente_id: uuid.UUID
    cliente_nome: str
    cliente_documento: Optional[str]
    bicicleta_id: uuid.UUID
    bicicleta_descricao: str
    mecanico_id: uuid.UUID
    mecanico_nome: str
    aberto_por_nome: str
    entregue_por_nome: Optional[str]
    status: str
    problema_relatado: str
    diagnostico_tecnico: Optional[str]
    observacoes: Optional[str]
    valor_servicos: Decimal
    valor_pecas: Decimal
    subtotal_bruto: Decimal
    desconto: Decimal
    percentual_desconto: Decimal
    valor_total: Decimal
    forma_pagamento: Optional[str]
    numero_parcelas: int
    qtd_servicos: int
    qtd_pecas: int
    tempo_estimado_total_min: int
    previsao_entrega: Optional[datetime]
    criado_em: datetime
    aprovada_em: Optional[datetime]
    iniciada_manutencao_em: Optional[datetime]
    pronta_em: Optional[datetime]
    entregue_em: Optional[datetime]
    cancelada_em: Optional[datetime]
    motivo_cancelamento: Optional[str]
    custo_pecas_congelado: Optional[Decimal] = None
    margem_bruta_os: Optional[Decimal] = None


class OrdemServicoDetalheDTO(OrdemServicoVisaoDTO):
    """Visão completa da Ordem de Serviço com itens, SLA e títulos financeiros."""

    cliente_telefone: Optional[str] = None
    cliente_email: Optional[str] = None
    bicicleta_aro: Optional[str] = None
    bicicleta_cor: Optional[str] = None
    bicicleta_numero_serie: Optional[str] = None
    servicos: list[OSServicoVisaoDTO]
    pecas: list[OSPecaVisaoDTO]
    historico: list[OSHistoricoVisaoDTO]
    parcelas: list[LancamentoFinanceiroVisaoDTO]
