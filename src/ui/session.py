from __future__ import annotations

import uuid
from copy import copy
from typing import Optional

import streamlit as st

from src.config.auth import extrair_dados_google_st_user
from src.config.database import get_session_factory
from src.models.base import PerfilUsuario
from src.models.cadastros import Usuario
from src.repositories.usuario_repository import UsuarioRepository
from src.services.exceptions import UsuarioInativoError, UsuarioNaoCadastradoError
from src.services.usuario_service import UsuarioService

CHAVE_USUARIO_SYNC_ID = "_hb_usuario_sync_id"
CHAVE_USUARIO_SYNC_EMAIL = "_hb_usuario_sync_email"
CHAVE_PERFIL_SIMULADO = "_hb_perfil_simulado"


def oauth_google_configurado() -> bool:
    """Verifica se [auth] em secrets.toml possui credenciais reais (não placeholders)."""
    try:
        secao_auth = st.secrets.get("auth", {})
    except Exception:
        return False

    client_id = str(secao_auth.get("client_id", "")).strip()
    client_secret = str(secao_auth.get("client_secret", "")).strip()
    cookie_secret = str(secao_auth.get("cookie_secret", "")).strip()

    if not client_id or not client_secret or not cookie_secret:
        return False
    if client_id.startswith("SEU_GOOGLE_CLIENT_ID"):
        return False
    if client_secret.startswith("SEU_GOOGLE_CLIENT_SECRET"):
        return False
    return True


def sincronizar_usuario_logado() -> Optional[Usuario]:
    """
    Se st.user estiver autenticado via Google OIDC:
    - Valida se o e-mail/sub já possui cadastro ativo na tabela `usuarios`.
    - Levanta UsuarioNaoCadastradoError se a conta Google não tiver registro vinculado.
    - Levanta UsuarioInativoError se a conta estiver desativada.
    """
    dados_google = extrair_dados_google_st_user(st.user)
    if dados_google is None:
        st.session_state.pop(CHAVE_USUARIO_SYNC_ID, None)
        st.session_state.pop(CHAVE_USUARIO_SYNC_EMAIL, None)
        return None

    SessionLocal = get_session_factory()
    ja_sincronizado = (
        st.session_state.get(CHAVE_USUARIO_SYNC_EMAIL) == dados_google.email
        and st.session_state.get(CHAVE_USUARIO_SYNC_ID) is not None
    )

    with SessionLocal() as session:
        if ja_sincronizado:
            uid = uuid.UUID(str(st.session_state[CHAVE_USUARIO_SYNC_ID]))
            usuario = UsuarioRepository().buscar_por_id(session, uid)
            if usuario is None:
                st.session_state.pop(CHAVE_USUARIO_SYNC_ID, None)
                st.session_state.pop(CHAVE_USUARIO_SYNC_EMAIL, None)
                raise UsuarioNaoCadastradoError(
                    f"A conta '{dados_google.email}' não está vinculada a nenhum registro no sistema. "
                    "Solicite a liberação de acesso à gestão."
                )
            if not usuario.ativo:
                raise UsuarioInativoError(
                    f"A conta '{usuario.email}' encontra-se inativa no sistema. "
                    "Solicite a regularização de acesso à gestão."
                )
            return usuario

        usuario = UsuarioService().autenticar_google(session, dados_google)
        st.session_state[CHAVE_USUARIO_SYNC_ID] = str(usuario.id)
        st.session_state[CHAVE_USUARIO_SYNC_EMAIL] = usuario.email
        return usuario


def obter_usuario_efetivo(usuario_real: Usuario) -> Usuario:
    """
    Retorna o usuário com seu perfil real ou, caso o usuário real seja ADMIN e tenha
    ativado a simulação de perfil na sessão atual, uma cópia em memória com o perfil simulado.
    """
    if usuario_real.perfil != PerfilUsuario.ADMIN.value:
        st.session_state.pop(CHAVE_PERFIL_SIMULADO, None)
        return usuario_real

    simulado = st.session_state.get(CHAVE_PERFIL_SIMULADO)
    if not simulado or simulado == PerfilUsuario.ADMIN.value:
        return usuario_real

    clone = copy(usuario_real)
    clone.perfil = str(simulado)
    return clone


def obter_contexto_sessao() -> tuple[Usuario, Usuario]:
    """Retorna (usuario_real, usuario_efetivo) armazenados no ciclo atual da página."""
    usuario_real: Usuario = st.session_state["_hb_usuario_real_atual"]
    usuario_efetivo: Usuario = st.session_state["_hb_usuario_efetivo_atual"]
    return usuario_real, usuario_efetivo
