from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src.models.base import FormaPagamento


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


class LancamentoFinanceiroVisaoDTO(BaseModel):
    """Projeção de leitura de títulos financeiros (Contas a Pagar / Receber)."""

    id: uuid.UUID
    categoria_nome: str
    tipo: str
    origem: str
    origem_codigo: Optional[str] = None
    descricao: str
    numero_parcela: int
    total_parcelas: int
    valor_original: Decimal
    valor_pago: Optional[Decimal]
    data_competencia: date
    data_vencimento: date
    data_pagamento: Optional[date]
    forma_pagamento: Optional[str]
    status: str
    esta_atrasado: bool
    observacoes: Optional[str]
