from __future__ import annotations

import uuid

import pandas as pd
import streamlit as st

from src.config.database import get_session_factory
from src.models.base import PerfilUsuario
from src.schemas.usuario import (
    UsuarioAlterarStatus,
    UsuarioAtualizarPerfil,
    UsuarioPreCadastro,
)
from src.services.exceptions import ErroDominio
from src.services.rbac import AcaoPermissao, exigir_permissao
from src.services.usuario_service import UsuarioService
from src.ui.components.tabelas import (
    obter_pagina_atual,
    render_controles_paginacao,
    render_tabela_selecionavel,
)
from src.ui.session import obter_contexto_sessao
from src.ui.theme import cabecalho_pagina, estado_vazio, rotulo_secao

OPCOES_PERFIL = [p.value for p in PerfilUsuario]
TAMANHO_PAGINA = 20


def render() -> None:
    _usuario_real, usuario_efetivo = obter_contexto_sessao()
    cabecalho_pagina(
        "Usuários e Perfis de Acesso",
        "Pré-cadastro de colaboradores por conta Google e controle de alçadas (exclusivo ADMIN).",
    )

    try:
        exigir_permissao(usuario_efetivo, AcaoPermissao.GERENCIAR_USUARIOS)
    except ErroDominio as exc:
        st.error(str(exc))
        return

    SessionLocal = get_session_factory()
    svc = UsuarioService()

    rotulo_secao("Pré-cadastrar colaborador")
    with st.form("form_novo_usuario", clear_on_submit=True, border=False):
        c_nome, c_email, c_perfil, c_btn = st.columns([3, 3, 2, 2])
        with c_nome:
            nome = st.text_input("Nome completo", placeholder="Ex.: Carlos Mecânico")
        with c_email:
            email = st.text_input("E-mail Google", placeholder="colaborador@gmail.com")
        with c_perfil:
            perfil_novo = st.selectbox(
                "Perfil inicial",
                options=OPCOES_PERFIL,
                index=OPCOES_PERFIL.index(PerfilUsuario.ATENDENTE.value),
            )
        with c_btn:
            st.write("")
            st.write("")
            submeteu = st.form_submit_button(
                "Registrar conta", type="primary", use_container_width=True
            )

        if submeteu:
            try:
                dto = UsuarioPreCadastro(
                    nome=nome,
                    email=email,
                    perfil=PerfilUsuario(perfil_novo),
                )
                with SessionLocal() as session:
                    svc.pre_cadastrar_colaborador(
                        session, ator=usuario_efetivo, dados=dto
                    )
                st.success(
                    f"Colaborador '{dto.email}' registrado com perfil {dto.perfil.value}."
                )
                st.rerun()
            except (ErroDominio, ValueError) as exc:
                st.error(str(exc))

    rotulo_secao("Contas registradas")
    f_busca, f_ativos = st.columns([4.5, 1.5])
    with f_busca:
        busca = st.text_input(
            "Buscar usuário",
            placeholder="Filtrar por nome, e-mail ou perfil...",
            key="busca_usuarios",
            label_visibility="collapsed",
        )
    with f_ativos:
        apenas_ativos = st.checkbox(
            "Apenas ativos", value=False, key="apenas_ativos_usuarios"
        )

    chave_pag = "pag_usuarios"
    pagina = obter_pagina_atual(chave_pag, f"{busca}|{apenas_ativos}")

    with SessionLocal() as session:
        res = svc.listar_usuarios_paginado(
            session,
            ator=usuario_efetivo,
            busca=busca,
            apenas_ativos=apenas_ativos,
            pagina=pagina,
            tamanho_pagina=TAMANHO_PAGINA,
        )

    if not res.itens:
        estado_vazio(
            "Nenhum usuário encontrado",
            "Ajuste o filtro de busca ou realize um novo pré-cadastro acima.",
        )
        return

    dados_tabela = [
        {
            "Nome": u.nome,
            "E-mail Google": u.email,
            "Perfil": u.perfil,
            "Status": "Ativo" if u.ativo else "Inativo",
            "Último login": (
                u.ultimo_login_em.strftime("%d/%m/%Y %H:%M")
                if u.ultimo_login_em
                else "Aguardando 1º acesso"
            ),
        }
        for u in res.itens
    ]
    idx_sel = render_tabela_selecionavel(
        pd.DataFrame(dados_tabela),
        key=f"tbl_usuarios_p{res.pagina}",
        instrucao="Clique em uma conta na tabela para alterar seu perfil ou ativar/inativar.",
    )
    render_controles_paginacao(
        chave_estado=chave_pag,
        pagina_atual=res.pagina,
        total_registros=res.total,
        tamanho_pagina=res.tamanho_pagina,
        inicio=res.inicio_intervalo,
        fim=res.fim_intervalo,
    )

    if idx_sel is not None:
        alvo = res.itens[idx_sel]
        rotulo_secao("Ações na conta selecionada")
        col_info, col_perf, col_acao1, col_acao2 = st.columns([4, 2, 2, 2])

        with col_info:
            st.caption("CONTA SELECIONADA")
            st.markdown(
                f"**{alvo.nome}** · <span class='hb-mono'>{alvo.email}</span>",
                unsafe_allow_html=True,
            )

        with col_perf:
            novo_perfil_str = st.selectbox(
                "Novo perfil",
                options=OPCOES_PERFIL,
                index=OPCOES_PERFIL.index(alvo.perfil),
                key=f"sel_perfil_{alvo.id}",
            )

        with col_acao1:
            st.write("")
            st.write("")
            salvar_perfil = st.button(
                "Atualizar perfil",
                type="primary",
                use_container_width=True,
                disabled=(novo_perfil_str == alvo.perfil),
            )

        with col_acao2:
            st.write("")
            st.write("")
            rotulo_status = "Inativar conta" if alvo.ativo else "Reativar conta"
            alternar_status = st.button(
                rotulo_status,
                type="secondary",
                use_container_width=True,
            )

        if salvar_perfil:
            try:
                with SessionLocal() as session:
                    svc.alterar_perfil(
                        session,
                        ator=usuario_efetivo,
                        dados=UsuarioAtualizarPerfil(
                            usuario_alvo_id=uuid.UUID(str(alvo.id)),
                            novo_perfil=PerfilUsuario(novo_perfil_str),
                        ),
                    )
                st.success(f"Perfil de '{alvo.email}' atualizado para {novo_perfil_str}.")
                st.rerun()
            except ErroDominio as exc:
                st.error(str(exc))

        if alternar_status:
            try:
                with SessionLocal() as session:
                    svc.alterar_status_ativo(
                        session,
                        ator=usuario_efetivo,
                        dados=UsuarioAlterarStatus(
                            usuario_alvo_id=uuid.UUID(str(alvo.id)),
                            ativo=not alvo.ativo,
                        ),
                    )
                estado_txt = "reativada" if not alvo.ativo else "inativada"
                st.success(f"Conta '{alvo.email}' {estado_txt} com sucesso.")
                st.rerun()
            except ErroDominio as exc:
                st.error(str(exc))


if "_hb_usuario_real_atual" in st.session_state:
    render()
