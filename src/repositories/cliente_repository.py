from __future__ import annotations

import math
import uuid
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from src.models.cadastros import BicicletaCliente, Cliente
from src.schemas.comum import ResultadoPaginado


class ClienteRepository:
    """Persistência e consultas de Clientes (sem DELETE físico — RN-CAD-01)."""

    def buscar_por_id(self, session: Session, cliente_id: uuid.UUID) -> Optional[Cliente]:
        stmt = (
            select(Cliente)
            .options(selectinload(Cliente.bicicletas))
            .where(Cliente.id == cliente_id)
        )
        return session.scalar(stmt)

    def buscar_por_cpf_cnpj(self, session: Session, cpf_cnpj: str) -> Optional[Cliente]:
        stmt = select(Cliente).where(Cliente.cpf_cnpj == cpf_cnpj)
        return session.scalar(stmt)

    def _montar_filtros(
        self, *, busca: Optional[str], apenas_ativos: bool
    ) -> list:
        filtros = []
        if apenas_ativos:
            filtros.append(Cliente.ativo.is_(True))
        if busca and busca.strip():
            termo = f"%{busca.strip()}%"
            filtros.append(
                or_(
                    Cliente.nome.ilike(termo),
                    Cliente.cpf_cnpj.ilike(termo),
                    Cliente.telefone.ilike(termo),
                )
            )
        return filtros

    def listar(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = True,
    ) -> list[Cliente]:
        filtros = self._montar_filtros(busca=busca, apenas_ativos=apenas_ativos)
        stmt = select(Cliente).options(selectinload(Cliente.bicicletas))
        if filtros:
            stmt = stmt.where(*filtros)
        stmt = stmt.order_by(Cliente.ativo.desc(), Cliente.nome.asc())
        return list(session.scalars(stmt).all())

    def listar_paginado(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = True,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[Cliente]:
        filtros = self._montar_filtros(busca=busca, apenas_ativos=apenas_ativos)
        stmt_count = select(func.count()).select_from(Cliente)
        if filtros:
            stmt_count = stmt_count.where(*filtros)
        total = int(session.scalar(stmt_count) or 0)

        tam = max(1, tamanho_pagina)
        total_pags = max(1, math.ceil(total / tam))
        pag_efetiva = min(max(1, pagina), total_pags)
        offset = (pag_efetiva - 1) * tam

        stmt = select(Cliente).options(selectinload(Cliente.bicicletas))
        if filtros:
            stmt = stmt.where(*filtros)
        stmt = (
            stmt.order_by(Cliente.ativo.desc(), Cliente.nome.asc())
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
    ) -> list[Cliente]:
        """Retorna até `limite` clientes ativos para seletores de vínculo em modais/operações."""
        filtros = self._montar_filtros(busca=busca, apenas_ativos=True)
        stmt = (
            select(Cliente)
            .where(*filtros)
            .order_by(Cliente.nome.asc())
            .limit(max(1, limite))
        )
        return list(session.scalars(stmt).all())

    def salvar(self, session: Session, cliente: Cliente) -> Cliente:
        session.add(cliente)
        session.flush()
        return cliente


class BicicletaRepository:
    """Persistência e consultas de Bicicletas vinculadas aos Clientes."""

    def buscar_por_id(
        self, session: Session, bicicleta_id: uuid.UUID
    ) -> Optional[BicicletaCliente]:
        return session.get(BicicletaCliente, bicicleta_id)

    def listar_por_cliente(
        self,
        session: Session,
        cliente_id: uuid.UUID,
        *,
        apenas_ativas: bool = False,
    ) -> list[BicicletaCliente]:
        stmt = select(BicicletaCliente).where(BicicletaCliente.cliente_id == cliente_id)
        if apenas_ativas:
            stmt = stmt.where(BicicletaCliente.ativo.is_(True))
        stmt = stmt.order_by(BicicletaCliente.ativo.desc(), BicicletaCliente.marca.asc())
        return list(session.scalars(stmt).all())

    def salvar(self, session: Session, bicicleta: BicicletaCliente) -> BicicletaCliente:
        session.add(bicicleta)
        session.flush()
        return bicicleta
