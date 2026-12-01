from __future__ import annotations

import math
import uuid
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from src.models.cadastros import Fornecedor
from src.schemas.comum import ResultadoPaginado


class FornecedorRepository:
    """Persistência e consultas de Fornecedores (sem DELETE físico — RN-CAD-01)."""

    def buscar_por_id(
        self, session: Session, fornecedor_id: uuid.UUID
    ) -> Optional[Fornecedor]:
        return session.get(Fornecedor, fornecedor_id)

    def buscar_por_cnpj_cpf(
        self, session: Session, cnpj_cpf: str
    ) -> Optional[Fornecedor]:
        stmt = select(Fornecedor).where(Fornecedor.cnpj_cpf == cnpj_cpf)
        return session.scalar(stmt)

    def _montar_filtros(self, *, busca: Optional[str], apenas_ativos: bool) -> list:
        filtros = []
        if apenas_ativos:
            filtros.append(Fornecedor.ativo.is_(True))
        if busca and busca.strip():
            termo = f"%{busca.strip()}%"
            filtros.append(
                or_(
                    Fornecedor.razao_social.ilike(termo),
                    Fornecedor.nome_fantasia.ilike(termo),
                    Fornecedor.cnpj_cpf.ilike(termo),
                )
            )
        return filtros

    def listar(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = True,
    ) -> list[Fornecedor]:
        filtros = self._montar_filtros(busca=busca, apenas_ativos=apenas_ativos)
        stmt = select(Fornecedor)
        if filtros:
            stmt = stmt.where(*filtros)
        stmt = stmt.order_by(Fornecedor.ativo.desc(), Fornecedor.razao_social.asc())
        return list(session.scalars(stmt).all())

    def listar_paginado(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = True,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[Fornecedor]:
        filtros = self._montar_filtros(busca=busca, apenas_ativos=apenas_ativos)
        stmt_count = select(func.count()).select_from(Fornecedor)
        if filtros:
            stmt_count = stmt_count.where(*filtros)
        total = int(session.scalar(stmt_count) or 0)

        tam = max(1, tamanho_pagina)
        total_pags = max(1, math.ceil(total / tam))
        pag_efetiva = min(max(1, pagina), total_pags)
        offset = (pag_efetiva - 1) * tam

        stmt = select(Fornecedor)
        if filtros:
            stmt = stmt.where(*filtros)
        stmt = (
            stmt.order_by(Fornecedor.ativo.desc(), Fornecedor.razao_social.asc())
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
    ) -> list[Fornecedor]:
        filtros = self._montar_filtros(busca=busca, apenas_ativos=True)
        stmt = (
            select(Fornecedor)
            .where(*filtros)
            .order_by(Fornecedor.razao_social.asc())
            .limit(max(1, limite))
        )
        return list(session.scalars(stmt).all())

    def salvar(self, session: Session, fornecedor: Fornecedor) -> Fornecedor:
        session.add(fornecedor)
        session.flush()
        return fornecedor
