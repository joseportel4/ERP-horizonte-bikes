from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from src.schemas.financeiro import CondicaoPagamentoDTO, LancamentoFinanceiroVisaoDTO


def _limpar_opcional(valor: Optional[str]) -> Optional[str]:
    if valor is None:
        return None
    limpo = valor.strip()
    return limpo if limpo else None


def _converter_custo_positivo(valor: object) -> Decimal:
    if isinstance(valor, float):
        valor = str(valor)
    try:
        dec = Decimal(str(valor)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("Custo unitário inválido.") from exc
    if dec <= Decimal("0.00"):
        raise ValueError("O custo unitário deve ser maior que zero.")
    return dec


class ItemCompraWriteDTO(BaseModel):
    """Item de pedido de compra com validação estrita de inteiro e Decimal (RN-CMP-02)."""

    produto_id: uuid.UUID
    quantidade: int
    custo_unitario: Decimal

    @field_validator("quantidade")
    @classmethod
    def validar_quantidade(cls, v: int) -> int:
        if isinstance(v, bool) or int(v) <= 0:
            raise ValueError("A quantidade comprada deve ser um inteiro maior que zero.")
        return int(v)

    @field_validator("custo_unitario", mode="before")
    @classmethod
    def validar_custo(cls, v: object) -> Decimal:
        return _converter_custo_positivo(v)

    @property
    def subtotal(self) -> Decimal:
        return (Decimal(self.quantidade) * self.custo_unitario).quantize(Decimal("0.01"))


class CompraWriteDTO(BaseModel):
    """Contrato de abertura ou edição de pedido de compra (RN-CMP-01 / RN-CMP-02)."""

    fornecedor_id: uuid.UUID
    numero_nota: Optional[str] = None
    data_emissao: date = Field(default_factory=date.today)
    observacoes: Optional[str] = None
    itens: list[ItemCompraWriteDTO]

    @field_validator("numero_nota", "observacoes")
    @classmethod
    def limpar_textos(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)

    @model_validator(mode="after")
    def validar_e_consolidar_itens(self) -> "CompraWriteDTO":
        if not self.itens:
            raise ValueError("O pedido de compra deve possuir ao menos 1 item.")

        agrupados: dict[uuid.UUID, ItemCompraWriteDTO] = {}
        for item in self.itens:
            existente = agrupados.get(item.produto_id)
            if existente is None:
                agrupados[item.produto_id] = item
            else:
                if existente.custo_unitario != item.custo_unitario:
                    raise ValueError(
                        "O mesmo produto foi informado mais de uma vez com custos unitários "
                        "diferentes. Unifique o custo do item no pedido."
                    )
                agrupados[item.produto_id] = ItemCompraWriteDTO(
                    produto_id=item.produto_id,
                    quantidade=existente.quantidade + item.quantidade,
                    custo_unitario=existente.custo_unitario,
                )

        self.itens = list(agrupados.values())
        return self


class RecebimentoCompraDTO(BaseModel):
    """Contrato para confirmar recebimento físico e gerar Contas a Pagar (RN-CMP-03)."""

    numero_nota: Optional[str] = None
    condicao_pagamento: CondicaoPagamentoDTO = Field(
        default_factory=CondicaoPagamentoDTO
    )
    observacoes_financeiras: Optional[str] = None

    @field_validator("numero_nota", "observacoes_financeiras")
    @classmethod
    def limpar_textos(cls, v: Optional[str]) -> Optional[str]:
        return _limpar_opcional(v)


class CancelamentoCompraDTO(BaseModel):
    """Justificativa obrigatória para cancelar pedido ou estornar compra recebida (RN-CMP-04)."""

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


class ResumoComprasDTO(BaseModel):
    """Indicadores consolidados para a faixa superior do módulo de Compras."""

    pedidos_abertos: int
    recebidas_mes_atual: int
    valor_recebido_mes_atual: Decimal
    itens_estoque_critico: int


class ItemCompraVisaoDTO(BaseModel):
    """Projeção de item de compra para detalhamento na interface."""

    id: uuid.UUID
    produto_id: uuid.UUID
    produto_sku: str
    produto_nome: str
    produto_tipo: str
    produto_unidade: str
    estoque_atual_produto: int
    custo_medio_atual_produto: Decimal
    quantidade: int
    custo_unitario: Decimal
    subtotal: Decimal


class CompraVisaoDTO(BaseModel):
    """Projeção resumida de compra para listagens paginadas."""

    id: uuid.UUID
    codigo: str
    fornecedor_id: uuid.UUID
    fornecedor_nome: str
    fornecedor_documento: str
    numero_nota: Optional[str]
    status: str
    valor_total: Decimal
    qtd_itens_distintos: int
    qtd_unidades_total: int
    data_emissao: date
    criado_em: datetime
    recebida_em: Optional[datetime]
    cancelada_em: Optional[datetime]
    usuario_nome: str
    recebido_por_nome: Optional[str]
    motivo_cancelamento: Optional[str]
    observacoes: Optional[str]


class CompraDetalheDTO(CompraVisaoDTO):
    """Visão completa do pedido com seus itens e parcelas geradas no financeiro."""

    itens: list[ItemCompraVisaoDTO]
    parcelas: list[LancamentoFinanceiroVisaoDTO]
