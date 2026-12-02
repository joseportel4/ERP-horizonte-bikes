from __future__ import annotations

import math
import uuid
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from src.models.base import PerfilUsuario
from src.models.cadastros import Usuario
from src.schemas.comum import ResultadoPaginado


class UsuarioRepository:
    """Operações de persistência e consulta da entidade Usuario (sem DELETE físico)."""

    def buscar_por_id(self, session: Session, usuario_id: uuid.UUID) -> Optional[Usuario]:
        return session.get(Usuario, usuario_id)

    def buscar_por_email(self, session: Session, email: str) -> Optional[Usuario]:
        stmt = select(Usuario).where(func.lower(Usuario.email) == email.strip().lower())
        return session.scalar(stmt)

    def buscar_por_google_sub(self, session: Session, google_sub: str) -> Optional[Usuario]:
        stmt = select(Usuario).where(Usuario.google_sub == google_sub)
        return session.scalar(stmt)

    def listar_todos(
        self, session: Session, apenas_ativos: bool = False
    ) -> list[Usuario]:
        stmt = select(Usuario).order_by(Usuario.ativo.desc(), Usuario.nome.asc())
        if apenas_ativos:
            stmt = stmt.where(Usuario.ativo.is_(True))
        return list(session.scalars(stmt).all())

    def listar_paginado(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = False,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[Usuario]:
        filtros = []
        if apenas_ativos:
            filtros.append(Usuario.ativo.is_(True))
        if busca and busca.strip():
            termo = f"%{busca.strip()}%"
            filtros.append(
                or_(
                    Usuario.nome.ilike(termo),
                    Usuario.email.ilike(termo),
                    Usuario.perfil.ilike(termo),
                )
            )

        stmt_count = select(func.count()).select_from(Usuario)
        if filtros:
            stmt_count = stmt_count.where(*filtros)
        total = int(session.scalar(stmt_count) or 0)

        tam = max(1, tamanho_pagina)
        total_pags = max(1, math.ceil(total / tam))
        pag_efetiva = min(max(1, pagina), total_pags)
        offset = (pag_efetiva - 1) * tam

        stmt = select(Usuario)
        if filtros:
            stmt = stmt.where(*filtros)
        stmt = (
            stmt.order_by(Usuario.ativo.desc(), Usuario.nome.asc())
            .limit(tam)
            .offset(offset)
        )
        itens = list(session.scalars(stmt).all())
        return ResultadoPaginado(
            itens=itens, total=total, pagina=pag_efetiva, tamanho_pagina=tam
        )

    def listar_mecanicos_ativos(self, session: Session) -> list[Usuario]:
        stmt = (
            select(Usuario)
            .where(
                Usuario.ativo.is_(True),
                Usuario.perfil.in_(
                    [
                        PerfilUsuario.MECANICO.value,
                        PerfilUsuario.GERENTE.value,
                        PerfilUsuario.ADMIN.value,
                    ]
                ),
            )
            .order_by(Usuario.nome.asc())
        )
        return list(session.scalars(stmt).all())

    def listar_vendedores_ativos(self, session: Session) -> list[Usuario]:
        stmt = (
            select(Usuario)
            .where(
                Usuario.ativo.is_(True),
                Usuario.perfil.in_(
                    [
                        PerfilUsuario.ATENDENTE.value,
                        PerfilUsuario.GERENTE.value,
                        PerfilUsuario.ADMIN.value,
                    ]
                ),
            )
            .order_by(Usuario.nome.asc())
        )
        return list(session.scalars(stmt).all())

    def contar_usuarios(self, session: Session) -> int:
        stmt = select(func.count()).select_from(Usuario)
        return int(session.scalar(stmt) or 0)

    def contar_admins_ativos(self, session: Session) -> int:
        stmt = (
            select(func.count())
            .select_from(Usuario)
            .where(
                Usuario.ativo.is_(True),
                Usuario.perfil == PerfilUsuario.ADMIN.value,
            )
        )
        return int(session.scalar(stmt) or 0)

    def salvar(self, session: Session, usuario: Usuario) -> Usuario:
        session.add(usuario)
        session.flush()
        return usuario
