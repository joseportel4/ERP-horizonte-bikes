from __future__ import annotations

import streamlit as st

from src.models.base import PerfilUsuario
from src.services.exceptions import UsuarioInativoError, UsuarioNaoCadastradoError
from src.services.rbac import ModuloSistema, pode_acessar_modulo
from src.ui.session import (
    CHAVE_PERFIL_SIMULADO,
    oauth_google_configurado,
    obter_usuario_efetivo,
    sincronizar_usuario_logado,
)
from src.ui.theme import aplicar_tema

st.set_page_config(
    page_title="Horizonte Bikes — ERP",
    layout="wide",
    initial_sidebar_state="expanded",
)

aplicar_tema()


def render_tela_login() -> None:
    col_esq, col_centro, col_dir = st.columns([1.2, 1.6, 1.2])
    with col_centro:
        st.write("")
        st.write("")
        st.markdown(
            '<div class="hb-page-header">'
            '<p class="hb-brand-title">HORIZONTE BIKES</p>'
            '<h1 class="hb-page-title" style="margin-top:0.35rem;">Sistema Integrado de Gestão</h1>'
            '<p class="hb-page-subtitle">Comércio de bicicletas, peças e oficina especializada.</p>'
            "</div>",
            unsafe_allow_html=True,
        )

        configurado = oauth_google_configurado()
        if not configurado:
            st.warning(
                "Credenciais OAuth 2.0 pendentes em `.streamlit/secrets.toml` (seção `[auth]`). "
                "Preencha `client_id`, `client_secret` e `cookie_secret` para habilitar o login."
            )

        if st.button(
            "Entrar com conta Google",
            type="primary",
            use_container_width=True,
            disabled=not configurado,
        ):
            st.login()

        st.caption(
            "Acesso restrito a colaboradores autorizados e avaliadores autenticados via Google OAuth 2.0."
        )


def render_tela_bloqueio_acesso(titulo: str, mensagem: str, email_autenticado: str) -> None:
    st.markdown(
        "<style>[data-testid='stSidebar'] { display: none; }</style>",
        unsafe_allow_html=True,
    )
    _col_esq, col_centro, _col_dir = st.columns([1.2, 1.6, 1.2])
    with col_centro:
        st.write("")
        st.write("")
        st.markdown(
            f'<div class="hb-page-header">'
            f'<p class="hb-brand-title">HORIZONTE BIKES</p>'
            f'<h1 class="hb-page-title" style="margin-top:0.35rem;">{titulo}</h1>'
            f'<p class="hb-page-subtitle">Conta autenticada: <span class="hb-mono">{email_autenticado}</span></p>'
            f"</div>",
            unsafe_allow_html=True,
        )
        st.markdown(
            f'<div class="hb-empty-state" style="margin-bottom:1.25rem;">'
            f'<p class="hb-empty-detail">{mensagem}</p>'
            f"</div>",
            unsafe_allow_html=True,
        )
        if st.button("Sair e usar outra conta", type="primary", use_container_width=True):
            st.logout()


