from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.models.base import Base, StatusCompra, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from src.models.cadastros import Fornecedor, Produto, Usuario


class Compra(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "compras"
    __table_args__ = (
        CheckConstraint(
            "status IN ('ABERTA', 'RECEBIDA', 'CANCELADA')",
            name="ck_compras_status",
        ),
        CheckConstraint("valor_total > 0", name="ck_compras_valor_positivo"),
        Index("idx_compras_fornecedor_status", "fornecedor_id", "status"),
    )

    codigo: Mapped[str] = mapped_column(String(30), nullable=False, unique=True)
    fornecedor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("fornecedores.id", ondelete="RESTRICT"),
        nullable=False,
    )
    usuario_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("usuarios.id", ondelete="RESTRICT"),
        nullable=False,
    )
    recebido_por_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("usuarios.id", ondelete="RESTRICT"),
    )
    numero_nota: Mapped[Optional[str]] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=StatusCompra.ABERTA.value
    )
    valor_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    data_emissao: Mapped[date] = mapped_column(Date, nullable=False, default=date.today)
    recebida_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    cancelada_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    motivo_cancelamento: Mapped[Optional[str]] = mapped_column(Text)
    observacoes: Mapped[Optional[str]] = mapped_column(Text)

    fornecedor: Mapped["Fornecedor"] = relationship(foreign_keys=[fornecedor_id])
    usuario: Mapped["Usuario"] = relationship(foreign_keys=[usuario_id])
    recebido_por: Mapped[Optional["Usuario"]] = relationship(foreign_keys=[recebido_por_id])
    itens: Mapped[list["ItemCompra"]] = relationship(
        back_populates="compra", cascade="all, delete-orphan"
    )


class ItemCompra(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "itens_compra"
    __table_args__ = (
        CheckConstraint(
            "quantidade > 0 AND custo_unitario > 0 AND subtotal > 0",
            name="ck_itens_compra_valores",
        ),
        Index("idx_itens_compra_compra", "compra_id"),
    )

    compra_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("compras.id", ondelete="RESTRICT"),
        nullable=False,
    )
    produto_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("produtos.id", ondelete="RESTRICT"),
        nullable=False,
    )
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False)
    custo_unitario: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    compra: Mapped["Compra"] = relationship(back_populates="itens")
    produto: Mapped["Produto"] = relationship()
