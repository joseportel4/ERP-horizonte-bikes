from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Literal, Optional

from pydantic import BaseModel, field_validator, model_validator


def _converter_decimal_positivo(valor: object, nome_campo: str) -> Decimal:
    if isinstance(valor, float):
        valor = str(valor)
    try:
        dec = Decimal(str(valor)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"Valor monetário inválido para '{nome_campo}'.") from exc
    if dec <= Decimal("0.00"):
        raise ValueError(f"O campo '{nome_campo}' deve ser maior que zero.")
    return dec


def _validar_motivo_obrigatorio(valor: str, rotulo: str = "Motivo") -> str:
    limpo = (valor or "").strip()
    if len(limpo) < 5:
        raise ValueError(f"{rotulo} obrigatório (informe ao menos 5 caracteres).")
    return limpo


class AjusteInventarioWriteDTO(BaseModel):
    """Contrato para ajuste manual auditado de inventário (RN-EST-03)."""

    produto_id: uuid.UUID
    tipo: Literal["AJUSTE_ENTRADA", "AJUSTE_SAIDA"]
    quantidade: int
    motivo: str
    custo_unitario: Optional[Decimal] = None

    @field_validator("quantidade")
    @classmethod
    def validar_quantidade(cls, v: int) -> int:
        if isinstance(v, bool) or int(v) <= 0:
            raise ValueError("A quantidade do ajuste deve ser um inteiro maior que zero.")
        return int(v)

    @field_validator("motivo")
    @classmethod
    def validar_motivo(cls, v: str) -> str:
        return _validar_motivo_obrigatorio(v, "Justificativa do ajuste")

    @field_validator("custo_unitario", mode="before")
    @classmethod
    def converter_custo(cls, v: object) -> Optional[Decimal]:
        if v is None or v == "":
            return None
        return _converter_decimal_positivo(v, "Custo unitário")

    @model_validator(mode="after")
    def normalizar_custo_por_tipo(self) -> "AjusteInventarioWriteDTO":
        if self.tipo == "AJUSTE_SAIDA":
            self.custo_unitario = None
        return self


class ConsumoOficinaWriteDTO(BaseModel):
    """Contrato para requisição de embalagem fechada de insumo para a bancada (RN-EST-05)."""

    produto_id: uuid.UUID
    quantidade: int
    motivo: str

    @field_validator("quantidade")
    @classmethod
    def validar_quantidade(cls, v: int) -> int:
        if isinstance(v, bool) or int(v) <= 0:
            raise ValueError(
                "A quantidade requisitada deve ser um número inteiro de embalagens maior que zero."
            )
        return int(v)

    @field_validator("motivo")
    @classmethod
    def validar_motivo(cls, v: str) -> str:
        return _validar_motivo_obrigatorio(v, "Identificação da bancada / motivo")


class ResumoEstoqueDTO(BaseModel):
    """Indicadores consolidados para a faixa superior do módulo de Estoque."""

    total_ativos: int
    total_criticos: int
    total_zerados: int
    valor_total_estoque: Optional[Decimal] = None


class SaldoEstoqueVisaoDTO(BaseModel):
    """Projeção de saldo de item com proteção de sigilo de custo (RN-AUTH-02 / RN-EST-04)."""

    id: uuid.UUID
    categoria_id: uuid.UUID
    categoria_nome: str
    sku: str
    nome: str
    tipo_item: str
    unidade: str
    localizacao: Optional[str]
    estoque_atual: int
    estoque_minimo: int
    situacao_estoque: str
    em_ponto_reposicao: bool
    custo_medio: Optional[Decimal]
    preco_venda: Optional[Decimal]
    valor_total_item: Optional[Decimal]
    ativo: bool


class MovimentacaoEstoqueVisaoDTO(BaseModel):
    """Projeção do livro-razão de movimentações sem expor UUIDs crus e respeitando sigilo de custo."""

    id: uuid.UUID
    criado_em: datetime
    produto_id: uuid.UUID
    produto_sku: str
    produto_nome: str
    produto_unidade: str
    tipo: str
    natureza: Literal["ENTRADA", "SAIDA"]
    quantidade: int
    saldo_anterior: int
    saldo_posterior: int
    custo_unitario: Optional[Decimal]
    origem_rotulo: str
    motivo: Optional[str]
    usuario_nome: str
