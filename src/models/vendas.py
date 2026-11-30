from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    CheckConstraint,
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

from src.models.base import Base, StatusVenda, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from src.models.cadastros import Cliente, Produto, Usuario


class Venda(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "vendas"
    __table_args__ = (
        CheckConstraint(
            "status IN ('ORCAMENTO', 'CONCLUIDA', 'CANCELADA')",
            name="ck_vendas_status",
        ),
        CheckConstraint(
            "subtotal > 0 AND desconto >= 0 AND valor_total > 0 AND numero_parcelas >= 1",
            name="ck_vendas_valores",
        ),
        CheckConstraint(
            "forma_pagamento IS NULL OR forma_pagamento IN "
            "('DINHEIRO', 'PIX', 'CARTAO_DEBITO', 'CARTAO_CREDITO', 'BOLETO', 'CREDIARIO')",
            name="ck_vendas_forma_pagamento",
        ),
        CheckConstraint(
            "status <> 'CONCLUIDA' OR ("
            "forma_pagamento IS NOT NULL AND ("
            "(forma_pagamento IN ('DINHEIRO', 'PIX', 'CARTAO_DEBITO') AND numero_parcelas = 1) "
            "OR cliente_id IS NOT NULL))",
            name="ck_vendas_conclusao_cliente",
        ),
        Index("idx_vendas_status_concluida", "status", "concluida_em"),
        Index("idx_vendas_cliente", "cliente_id"),
    )

    codigo: Mapped[str] = mapped_column(String(30), nullable=False, unique=True)
    cliente_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("clientes.id", ondelete="RESTRICT"),
    )
    vendedor_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("usuarios.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=StatusVenda.ORCAMENTO.value
    )
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    desconto: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    valor_total: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    forma_pagamento: Mapped[Optional[str]] = mapped_column(String(25))
    numero_parcelas: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    concluida_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    cancelada_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    motivo_cancelamento: Mapped[Optional[str]] = mapped_column(Text)
    observacoes: Mapped[Optional[str]] = mapped_column(Text)

    cliente: Mapped[Optional["Cliente"]] = relationship(foreign_keys=[cliente_id])
    vendedor: Mapped["Usuario"] = relationship(foreign_keys=[vendedor_id])
    itens: Mapped[list["ItemVenda"]] = relationship(
        back_populates="venda", cascade="all, delete-orphan"
    )


class ItemVenda(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "itens_venda"
    __table_args__ = (
        CheckConstraint(
            "quantidade > 0 AND preco_unitario > 0 "
            "AND custo_unitario_momento >= 0 AND subtotal > 0",
            name="ck_itens_venda_valores",
        ),
        Index("idx_itens_venda_venda", "venda_id"),
    )

    venda_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("vendas.id", ondelete="RESTRICT"),
        nullable=False,
    )
    produto_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("produtos.id", ondelete="RESTRICT"),
        nullable=False,
    )
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False)
    preco_unitario: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    custo_unitario_momento: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)

    venda: Mapped["Venda"] = relationship(back_populates="itens")
    produto: Mapped["Produto"] = relationship()
