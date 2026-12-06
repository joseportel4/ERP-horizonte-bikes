from __future__ import annotations

import math
import uuid
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from src.models.cadastros import CategoriaProduto, Produto, Servico
from src.schemas.comum import ResultadoPaginado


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

    def _montar_filtros(
        self,
        *,
        busca: Optional[str],
        categoria_id: Optional[uuid.UUID],
        tipo_item: Optional[str],
        apenas_ativos: bool,
    ) -> list:
        filtros = []
        if apenas_ativos:
            filtros.append(Produto.ativo.is_(True))
        if categoria_id is not None:
            filtros.append(Produto.categoria_id == categoria_id)
        if tipo_item:
            filtros.append(Produto.tipo_item == tipo_item)
        if busca and busca.strip():
            termo = f"%{busca.strip()}%"
            filtros.append(
                or_(
                    Produto.sku.ilike(termo),
                    Produto.nome.ilike(termo),
                    Produto.localizacao.ilike(termo),
                )
            )
        return filtros

    def listar(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        categoria_id: Optional[uuid.UUID] = None,
        tipo_item: Optional[str] = None,
        apenas_ativos: bool = True,
    ) -> list[Produto]:
        filtros = self._montar_filtros(
            busca=busca,
            categoria_id=categoria_id,
            tipo_item=tipo_item,
            apenas_ativos=apenas_ativos,
        )
        stmt = select(Produto).options(selectinload(Produto.categoria))
        if filtros:
            stmt = stmt.where(*filtros)
        stmt = stmt.order_by(Produto.ativo.desc(), Produto.nome.asc())
        return list(session.scalars(stmt).all())

    def listar_paginado(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        categoria_id: Optional[uuid.UUID] = None,
        tipo_item: Optional[str] = None,
        apenas_ativos: bool = True,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[Produto]:
        filtros = self._montar_filtros(
            busca=busca,
            categoria_id=categoria_id,
            tipo_item=tipo_item,
            apenas_ativos=apenas_ativos,
        )
        stmt_count = select(func.count()).select_from(Produto)
        if filtros:
            stmt_count = stmt_count.where(*filtros)
        total = int(session.scalar(stmt_count) or 0)

        tam = max(1, tamanho_pagina)
        total_pags = max(1, math.ceil(total / tam))
        pag_efetiva = min(max(1, pagina), total_pags)
        offset = (pag_efetiva - 1) * tam

        stmt = select(Produto).options(selectinload(Produto.categoria))
        if filtros:
            stmt = stmt.where(*filtros)
        stmt = (
            stmt.order_by(Produto.ativo.desc(), Produto.nome.asc())
            .limit(tam)
            .offset(offset)
        )
        itens = list(session.scalars(stmt).all())
        return ResultadoPaginado(
            itens=itens, total=total, pagina=pag_efetiva, tamanho_pagina=tam
        )

    def buscar_rapido_ativos(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        tipo_item: Optional[str] = None,
        limite: int = 20,
    ) -> list[Produto]:
        filtros = self._montar_filtros(
            busca=busca,
            categoria_id=None,
            tipo_item=tipo_item,
            apenas_ativos=True,
        )
        stmt = (
            select(Produto)
            .options(selectinload(Produto.categoria))
            .where(*filtros)
            .order_by(Produto.nome.asc())
            .limit(max(1, limite))
        )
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

    def _montar_filtros(self, *, busca: Optional[str], apenas_ativos: bool) -> list:
        filtros = []
        if apenas_ativos:
            filtros.append(Servico.ativo.is_(True))
        if busca and busca.strip():
            termo = f"%{busca.strip()}%"
            filtros.append(
                or_(
                    Servico.codigo.ilike(termo),
                    Servico.nome.ilike(termo),
                )
            )
        return filtros

    def listar(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = True,
    ) -> list[Servico]:
        filtros = self._montar_filtros(busca=busca, apenas_ativos=apenas_ativos)
        stmt = select(Servico)
        if filtros:
            stmt = stmt.where(*filtros)
        stmt = stmt.order_by(Servico.ativo.desc(), Servico.nome.asc())
        return list(session.scalars(stmt).all())

    def listar_paginado(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = True,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[Servico]:
        filtros = self._montar_filtros(busca=busca, apenas_ativos=apenas_ativos)
        stmt_count = select(func.count()).select_from(Servico)
        if filtros:
            stmt_count = stmt_count.where(*filtros)
        total = int(session.scalar(stmt_count) or 0)

        tam = max(1, tamanho_pagina)
        total_pags = max(1, math.ceil(total / tam))
        pag_efetiva = min(max(1, pagina), total_pags)
        offset = (pag_efetiva - 1) * tam

        stmt = select(Servico)
        if filtros:
            stmt = stmt.where(*filtros)
        stmt = (
            stmt.order_by(Servico.ativo.desc(), Servico.nome.asc())
            .limit(tam)
            .offset(offset)
        )
        itens = list(session.scalars(stmt).all())
        return ResultadoPaginado(
            itens=itens, total=total, pagina=pag_efetiva, tamanho_pagina=tam
        )

    def buscar_rapido_ativos(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        limite: int = 20,
    ) -> list[Servico]:
        """Retorna até `limite` serviços ativos para seletores da bancada (LIMIT 20)."""
        filtros = self._montar_filtros(busca=busca, apenas_ativos=True)
        stmt = (
            select(Servico)
            .where(*filtros)
            .order_by(Servico.nome.asc())
            .limit(max(1, limite))
        )
        return list(session.scalars(stmt).all())

    def salvar(self, session: Session, servico: Servico) -> Servico:
        session.add(servico)
        session.flush()
        return servico
