from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src.models.base import FormaPagamento, TipoFinanceiro


def _limpar_opcional(valor: Optional[str]) -> Optional[str]:
    if valor is None:
        return None
    limpo = valor.strip()
    return limpo if limpo else None


def _converter_valor_positivo(valor: object, nome_campo: str = "Valor") -> Decimal:
    if isinstance(valor, bool):
        raise ValueError(f"{nome_campo} inválido.")
    if isinstance(valor, float):
        valor = str(valor)
    try:
        dec = Decimal(str(valor)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"{nome_campo} monetário inválido.") from exc
    if dec <= Decimal("0.00"):
        raise ValueError(f"{nome_campo} deve ser maior que zero.")
    return dec


class CondicaoPagamentoDTO(BaseModel):
    """Parâmetros para geração exata de 1..N parcelas em Decimal (RN-GER-03 / RN-FIN-01)."""

    total_parcelas: int = 1
    primeiro_vencimento: date = Field(default_factory=date.today)
    intervalo_dias: int = 30
    forma_pagamento: Optional[FormaPagamento] = None
    vencimentos_personalizados: Optional[list[date]] = None

    @field_validator("total_parcelas")
    @classmethod
    def validar_total_parcelas(cls, v: int) -> int:
        if isinstance(v, bool) or int(v) < 1 or int(v) > 24:
            raise ValueError("O número de parcelas deve estar entre 1 e 24.")
        return int(v)

    @field_validator("intervalo_dias")
    @classmethod
    def validar_intervalo(cls, v: int) -> int:
        if isinstance(v, bool) or int(v) < 0 or int(v) > 365:
            raise ValueError("O intervalo entre parcelas deve estar entre 0 e 365 dias.")
        return int(v)

    @model_validator(mode="after")
    def validar_consistencia_datas(self) -> "CondicaoPagamentoDTO":
        if self.vencimentos_personalizados is not None:
            if len(self.vencimentos_personalizados) != self.total_parcelas:
                raise ValueError(
                    "A lista de vencimentos personalizados deve ter o mesmo tamanho do total de parcelas."
                )
            if list(self.vencimentos_personalizados) != sorted(self.vencimentos_personalizados):
                raise ValueError(
                    "As datas de vencimento das parcelas devem estar em ordem cronológica."
                )
        elif self.total_parcelas > 1 and self.intervalo_dias < 1:
            raise ValueError(
                "Para parcelamentos acima de 1 vez, o intervalo entre parcelas deve ser de ao menos 1 dia."
            )
        return self


class ParcelaCalculadaDTO(BaseModel):
    """Parcela individual pré-calculada sem perda de centavos."""

    numero_parcela: int
    total_parcelas: int
    valor_original: Decimal
    data_vencimento: date


class CategoriaFinanceiraWriteDTO(BaseModel):
    """Cadastro ou edição de categoria do plano de contas simplificado."""

    nome: str
    tipo: TipoFinanceiro

    @field_validator("nome")
    @classmethod
    def validar_nome(cls, v: str) -> str:
        limpo = (v or "").strip()
        if len(limpo) < 3:
            raise ValueError("O nome da categoria financeira deve ter ao menos 3 caracteres.")
        if len(limpo) > 100:
            raise ValueError("O nome da categoria financeira deve ter no máximo 100 caracteres.")
        return limpo


class LancamentoManualWriteDTO(BaseModel):
    """
    RN-FIN-02: Registro de despesa ou receita operacional avulsa (origem = MANUAL),
    suportando parcelamento a vencer (PENDENTE) ou liquidação imediata à vista (PAGO).
    """

    categoria_financeira_id: uuid.UUID
    tipo: TipoFinanceiro
    descricao: str
    valor_total: Decimal
    data_competencia: date = Field(default_factory=date.today)
    condicao_pagamento: CondicaoPagamentoDTO = Field(default_factory=CondicaoPagamentoDTO)
    liquidar_imediatamente: bool = False
    data_pagamento: Optional[date] = None
    observacoes: Optional[str] = None

    @field_validator("descricao")
    @classmethod
    def validar_descricao(cls, v: str) -> str:
        limpo = (v or "").strip()
        if len(limpo) < 3:
            raise ValueError("A descrição do lançamento deve ter ao menos 3 caracteres.")
        if len(limpo) > 200:
            return limpo[:200]
        return limpo

    @field_validator("valor_total", mode="before")
    @classmethod
    def validar_valor_total(cls, v: object) -> Decimal:
        return _converter_valor_positivo(v, "O valor do lançamento")

    @field_validator("observacoes")
    @classmethod
    def limpar_obs(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)

    @model_validator(mode="after")
    def validar_regras_liquidacao_imediata(self) -> "LancamentoManualWriteDTO":
        if self.liquidar_imediatamente:
            if self.condicao_pagamento.total_parcelas != 1:
                raise ValueError(
                    "A liquidação imediata no ato do lançamento exige parcela única (1x)."
                )
            if self.condicao_pagamento.forma_pagamento is None:
                raise ValueError(
                    "Selecione a forma de pagamento para liquidar o lançamento imediatamente."
                )
            dt_pag = self.data_pagamento or self.data_competencia
            if dt_pag > date.today():
                raise ValueError(
                    "A data de pagamento/recebimento de um título já liquidado não pode ser futura."
                )
            self.data_pagamento = dt_pag
        return self


