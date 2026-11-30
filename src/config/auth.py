from __future__ import annotations

from typing import Mapping, Optional

from src.schemas.usuario import DadosLoginGoogle


def extrair_dados_google_st_user(
    st_user: Mapping[str, object],
) -> Optional[DadosLoginGoogle]:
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
