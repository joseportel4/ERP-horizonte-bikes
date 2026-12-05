from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src.models.base import FormaPagamento
from src.schemas.financeiro import CondicaoPagamentoDTO, LancamentoFinanceiroVisaoDTO

FORMAS_PAGAMENTO_VENDA_VALIDAS: frozenset[FormaPagamento] = frozenset(
    {
        FormaPagamento.DINHEIRO,
        FormaPagamento.PIX,
        FormaPagamento.CARTAO_DEBITO,
        FormaPagamento.CARTAO_CREDITO,
        FormaPagamento.BOLETO,
        FormaPagamento.CREDIARIO,
    }
)

FORMAS_PAGAMENTO_A_VISTA: frozenset[FormaPagamento] = frozenset(
    {
        FormaPagamento.DINHEIRO,
        FormaPagamento.PIX,
        FormaPagamento.CARTAO_DEBITO,
    }
)


def eh_pagamento_a_vista(forma: FormaPagamento | str) -> bool:
    """Retorna True se a modalidade exige liquidação imediata à vista (RN-VEN-02 / RN-VEN-04)."""
    valor = forma.value if isinstance(forma, FormaPagamento) else str(forma)
    return valor in {f.value for f in FORMAS_PAGAMENTO_A_VISTA}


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


class ItemVendaWriteDTO(BaseModel):
    """Item comercial de orçamento ou venda (preço de tabela obtido do catálogo — RN-VEN-03)."""

    produto_id: uuid.UUID
    quantidade: int

    @field_validator("quantidade")
    @classmethod
    def validar_quantidade(cls, v: int) -> int:
        if isinstance(v, bool) or int(v) <= 0:
            raise ValueError("A quantidade vendida deve ser um inteiro maior que zero.")
        return int(v)


class VendaOrcamentoWriteDTO(BaseModel):
    """Contrato para criação ou edição de orçamento / venda de balcão (RN-VEN-01 a RN-VEN-06)."""

    cliente_id: Optional[uuid.UUID] = None
    vendedor_id: Optional[uuid.UUID] = None
    desconto: Decimal = Decimal("0.00")
    observacoes: Optional[str] = None
    itens: list[ItemVendaWriteDTO]

    @field_validator("desconto", mode="before")
    @classmethod
    def validar_desconto(cls, v: object) -> Decimal:
        if v is None or v == "":
            return Decimal("0.00")
        return _converter_decimal_nao_negativo(v, "O desconto")

    @field_validator("observacoes")
    @classmethod
    def limpar_observacoes(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)

    @model_validator(mode="after")
    def validar_e_consolidar_itens(self) -> "VendaOrcamentoWriteDTO":
        if not self.itens:
            raise ValueError("A venda/orçamento deve possuir ao menos 1 item.")

        agrupados: dict[uuid.UUID, ItemVendaWriteDTO] = {}
        for item in self.itens:
            existente = agrupados.get(item.produto_id)
            if existente is None:
                agrupados[item.produto_id] = item
            else:
                agrupados[item.produto_id] = ItemVendaWriteDTO(
                    produto_id=item.produto_id,
                    quantidade=existente.quantidade + item.quantidade,
                )

        self.itens = list(agrupados.values())
        return self


class ConclusaoVendaDTO(BaseModel):
    """Contrato para faturar/concluir uma venda ou orçamento existente (RN-VEN-02 / RN-VEN-04)."""

    cliente_id: Optional[uuid.UUID] = None
    desconto: Optional[Decimal] = None
    condicao_pagamento: CondicaoPagamentoDTO = Field(
        default_factory=lambda: CondicaoPagamentoDTO(forma_pagamento=FormaPagamento.PIX)
    )
    observacoes_financeiras: Optional[str] = None

    @field_validator("desconto", mode="before")
    @classmethod
    def validar_desconto_opcional(cls, v: object) -> Optional[Decimal]:
        if v is None or v == "":
            return None
        return _converter_decimal_nao_negativo(v, "O desconto")

    @field_validator("observacoes_financeiras")
    @classmethod
    def limpar_obs(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)

    @model_validator(mode="after")
    def validar_modalidade_pagamento(self) -> "ConclusaoVendaDTO":
        forma = self.condicao_pagamento.forma_pagamento
        if forma is None:
            raise ValueError("Selecione a forma de pagamento para concluir a venda.")
        if forma not in FORMAS_PAGAMENTO_VENDA_VALIDAS:
            permitidas = ", ".join(sorted(f.value for f in FORMAS_PAGAMENTO_VENDA_VALIDAS))
            raise ValueError(
                f"Forma de pagamento '{forma.value}' não permitida no balcão. "
                f"Opções válidas: {permitidas}."
            )
        if eh_pagamento_a_vista(forma) and self.condicao_pagamento.total_parcelas != 1:
            raise ValueError(
                "Pagamentos à vista (Dinheiro, PIX ou Cartão de Débito) exigem parcela única (1x)."
            )
        return self


class CancelamentoVendaDTO(BaseModel):
    """Justificativa obrigatória para cancelar orçamento ou estornar venda concluída (RN-VEN-05)."""

    motivo: str

    @field_validator("motivo")
    @classmethod
    def validar_motivo(cls, v: str) -> str:
        limpo = (v or "").strip()
        if len(limpo) < 5:
            raise ValueError(
                "Informe o motivo do cancelamento/estorno (mínimo de 5 caracteres)."
            )
        return limpo


class ResumoVendasDTO(BaseModel):
    """Indicadores operacionais da faixa superior da tela de Vendas."""

    orcamentos_abertos: int
    vendas_concluidas_mes: int
    faturamento_mes: Decimal
    ticket_medio_mes: Decimal


class ItemVendaVisaoDTO(BaseModel):
    """Projeção de item de venda/orçamento respeitando sigilo de custo (RN-AUTH-02)."""

    id: uuid.UUID
    produto_id: uuid.UUID
    produto_sku: str
    produto_nome: str
    produto_unidade: str
    estoque_atual_produto: int
    quantidade: int
    preco_unitario: Decimal
    subtotal: Decimal
    custo_unitario_momento: Optional[Decimal] = None
    lucro_bruto_item: Optional[Decimal] = None


class VendaVisaoDTO(BaseModel):
    """Projeção resumida para tabelas paginadas de Vendas e Orçamentos."""

    id: uuid.UUID
    codigo: str
    cliente_id: Optional[uuid.UUID]
    cliente_nome: str
    cliente_documento: Optional[str]
    vendedor_id: uuid.UUID
    vendedor_nome: str
    status: str
    subtotal: Decimal
    desconto: Decimal
    percentual_desconto: Decimal
    valor_total: Decimal
    forma_pagamento: Optional[str]
    numero_parcelas: int
    qtd_itens_distintos: int
    qtd_unidades_total: int
    criado_em: datetime
    concluida_em: Optional[datetime]
    cancelada_em: Optional[datetime]
    motivo_cancelamento: Optional[str]
    observacoes: Optional[str]
    custo_total_momento: Optional[Decimal] = None
    margem_bruta_valor: Optional[Decimal] = None


class VendaDetalheDTO(VendaVisaoDTO):
    """Visão completa da venda/orçamento com itens e títulos financeiros para UI e PDF."""

    cliente_telefone: Optional[str] = None
    cliente_email: Optional[str] = None
    itens: list[ItemVendaVisaoDTO]
    parcelas: list[LancamentoFinanceiroVisaoDTO]
