from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from src.models.cadastros import CategoriaProduto, Produto, Servico


class CategoriaProdutoRepository:
    def buscar_por_id(
        self, session: Session, categoria_id: uuid.UUID
    ) -> Optional[CategoriaProduto]:
        return session.get(CategoriaProduto, categoria_id)

    def buscar_por_nome(
        self, session: Session, nome: str
    ) -> Optional[CategoriaProduto]:
        stmt = select(CategoriaProduto).where(
            func.lower(CategoriaProduto.nome) == nome.strip().lower()
        )
        return session.scalar(stmt)

    def listar(
        self, session: Session, *, apenas_ativas: bool = True
    ) -> list[CategoriaProduto]:
        stmt = select(CategoriaProduto)
        if apenas_ativas:
            stmt = stmt.where(CategoriaProduto.ativo.is_(True))
        stmt = stmt.order_by(CategoriaProduto.ativo.desc(), CategoriaProduto.nome.asc())
        return list(session.scalars(stmt).all())

    def salvar(
        self, session: Session, categoria: CategoriaProduto
    ) -> CategoriaProduto:
        session.add(categoria)
        session.flush()
        return categoria


class ProdutoRepository:
    def buscar_por_id(
        self, session: Session, produto_id: uuid.UUID
    ) -> Optional[Produto]:
        stmt = (
            select(Produto)
            .options(selectinload(Produto.categoria))
            .where(Produto.id == produto_id)
        )
        return session.scalar(stmt)

    def buscar_por_sku(self, session: Session, sku: str) -> Optional[Produto]:
        stmt = select(Produto).where(func.upper(Produto.sku) == sku.strip().upper())
        return session.scalar(stmt)

    def listar(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        categoria_id: Optional[uuid.UUID] = None,
        tipo_item: Optional[str] = None,
        apenas_ativos: bool = True,
    ) -> list[Produto]:
        stmt = select(Produto).options(selectinload(Produto.categoria))
        if apenas_ativos:
            stmt = stmt.where(Produto.ativo.is_(True))
        if categoria_id is not None:
            stmt = stmt.where(Produto.categoria_id == categoria_id)
        if tipo_item:
            stmt = stmt.where(Produto.tipo_item == tipo_item)
        if busca and busca.strip():
            termo = f"%{busca.strip()}%"
            stmt = stmt.where(
                or_(
                    Produto.sku.ilike(termo),
                    Produto.nome.ilike(termo),
                    Produto.localizacao.ilike(termo),
                )
            )
        stmt = stmt.order_by(Produto.ativo.desc(), Produto.nome.asc())
        return list(session.scalars(stmt).all())

    def salvar(self, session: Session, produto: Produto) -> Produto:
        session.add(produto)
        session.flush()
        return produto


class ServicoRepository:
    def buscar_por_id(
        self, session: Session, servico_id: uuid.UUID
    ) -> Optional[Servico]:
        return session.get(Servico, servico_id)

    def buscar_por_codigo(self, session: Session, codigo: str) -> Optional[Servico]:
        stmt = select(Servico).where(
            func.upper(Servico.codigo) == codigo.strip().upper()
        )
        return session.scalar(stmt)

    def listar(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = True,
    ) -> list[Servico]:
        stmt = select(Servico)
        if apenas_ativos:
            stmt = stmt.where(Servico.ativo.is_(True))
        if busca and busca.strip():
            termo = f"%{busca.strip()}%"
            stmt = stmt.where(
                or_(
                    Servico.codigo.ilike(termo),
                    Servico.nome.ilike(termo),
                )
            )
        stmt = stmt.order_by(Servico.ativo.desc(), Servico.nome.asc())
        return list(session.scalars(stmt).all())

    def salvar(self, session: Session, servico: Servico) -> Servico:
        session.add(servico)
        session.flush()
        return servico