def construir_navegacao(usuario_efetivo) -> st.StreamlitPage:
    grupos: dict[str, list[st.StreamlitPage]] = {}

    operacao: list[st.StreamlitPage] = [
        st.Page("src/ui/pages/visao_geral.py", title="Visão Geral", default=True),
    ]
    if pode_acessar_modulo(usuario_efetivo, ModuloSistema.CADASTROS):
        operacao.append(st.Page("src/ui/pages/cadastros.py", title="Cadastros"))
    if pode_acessar_modulo(usuario_efetivo, ModuloSistema.VENDAS):
        operacao.append(st.Page("src/ui/pages/vendas.py", title="Vendas"))
    if pode_acessar_modulo(usuario_efetivo, ModuloSistema.OFICINA):
        operacao.append(st.Page("src/ui/pages/oficina.py", title="Oficina (OS)"))
    if pode_acessar_modulo(usuario_efetivo, ModuloSistema.ESTOQUE):
        operacao.append(st.Page("src/ui/pages/estoque.py", title="Estoque"))
    grupos["Operação"] = operacao

    retaguarda: list[st.StreamlitPage] = []
    if pode_acessar_modulo(usuario_efetivo, ModuloSistema.COMPRAS):
        retaguarda.append(st.Page("src/ui/pages/compras.py", title="Compras"))
    if pode_acessar_modulo(usuario_efetivo, ModuloSistema.FINANCEIRO):
        retaguarda.append(st.Page("src/ui/pages/financeiro.py", title="Financeiro"))
    if pode_acessar_modulo(usuario_efetivo, ModuloSistema.BI):
        retaguarda.append(st.Page("src/ui/pages/bi.py", title="Indicadores (BI)"))
    if retaguarda:
        grupos["Gestão e Finanças"] = retaguarda

    if pode_acessar_modulo(usuario_efetivo, ModuloSistema.USUARIOS):
        grupos["Governança"] = [
            st.Page("src/ui/pages/usuarios.py", title="Usuários e Perfis")
        ]

    return st.navigation(grupos)


def main() -> None:
    if not bool(st.user.get("is_logged_in")):
        render_tela_login()
        return

    email_sessao = str(st.user.get("email") or "não identificado")
    try:
        usuario_real = sincronizar_usuario_logado()
    except UsuarioNaoCadastradoError:
        render_tela_bloqueio_acesso(
            titulo="Acesso não autorizado",
            mensagem=(
                "Esta conta Google não está vinculada a nenhum registro no sistema. "
                "Solicite a liberação de acesso à gestão."
            ),
            email_autenticado=email_sessao,
        )
        return
    except UsuarioInativoError:
        render_tela_bloqueio_acesso(
            titulo="Conta inativa",
            mensagem=(
                "Esta conta encontra-se inativa no sistema. "
                "Solicite a regularização de acesso à gestão."
            ),
            email_autenticado=email_sessao,
        )
        return
    except Exception as exc:
        st.error(f"Falha ao sincronizar sessão com o banco de dados: {exc}")
        if st.button("Encerrar sessão", type="secondary"):
            st.logout()
        return

    if usuario_real is None:
        render_tela_login()
        return

    with st.sidebar:
        st.markdown(
            '<p class="hb-brand-title">HORIZONTE BIKES</p>'
            '<p class="hb-brand-sub">ERP &amp; Gestão de Oficina</p>',
            unsafe_allow_html=True,
        )

        if usuario_real.perfil == PerfilUsuario.ADMIN.value:
            opcoes_simulacao = [p.value for p in PerfilUsuario]
            atual = st.session_state.get(
                CHAVE_PERFIL_SIMULADO, PerfilUsuario.ADMIN.value
            )
            escolhido = st.selectbox(
                "Visualizar como perfil",
                options=opcoes_simulacao,
                index=opcoes_simulacao.index(atual),
                help="Permite ao ADMIN testar a navegação e restrições dos demais perfis.",
            )
            st.session_state[CHAVE_PERFIL_SIMULADO] = escolhido

        usuario_efetivo = obter_usuario_efetivo(usuario_real)

        etiqueta_perfil = usuario_efetivo.perfil
        if usuario_efetivo.perfil != usuario_real.perfil:
            etiqueta_perfil = f"{usuario_efetivo.perfil} · SIMULADO"

        st.markdown(
            f'<div class="hb-user-meta">'
            f'<p class="hb-user-name">{usuario_real.nome}</p>'
            f'<p class="hb-user-email">{usuario_real.email}</p>'
            f'<span class="hb-role-tag">{etiqueta_perfil}</span>'
            f"</div>",
            unsafe_allow_html=True,
        )

    st.session_state["_hb_usuario_real_atual"] = usuario_real
    st.session_state["_hb_usuario_efetivo_atual"] = usuario_efetivo

    pg = construir_navegacao(usuario_efetivo)

    with st.sidebar:
        st.write("")
        if st.button("Encerrar sessão", type="secondary", use_container_width=True):
            st.logout()

    pg.run()


main()
