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
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.models.base import Base, UUIDPrimaryKeyMixin, utc_now

if TYPE_CHECKING:
    from src.models.cadastros import Produto, Usuario
    from src.models.compras import Compra
    from src.models.oficina import OrdemServico
    from src.models.vendas import Venda


class MovimentacaoEstoque(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "movimentacoes_estoque"
    __table_args__ = (
        CheckConstraint(
            "tipo IN ('ENTRADA_COMPRA', 'SAIDA_VENDA', 'SAIDA_OS', 'CONSUMO_OFICINA', "
            "'ESTORNO_COMPRA', 'ESTORNO_VENDA', 'ESTORNO_OS', 'AJUSTE_ENTRADA', 'AJUSTE_SAIDA')",
            name="ck_mov_estoque_tipo",
        ),
        CheckConstraint(
            "quantidade > 0 AND saldo_anterior >= 0 AND saldo_posterior >= 0 AND custo_unitario >= 0",
            name="ck_mov_estoque_valores",
        ),
        CheckConstraint(
            "(tipo IN ('ENTRADA_COMPRA', 'ESTORNO_COMPRA') "
            "AND compra_id IS NOT NULL AND venda_id IS NULL AND ordem_servico_id IS NULL) "
            "OR (tipo IN ('SAIDA_VENDA', 'ESTORNO_VENDA') "
            "AND venda_id IS NOT NULL AND compra_id IS NULL AND ordem_servico_id IS NULL) "
            "OR (tipo IN ('SAIDA_OS', 'ESTORNO_OS') "
            "AND ordem_servico_id IS NOT NULL AND compra_id IS NULL AND venda_id IS NULL) "
            "OR (tipo IN ('CONSUMO_OFICINA', 'AJUSTE_ENTRADA', 'AJUSTE_SAIDA') "
            "AND compra_id IS NULL AND venda_id IS NULL AND ordem_servico_id IS NULL "
            "AND motivo IS NOT NULL)",
            name="ck_mov_estoque_origem_exclusiva",
        ),
        Index("idx_mov_estoque_prod_criado", "produto_id", "criado_em"),
        Index("idx_mov_estoque_tipo_criado", "tipo", "criado_em"),
    )

    produto_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("produtos.id", ondelete="RESTRICT"),
        nullable=False,
    )
    usuario_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("usuarios.id", ondelete="RESTRICT"),
        nullable=False,
    )
    tipo: Mapped[str] = mapped_column(String(30), nullable=False)
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False)
    saldo_anterior: Mapped[int] = mapped_column(Integer, nullable=False)
    saldo_posterior: Mapped[int] = mapped_column(Integer, nullable=False)
    custo_unitario: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    compra_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("compras.id", ondelete="RESTRICT"),
    )
    venda_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("vendas.id", ondelete="RESTRICT"),
    )
    ordem_servico_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ordens_servico.id", ondelete="RESTRICT"),
    )
    motivo: Mapped[Optional[str]] = mapped_column(Text)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
    )

    produto: Mapped["Produto"] = relationship()
    usuario: Mapped["Usuario"] = relationship()
    compra: Mapped[Optional["Compra"]] = relationship()
    venda: Mapped[Optional["Venda"]] = relationship()
    ordem_servico: Mapped[Optional["OrdemServico"]] = relationship()
