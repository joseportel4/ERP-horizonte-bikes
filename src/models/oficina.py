from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Optional

from sqlalchemy import (
    Boolean,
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

from src.models.base import (
    Base,
    StatusOS,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
    utc_now,
)

if TYPE_CHECKING:
    from src.models.cadastros import BicicletaCliente, Cliente, Produto, Servico, Usuario


class OrdemServico(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "ordens_servico"
    __table_args__ = (
        CheckConstraint(
            "status IN ('ABERTA', 'AGUARDANDO_APROVACAO', 'EM_MANUTENCAO', "
            "'PRONTA', 'ENTREGUE', 'CANCELADA')",
            name="ck_os_status",
        ),
        CheckConstraint(
            "valor_servicos >= 0 AND valor_pecas >= 0 AND desconto >= 0 "
            "AND valor_total >= 0 AND numero_parcelas >= 1",
            name="ck_os_valores",
        ),
        CheckConstraint(
            "forma_pagamento IS NULL OR forma_pagamento IN "
            "('DINHEIRO', 'PIX', 'CARTAO_DEBITO', 'CARTAO_CREDITO', 'BOLETO', 'CREDIARIO')",
            name="ck_os_forma_pagamento",
        ),
        CheckConstraint(
            "status <> 'ENTREGUE' OR "
            "(valor_total > 0 AND forma_pagamento IS NOT NULL AND entregue_por_id IS NOT NULL)",
            name="ck_os_entrega_faturada",
        ),
        Index("idx_os_status_criado", "status", "criado_em"),
        Index("idx_os_cliente_bike", "cliente_id", "bicicleta_id"),
        Index("idx_os_mecanico", "mecanico_id"),
    )

    codigo: Mapped[str] = mapped_column(String(30), nullable=False, unique=True)
    cliente_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("clientes.id", ondelete="RESTRICT"),
        nullable=False,
    )
    bicicleta_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("bicicletas_clientes.id", ondelete="RESTRICT"),
        nullable=False,
    )
    mecanico_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("usuarios.id", ondelete="RESTRICT"),
        nullable=False,
    )
    aberto_por_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("usuarios.id", ondelete="RESTRICT"),
        nullable=False,
    )
    entregue_por_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("usuarios.id", ondelete="RESTRICT"),
    )
    status: Mapped[str] = mapped_column(
        String(30), nullable=False, default=StatusOS.ABERTA.value
    )
    problema_relatado: Mapped[str] = mapped_column(Text, nullable=False)
    diagnostico_tecnico: Mapped[Optional[str]] = mapped_column(Text)
    observacoes: Mapped[Optional[str]] = mapped_column(Text)
    valor_servicos: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    valor_pecas: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    desconto: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    valor_total: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    forma_pagamento: Mapped[Optional[str]] = mapped_column(String(25))
    numero_parcelas: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    previsao_entrega: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    aprovada_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    iniciada_manutencao_em: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True)
    )
    pronta_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    entregue_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    cancelada_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    motivo_cancelamento: Mapped[Optional[str]] = mapped_column(Text)

    cliente: Mapped["Cliente"] = relationship(foreign_keys=[cliente_id])
    bicicleta: Mapped["BicicletaCliente"] = relationship(foreign_keys=[bicicleta_id])
    mecanico: Mapped["Usuario"] = relationship(foreign_keys=[mecanico_id])
    aberto_por: Mapped["Usuario"] = relationship(foreign_keys=[aberto_por_id])
    entregue_por: Mapped[Optional["Usuario"]] = relationship(foreign_keys=[entregue_por_id])

    servicos: Mapped[list["OSServico"]] = relationship(
        back_populates="ordem_servico", cascade="all, delete-orphan"
    )
    pecas: Mapped[list["OSPeca"]] = relationship(
        back_populates="ordem_servico", cascade="all, delete-orphan"
    )
    historico_status: Mapped[list["OSHistoricoStatus"]] = relationship(
        back_populates="ordem_servico", order_by="OSHistoricoStatus.criado_em"
    )


class OSServico(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "os_servicos"
    __table_args__ = (
        CheckConstraint(
            "quantidade > 0 AND preco_unitario > 0 AND subtotal > 0",
            name="ck_os_servicos_valores",
        ),
        Index("idx_os_servicos_os", "ordem_servico_id"),
    )

    ordem_servico_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ordens_servico.id", ondelete="RESTRICT"),
        nullable=False,
    )
    servico_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("servicos.id", ondelete="RESTRICT"),
        nullable=False,
    )
    quantidade: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    preco_unitario: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    observacao: Mapped[Optional[str]] = mapped_column(String(255))

    ordem_servico: Mapped["OrdemServico"] = relationship(back_populates="servicos")
    servico: Mapped["Servico"] = relationship()


class OSPeca(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "os_pecas"
    __table_args__ = (
        CheckConstraint(
            "quantidade > 0 AND preco_unitario > 0 "
            "AND custo_unitario_momento >= 0 AND subtotal > 0",
            name="ck_os_pecas_valores",
        ),
        Index("idx_os_pecas_os", "ordem_servico_id"),
    )

    ordem_servico_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ordens_servico.id", ondelete="RESTRICT"),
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
    estoque_baixado: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)

    ordem_servico: Mapped["OrdemServico"] = relationship(back_populates="pecas")
    produto: Mapped["Produto"] = relationship()


class OSHistoricoStatus(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "os_historico_status"
    __table_args__ = (
        CheckConstraint(
            "status_novo IN ('ABERTA', 'AGUARDANDO_APROVACAO', 'EM_MANUTENCAO', "
            "'PRONTA', 'ENTREGUE', 'CANCELADA')",
            name="ck_os_hist_status_novo",
        ),
        Index("idx_os_hist_os_criado", "ordem_servico_id", "criado_em"),
    )

    ordem_servico_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("ordens_servico.id", ondelete="RESTRICT"),
        nullable=False,
    )
    status_anterior: Mapped[Optional[str]] = mapped_column(String(30))
    status_novo: Mapped[str] = mapped_column(String(30), nullable=False)
    usuario_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("usuarios.id", ondelete="RESTRICT"),
        nullable=False,
    )
    observacao: Mapped[Optional[str]] = mapped_column(Text)
    criado_em: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=utc_now,
        server_default=func.now(),
    )

    ordem_servico: Mapped["OrdemServico"] = relationship(back_populates="historico_status")
    usuario: Mapped["Usuario"] = relationship()
