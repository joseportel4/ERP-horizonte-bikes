from __future__ import annotations

import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timezone
from enum import StrEnum
from typing import Iterator, Optional

from sqlalchemy import DateTime, Uuid, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

_RELOGIO_SIMULADO: ContextVar[Optional[datetime]] = ContextVar(
    "_hb_relogio_simulado", default=None
)


def utc_now() -> datetime:
    """
    Retorna o timestamp UTC atual ou o instante configurado em `relogio_simulado`
    (usado exclusivamente em cargas históricas controladas e testes temporais).
    """
    simulado = _RELOGIO_SIMULADO.get()
    if simulado is not None:
        return simulado
    return datetime.now(timezone.utc)


def hoje_referencia() -> date:
    """Retorna a data do relógio simulado (quando ativo) ou `date.today()`."""
    simulado = _RELOGIO_SIMULADO.get()
    if simulado is not None:
        return simulado.date()
    return date.today()


@contextmanager
def relogio_simulado(instante: datetime) -> Iterator[None]:
    """
    Context manager thread/coroutine-safe que fixa o retorno de `utc_now()` e
    `hoje_referencia()` dentro do bloco, restaurando automaticamente o relógio real ao sair.
    """
    instante_utc = (
        instante.replace(tzinfo=timezone.utc)
        if instante.tzinfo is None
        else instante.astimezone(timezone.utc)
    )
    token = _RELOGIO_SIMULADO.set(instante_utc)
    try:
        yield
    finally:
        _RELOGIO_SIMULADO.reset(token)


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
