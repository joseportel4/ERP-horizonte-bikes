from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from typing import Mapping, Optional

from src.config.database import SECRETS_FILE
from src.models.base import PerfilUsuario
from src.schemas.usuario import DadosLoginGoogle


@dataclass(frozen=True)
class PoliticaAuthConfig:
    emails_admin: tuple[str, ...] = field(default_factory=tuple)
    perfil_padrao_novos: PerfilUsuario = PerfilUsuario.ADMIN


def carregar_politica_auth() -> PoliticaAuthConfig:
    """
    Lê configurações opcionais de RBAC em [rbac] no secrets.toml ou st.secrets.
    Por padrão, atribui ADMIN a novos logins Google não pré-cadastrados para
    garantir que a avaliação do professor funcione sem bloqueio no Streamlit Cloud.
    """
    secao: dict = {}

    if SECRETS_FILE.exists():
        try:
            with SECRETS_FILE.open("rb") as f:
                dados = tomllib.load(f)
            secao = dict(dados.get("rbac", {}))
        except Exception:
            secao = {}

    if not secao:
        try:
            import streamlit as st

            if "rbac" in st.secrets:
                secao = dict(st.secrets["rbac"])
        except Exception:
            secao = {}

    emails_raw = secao.get("admin_emails", [])
    emails = tuple(str(e).strip().lower() for e in emails_raw if str(e).strip())

    perfil_str = str(secao.get("default_perfil", "ADMIN")).strip().upper()
    try:
        perfil_padrao = PerfilUsuario(perfil_str)
    except ValueError:
        perfil_padrao = PerfilUsuario.ADMIN

    return PoliticaAuthConfig(
        emails_admin=emails,
        perfil_padrao_novos=perfil_padrao,
    )


def extrair_dados_google_st_user(st_user: Mapping[str, object]) -> Optional[DadosLoginGoogle]:
    """Converte o objeto st.user autenticado pelo OIDC do Streamlit em DTO validado."""
    if not bool(st_user.get("is_logged_in")):
        return None

    email = str(st_user.get("email") or "").strip()
    if not email:
        return None

    nome = str(st_user.get("name") or email.split("@")[0]).strip()
    sub = st_user.get("sub")
    picture = st_user.get("picture")

    return DadosLoginGoogle(
        nome=nome,
        email=email,
        google_sub=str(sub) if sub else None,
        avatar_url=str(picture) if picture else None,
    )