class LiquidacaoTituloDTO(BaseModel):
    """
    RN-FIN-03: Baixa financeira de título PENDENTE -> PAGO preservando valor_original.
    """

    valor_pago: Decimal
    data_pagamento: date = Field(default_factory=date.today)
    forma_pagamento: FormaPagamento
    observacoes: Optional[str] = None

    @field_validator("valor_pago", mode="before")
    @classmethod
    def validar_valor_pago(cls, v: object) -> Decimal:
        return _converter_valor_positivo(v, "O valor pago/recebido")

    @field_validator("data_pagamento")
    @classmethod
    def validar_data_nao_futura(cls, v: date) -> date:
        if v > date.today():
            raise ValueError(
                "A data de pagamento/recebimento não pode ser posterior à data de hoje."
            )
        return v

    @field_validator("observacoes")
    @classmethod
    def limpar_obs(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)


class CancelamentoLancamentoManualDTO(BaseModel):
    """Justificativa obrigatória para cancelar ou estornar lançamento financeiro MANUAL."""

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


class LancamentoFinanceiroVisaoDTO(BaseModel):
    """Projeção completa de leitura de títulos financeiros (Contas a Pagar / Receber)."""

    id: uuid.UUID
    categoria_financeira_id: Optional[uuid.UUID] = None
    categoria_nome: str
    tipo: str
    origem: str
    origem_codigo: Optional[str] = None
    descricao: str
    numero_parcela: int
    total_parcelas: int
    valor_original: Decimal
    valor_pago: Optional[Decimal]
    diferenca_liquidacao: Optional[Decimal] = None
    data_competencia: date
    data_vencimento: date
    data_pagamento: Optional[date]
    forma_pagamento: Optional[str]
    status: str
    esta_atrasado: bool
    observacoes: Optional[str]
    usuario_nome: Optional[str] = None
    baixado_por_nome: Optional[str] = None
    criado_em: Optional[datetime] = None


class ResumoFinanceiroPainelDTO(BaseModel):
    """Indicadores executivos de tesouraria para a faixa superior do Módulo Financeiro."""

    saldo_atual_caixa: Decimal
    a_receber_pendente: Decimal
    a_receber_vencido: Decimal
    qtd_receber_vencido: int
    a_pagar_pendente: Decimal
    a_pagar_vencido: Decimal
    qtd_pagar_vencido: int
    receitas_pagas_mes: Decimal
    despesas_pagas_mes: Decimal
    resultado_realizado_mes: Decimal


class LinhaOrigemFluxoDTO(BaseModel):
    """Conciliação financeira agrupada por módulo gerador (VENDA, OS, COMPRA, MANUAL)."""

    origem: str
    entradas_realizadas: Decimal
    saidas_realizadas: Decimal
    a_receber_pendente: Decimal
    a_pagar_pendente: Decimal
    saldo_liquido_realizado: Decimal
    saldo_liquido_projetado: Decimal


class LinhaTemporalFluxoDTO(BaseModel):
    """Ponto diário ou mensal da evolução de Fluxo de Caixa (Realizado vs. Projetado)."""

    periodo: str
    rotulo: str
    entradas_realizadas: Decimal
    saidas_realizadas: Decimal
    a_receber_projetado: Decimal
    a_pagar_projetado: Decimal
    liquido_realizado: Decimal
    liquido_projetado: Decimal
    saldo_acumulado_projetado: Decimal


class FluxoCaixaConsolidadoDTO(BaseModel):
    """Visão analítica consolidada do Fluxo de Caixa em um horizonte de datas."""

    data_inicial: date
    data_final: date
    agrupamento: str
    saldo_inicial_realizado: Decimal
    entradas_realizadas_periodo: Decimal
    saidas_realizadas_periodo: Decimal
    resultado_realizado_periodo: Decimal
    saldo_final_realizado: Decimal
    a_receber_periodo: Decimal
    a_pagar_periodo: Decimal
    resultado_projetado_periodo: Decimal
    saldo_final_projetado: Decimal
    por_origem: list[LinhaOrigemFluxoDTO]
    serie_temporal: list[LinhaTemporalFluxoDTO]
