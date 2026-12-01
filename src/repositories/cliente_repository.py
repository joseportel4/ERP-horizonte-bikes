from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session, selectinload

from src.models.cadastros import BicicletaCliente, Cliente


class ClienteRepository:
    """Persistência e consultas de Clientes (sem DELETE físico — RN-CAD-01)."""

    def buscar_por_id(self, session: Session, cliente_id: uuid.UUID) -> Optional[Cliente]:
        return session.get(Cliente, cliente_id)

    def buscar_por_cpf_cnpj(self, session: Session, cpf_cnpj: str) -> Optional[Cliente]:
        stmt = select(Cliente).where(Cliente.cpf_cnpj == cpf_cnpj)
        return session.scalar(stmt)

    def listar(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = True,
    ) -> list[Cliente]:
        stmt = select(Cliente).options(selectinload(Cliente.bicicletas))
        if apenas_ativos:
            stmt = stmt.where(Cliente.ativo.is_(True))
        if busca and busca.strip():
            termo = f"%{busca.strip()}%"
            stmt = stmt.where(
                or_(
                    Cliente.nome.ilike(termo),
                    Cliente.cpf_cnpj.ilike(termo),
                    Cliente.telefone.ilike(termo),
                )
            )
        stmt = stmt.order_by(Cliente.ativo.desc(), Cliente.nome.asc())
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
