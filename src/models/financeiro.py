from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.models.base import (
    Base,
    StatusFinanceiro,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)

if TYPE_CHECKING:
    from src.models.cadastros import Usuario
    from src.models.compras import Compra
    from src.models.oficina import OrdemServico
    from src.models.vendas import Venda


class CategoriaFinanceira(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "categorias_financeiras"
    __table_args__ = (
        CheckConstraint("tipo IN ('RECEITA', 'DESPESA')", name="ck_cat_financeiras_tipo"),
    )

    nome: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    tipo: Mapped[str] = mapped_column(String(15), nullable=False)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class LancamentoFinanceiro(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "lancamentos_financeiros"
    __table_args__ = (
        CheckConstraint("tipo IN ('RECEITA', 'DESPESA')", name="ck_lanc_fin_tipo"),
        CheckConstraint(
            "origem IN ('COMPRA', 'VENDA', 'OS', 'MANUAL')",
            name="ck_lanc_fin_origem",
        ),
        CheckConstraint(
            "status IN ('PENDENTE', 'PAGO', 'CANCELADO')",
            name="ck_lanc_fin_status",
        ),
        CheckConstraint(
            "numero_parcela >= 1 AND total_parcelas >= 1 AND numero_parcela <= total_parcelas",
            name="ck_lanc_fin_parcelas",
        ),
        CheckConstraint(
            "valor_original > 0 AND (valor_pago IS NULL OR valor_pago > 0)",
            name="ck_lanc_fin_valores",
        ),
        CheckConstraint(
            "status <> 'PAGO' OR "
            "(valor_pago IS NOT NULL AND data_pagamento IS NOT NULL AND forma_pagamento IS NOT NULL)",
            name="ck_lanc_fin_liquidacao",
        ),
        CheckConstraint(
            "(origem = 'COMPRA' AND compra_id IS NOT NULL AND venda_id IS NULL AND ordem_servico_id IS NULL) "
            "OR (origem = 'VENDA' AND venda_id IS NOT NULL AND compra_id IS NULL AND ordem_servico_id IS NULL) "
            "OR (origem = 'OS' AND ordem_servico_id IS NOT NULL AND compra_id IS NULL AND venda_id IS NULL) "
            "OR (origem = 'MANUAL' AND compra_id IS NULL AND venda_id IS NULL AND ordem_servico_id IS NULL)",
            name="ck_lanc_fin_origem_exclusiva",
        ),
        Index("idx_lanc_fin_status_venc", "status", "data_vencimento"),
        Index("idx_lanc_fin_tipo_pagto", "tipo", "data_pagamento"),
        Index("idx_lanc_fin_origem", "origem"),
    )

    categoria_financeira_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("categorias_financeiras.id", ondelete="RESTRICT"),
        nullable=False,
    )
    tipo: Mapped[str] = mapped_column(String(15), nullable=False)
    origem: Mapped[str] = mapped_column(String(15), nullable=False)
    descricao: Mapped[str] = mapped_column(String(200), nullable=False)
    numero_parcela: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    total_parcelas: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    valor_original: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    valor_pago: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2))
    data_competencia: Mapped[date] = mapped_column(Date, nullable=False)
    data_vencimento: Mapped[date] = mapped_column(Date, nullable=False)
    data_pagamento: Mapped[Optional[date]] = mapped_column(Date)
    forma_pagamento: Mapped[Optional[str]] = mapped_column(String(25))
    status: Mapped[str] = mapped_column(
        String(15), nullable=False, default=StatusFinanceiro.PENDENTE.value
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
    usuario_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("usuarios.id", ondelete="RESTRICT"),
        nullable=False,
    )
    baixado_por_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("usuarios.id", ondelete="RESTRICT"),
    )
    observacoes: Mapped[Optional[str]] = mapped_column(Text)

    categoria_financeira: Mapped["CategoriaFinanceira"] = relationship()
    compra: Mapped[Optional["Compra"]] = relationship()
    venda: Mapped[Optional["Venda"]] = relationship()
    ordem_servico: Mapped[Optional["OrdemServico"]] = relationship()
    usuario: Mapped["Usuario"] = relationship(foreign_keys=[usuario_id])
    baixado_por: Mapped[Optional["Usuario"]] = relationship(foreign_keys=[baixado_por_id])

    @property
    def esta_atrasado(self) -> bool:
        """RN-FIN-04: Título PENDENTE com data de vencimento anterior a hoje."""
        return self.status == StatusFinanceiro.PENDENTE.value and self.data_vencimento < date.today()
