from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Optional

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
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class Usuario(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "usuarios"
    __table_args__ = (
        CheckConstraint(
            "perfil IN ('ADMIN', 'GERENTE', 'ATENDENTE', 'MECANICO')",
            name="ck_usuarios_perfil",
        ),
    )

    nome: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(180), nullable=False, unique=True)
    google_sub: Mapped[Optional[str]] = mapped_column(String(120), unique=True)
    avatar_url: Mapped[Optional[str]] = mapped_column(Text)
    perfil: Mapped[str] = mapped_column(String(20), nullable=False)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    ultimo_login_em: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))


class Cliente(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "clientes"

    nome: Mapped[str] = mapped_column(String(150), nullable=False)
    cpf_cnpj: Mapped[Optional[str]] = mapped_column(String(18), unique=True)
    telefone: Mapped[Optional[str]] = mapped_column(String(25))
    email: Mapped[Optional[str]] = mapped_column(String(180))
    endereco: Mapped[Optional[str]] = mapped_column(Text)
    observacoes: Mapped[Optional[str]] = mapped_column(Text)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    criado_por_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("usuarios.id", ondelete="RESTRICT"),
    )

    criado_por: Mapped[Optional["Usuario"]] = relationship(foreign_keys=[criado_por_id])
    bicicletas: Mapped[list["BicicletaCliente"]] = relationship(back_populates="cliente")


class BicicletaCliente(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "bicicletas_clientes"
    __table_args__ = (Index("idx_bicicletas_cliente", "cliente_id"),)

    cliente_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("clientes.id", ondelete="RESTRICT"),
        nullable=False,
    )
    marca: Mapped[str] = mapped_column(String(80), nullable=False)
    modelo: Mapped[str] = mapped_column(String(100), nullable=False)
    aro: Mapped[Optional[str]] = mapped_column(String(20))
    cor: Mapped[Optional[str]] = mapped_column(String(50))
    numero_serie: Mapped[Optional[str]] = mapped_column(String(80))
    observacoes: Mapped[Optional[str]] = mapped_column(Text)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    cliente: Mapped["Cliente"] = relationship(back_populates="bicicletas")


class Fornecedor(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "fornecedores"

    razao_social: Mapped[str] = mapped_column(String(160), nullable=False)
    nome_fantasia: Mapped[Optional[str]] = mapped_column(String(160))
    cnpj_cpf: Mapped[str] = mapped_column(String(18), nullable=False, unique=True)
    contato_nome: Mapped[Optional[str]] = mapped_column(String(100))
    telefone: Mapped[Optional[str]] = mapped_column(String(25))
    email: Mapped[Optional[str]] = mapped_column(String(180))
    observacoes: Mapped[Optional[str]] = mapped_column(Text)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)


class CategoriaProduto(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "categorias_produto"

    nome: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    descricao: Mapped[Optional[str]] = mapped_column(Text)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    produtos: Mapped[list["Produto"]] = relationship(back_populates="categoria")


class Produto(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "produtos"
    __table_args__ = (
        CheckConstraint(
            "tipo_item IN ('REVENDA', 'INSUMO_OFICINA')",
            name="ck_produtos_tipo_item",
        ),
        CheckConstraint(
            "custo_medio >= 0 AND estoque_atual >= 0 AND estoque_minimo >= 0",
            name="ck_produtos_saldos_positivos",
        ),
        CheckConstraint(
            "(tipo_item = 'REVENDA' AND preco_venda IS NOT NULL AND preco_venda > 0) "
            "OR (tipo_item = 'INSUMO_OFICINA' AND preco_venda IS NULL)",
            name="ck_produtos_preco_por_tipo",
        ),
        Index("idx_produtos_categoria", "categoria_id"),
        Index("idx_produtos_tipo_ativo", "tipo_item", "ativo"),
    )

    categoria_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("categorias_produto.id", ondelete="RESTRICT"),
        nullable=False,
    )
    sku: Mapped[str] = mapped_column(String(50), nullable=False, unique=True)
    nome: Mapped[str] = mapped_column(String(160), nullable=False)
    descricao: Mapped[Optional[str]] = mapped_column(Text)
    tipo_item: Mapped[str] = mapped_column(String(20), nullable=False)
    unidade: Mapped[str] = mapped_column(String(20), nullable=False, default="UN")
    custo_medio: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, default=Decimal("0.00")
    )
    preco_venda: Mapped[Optional[Decimal]] = mapped_column(Numeric(12, 2))
    estoque_atual: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    estoque_minimo: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    localizacao: Mapped[Optional[str]] = mapped_column(String(80))
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    categoria: Mapped["CategoriaProduto"] = relationship(back_populates="produtos")


class Servico(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "servicos"
    __table_args__ = (
        CheckConstraint(
            "preco_base > 0 AND (tempo_estimado_min IS NULL OR tempo_estimado_min > 0)",
            name="ck_servicos_valores",
        ),
    )

    codigo: Mapped[str] = mapped_column(String(30), nullable=False, unique=True)
    nome: Mapped[str] = mapped_column(String(140), nullable=False)
    descricao: Mapped[Optional[str]] = mapped_column(Text)
    preco_base: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    tempo_estimado_min: Mapped[Optional[int]] = mapped_column(Integer)
    ativo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
