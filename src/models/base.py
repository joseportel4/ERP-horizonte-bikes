from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import StrEnum

from sqlalchemy import DateTime, Uuid, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    """Classe declarativa base para todas as 18 tabelas do ERP."""


class UUIDPrimaryKeyMixin:
    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
    )


class TimestampMixin:
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
    )
    atualizado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        onupdate=utc_now,
        server_default=func.now(),
    )


class PerfilUsuario(StrEnum):
    ADMIN = "ADMIN"
    GERENTE = "GERENTE"
    ATENDENTE = "ATENDENTE"
    MECANICO = "MECANICO"


class TipoItem(StrEnum):
    REVENDA = "REVENDA"
    INSUMO_OFICINA = "INSUMO_OFICINA"


class StatusCompra(StrEnum):
    ABERTA = "ABERTA"
    RECEBIDA = "RECEBIDA"
    CANCELADA = "CANCELADA"


class StatusVenda(StrEnum):
    ORCAMENTO = "ORCAMENTO"
    CONCLUIDA = "CONCLUIDA"
    CANCELADA = "CANCELADA"


class StatusOS(StrEnum):
    ABERTA = "ABERTA"
    AGUARDANDO_APROVACAO = "AGUARDANDO_APROVACAO"
    EM_MANUTENCAO = "EM_MANUTENCAO"
    PRONTA = "PRONTA"
    ENTREGUE = "ENTREGUE"
    CANCELADA = "CANCELADA"


class TipoMovimentacaoEstoque(StrEnum):
    ENTRADA_COMPRA = "ENTRADA_COMPRA"
    SAIDA_VENDA = "SAIDA_VENDA"
    SAIDA_OS = "SAIDA_OS"
    CONSUMO_OFICINA = "CONSUMO_OFICINA"
    ESTORNO_COMPRA = "ESTORNO_COMPRA"
    ESTORNO_VENDA = "ESTORNO_VENDA"
    ESTORNO_OS = "ESTORNO_OS"
    AJUSTE_ENTRADA = "AJUSTE_ENTRADA"
    AJUSTE_SAIDA = "AJUSTE_SAIDA"


class TipoFinanceiro(StrEnum):
    RECEITA = "RECEITA"
    DESPESA = "DESPESA"


class OrigemFinanceiro(StrEnum):
    COMPRA = "COMPRA"
    VENDA = "VENDA"
    OS = "OS"
    MANUAL = "MANUAL"


class StatusFinanceiro(StrEnum):
    PENDENTE = "PENDENTE"
    PAGO = "PAGO"
    CANCELADO = "CANCELADO"


class FormaPagamento(StrEnum):
    DINHEIRO = "DINHEIRO"
    PIX = "PIX"
    CARTAO_DEBITO = "CARTAO_DEBITO"
    CARTAO_CREDITO = "CARTAO_CREDITO"
    BOLETO = "BOLETO"
    TRANSFERENCIA = "TRANSFERENCIA"
    CREDIARIO = "CREDIARIO"
