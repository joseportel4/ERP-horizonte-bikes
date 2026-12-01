from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from src.models.cadastros import Fornecedor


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

    def listar(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = True,
    ) -> list[Fornecedor]:
        stmt = select(Fornecedor)
        if apenas_ativos:
            stmt = stmt.where(Fornecedor.ativo.is_(True))
        if busca and busca.strip():
            termo = f"%{busca.strip()}%"
            stmt = stmt.where(
                or_(
                    Fornecedor.razao_social.ilike(termo),
                    Fornecedor.nome_fantasia.ilike(termo),
                    Fornecedor.cnpj_cpf.ilike(termo),
                )
            )
        stmt = stmt.order_by(Fornecedor.ativo.desc(), Fornecedor.razao_social.asc())
        return list(session.scalars(stmt).all())

    def salvar(self, session: Session, fornecedor: Fornecedor) -> Fornecedor:
        session.add(fornecedor)
        session.flush()
        return fornecedor
