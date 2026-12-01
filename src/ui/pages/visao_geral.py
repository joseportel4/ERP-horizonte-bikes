from __future__ import annotations

import pandas as pd
import streamlit as st

from src.config.database import verificar_conexao
from src.services.rbac import ModuloSistema, modulos_visiveis
from src.ui.session import obter_contexto_sessao
from src.ui.theme import cabecalho_pagina, rotulo_secao

NOMES_MODULOS: dict[ModuloSistema, tuple[str, str]] = {
    ModuloSistema.CADASTROS: (
        "Cadastros",
        "Clientes, bicicletas, fornecedores, catálogo de produtos/insumos e serviços.",
    ),
    ModuloSistema.COMPRAS: (
        "Compras",
        "Pedidos de reposição a fornecedores e entrada integrada de mercadorias.",
    ),
    ModuloSistema.ESTOQUE: (
        "Estoque",
        "Saldos físicos, ponto de reposição, livro-razão e requisição de insumos de bancada.",
    ),
    ModuloSistema.VENDAS: (
        "Vendas",
        "Orçamentos, vendas de balcão, faturamento e emissão de comprovantes em PDF.",
    ),
    ModuloSistema.OFICINA: (
        "Oficina (Ordens de Serviço)",
        "Recepção, diagnóstico técnico, aplicação de peças/serviços e controle de entrega.",
    ),
    ModuloSistema.FINANCEIRO: (
        "Financeiro",
        "Contas a pagar, contas a receber, despesas operacionais e fluxo de caixa.",
    ),
    ModuloSistema.BI: (
        "Indicadores (BI)",
        "Análise comparativa Loja vs. Oficina, margem operacional, giro de estoque e SLA.",
    ),
    ModuloSistema.USUARIOS: (
        "Usuários e Perfis",
        "Governança de contas Google autorizadas e segregação de funções (RBAC).",
    ),
}


def render() -> None:
    usuario_real, usuario_efetivo = obter_contexto_sessao()
    cabecalho_pagina(
        "Visão Geral Operacional",
        "Resumo de acesso da sessão atual e disponibilidade dos módulos integrados.",
    )

    try:
        db_ok = verificar_conexao()
        status_banco = "Conectado (PostgreSQL / Supabase)" if db_ok else "Indisponível"
    except Exception:
        status_banco = "Erro de conexão"

    col1, col2, col3 = st.columns(3)
    with col1:
        st.caption("COLABORADOR AUTENTICADO")
        st.markdown(f"**{usuario_real.nome}**")
    with col2:
        st.caption("PERFIL EM OPERAÇÃO")
        sufixo = (
            " (simulado)" if usuario_efetivo.perfil != usuario_real.perfil else ""
        )
        st.markdown(
            f'<span class="hb-mono">{usuario_efetivo.perfil}{sufixo}</span>',
            unsafe_allow_html=True,
        )
    with col3:
        st.caption("BANCO DE DADOS")
        st.markdown(f'<span class="hb-mono">{status_banco}</span>', unsafe_allow_html=True)

    rotulo_secao("Módulos habilitados para este perfil")
    linhas = []
    for mod in modulos_visiveis(usuario_efetivo):
        if mod == ModuloSistema.VISAO_GERAL:
            continue
        nome, escopo = NOMES_MODULOS[mod]
        linhas.append({"Módulo": nome, "Escopo operacional": escopo})

    df_modulos = pd.DataFrame(linhas)
    st.dataframe(df_modulos, use_container_width=True, hide_index=True)


if "_hb_usuario_real_atual" in st.session_state:
    render()
