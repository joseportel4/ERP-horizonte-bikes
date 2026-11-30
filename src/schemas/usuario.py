from __future__ import annotations

import uuid
from datetime import datetime
from typing import Optional

from pydantic import BaseModel, ConfigDict, field_validator

from src.models.base import PerfilUsuario


def _normalizar_email(valor: str) -> str:
    limpo = valor.strip().lower()
    if "@" not in limpo or "." not in limpo.split("@")[-1]:
        raise ValueError("E-mail inválido.")
    return limpo


class DadosLoginGoogle(BaseModel):
    nome: str
    email: str
    google_sub: Optional[str] = None
    avatar_url: Optional[str] = None

    @field_validator("nome")
    @classmethod
    def validar_nome(cls, v: str) -> str:
        limpo = v.strip()
        return limpo if limpo else "Usuário Google"

    @field_validator("email")
    @classmethod
    def validar_email(cls, v: str) -> str:
        return _normalizar_email(v)


class UsuarioPreCadastro(BaseModel):
    nome: str
    email: str
    perfil: PerfilUsuario

    @field_validator("nome")
    @classmethod
    def validar_nome(cls, v: str) -> str:
        limpo = v.strip()
        if len(limpo) < 2:
            raise ValueError("O nome do usuário deve ter ao menos 2 caracteres.")
        return limpo

    @field_validator("email")
    @classmethod
    def validar_email(cls, v: str) -> str:
        return _normalizar_email(v)


class UsuarioAtualizarPerfil(BaseModel):
    usuario_alvo_id: uuid.UUID
    novo_perfil: PerfilUsuario


class UsuarioAlterarStatus(BaseModel):
    usuario_alvo_id: uuid.UUID
    ativo: bool


class UsuarioRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    nome: str
    email: str
    google_sub: Optional[str] = None
    avatar_url: Optional[str] = None
    perfil: PerfilUsuario
    ativo: bool
    ultimo_login_em: Optional[datetime] = None
    criado_em: datetime
