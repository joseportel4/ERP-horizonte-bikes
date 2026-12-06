from __future__ import annotations

import streamlit as st

from src.config.database import verificar_conexao
from src.services.rbac import ModuloSistema, modulos_visiveis
from src.ui.session import obter_contexto_sessao
from src.ui.theme import cabecalho_pagina, faixa_indicadores, rotulo_secao

CATALOGO_MODULOS: dict[ModuloSistema, tuple[str, str, str]] = {
    ModuloSistema.CADASTROS: (
        "folder_shared",
        "Cadastros Mestres",
        "Clientes, frota de bicicletas, fornecedores, catálogo de produtos/insumos e serviços.",
    ),
    ModuloSistema.VENDAS: (
        "point_of_sale",
        "Vendas de Balcão",
        "Orçamentos, vendas rápidas no PDV, baixa de estoque e comprovantes em PDF.",
    ),
    ModuloSistema.OFICINA: (
        "handyman",
        "Oficina (Ordens de Serviço)",
        "Recepção de bicicletas, diagnóstico técnico, aplicação de peças/serviços e SLA.",
    ),
    ModuloSistema.ESTOQUE: (
        "inventory_2",
        "Estoque e Livro-Razão",
        "Saldos físicos, alerta de reposição, extrato auditado e requisição de insumos de bancada.",
    ),
    ModuloSistema.COMPRAS: (
        "local_shipping",
        "Compras e Recebimento",
        "Pedidos de reposição a fornecedores, cálculo de custo médio ponderado e Contas a Pagar.",
    ),
    ModuloSistema.FINANCEIRO: (
        "account_balance_wallet",
        "Gestão Financeira",
        "Contas a pagar, contas a receber, despesas operacionais avulsas e fluxo de caixa.",
    ),
    ModuloSistema.BI: (
        "monitoring",
        "Indicadores Gerenciais (BI)",
        "Análise comparativa Loja vs. Oficina, margem bruta, giro de estoque e SLA.",
    ),
    ModuloSistema.USUARIOS: (
        "admin_panel_settings",
        "Usuários e Perfis",
        "Governança de contas Google autorizadas e segregação de funções (RBAC).",
    ),
}


def render() -> None:
    usuario_real, usuario_efetivo = obter_contexto_sessao()
    cabecalho_pagina(
        "Visão Geral Operacional",
        "Central de acesso da sessão autenticada e escopo dos módulos integrados.",
        icone="space_dashboard",
    )

    try:
        db_ok = verificar_conexao()
        rotulo_db = "Conectado" if db_ok else "Indisponível"
        detalhe_db = "PostgreSQL / Supabase ativo" if db_ok else "Verifique conexão"
    except Exception:
        rotulo_db = "Erro"
        detalhe_db = "Falha de comunicação SQL"

    sufixo = " (Simulado)" if usuario_efetivo.perfil != usuario_real.perfil else ""
    modulos_ativos = [
        m for m in modulos_visiveis(usuario_efetivo) if m != ModuloSistema.VISAO_GERAL
    ]

    faixa_indicadores(
        [
            (
                "Colaborador Autenticado",
                usuario_real.nome,
                usuario_real.email,
                "badge",
            ),
            (
                "Perfil em Operação",
                f"{usuario_efetivo.perfil}{sufixo}",
                "Segregação entre perfis ativa",
                "shield_person",
            )
        ]
    )

    rotulo_secao("Módulos habilitados para este perfil", icone="widgets")

    cards_html = []
    for mod in modulos_ativos:
        icone, nome, escopo = CATALOGO_MODULOS[mod]
        cards_html.append(
            f'<div class="hb-module-card">'
            f'<div class="hb-module-icon"><span class="hb-icon">{icone}</span></div>'
            f"<div>"
            f'<p class="hb-module-title">{nome}</p>'
            f'<p class="hb-module-desc">{escopo}</p>'
            f"</div>"
            f"</div>"
        )

    st.markdown(
        f'<div class="hb-module-grid">{"".join(cards_html)}</div>',
        unsafe_allow_html=True,
    )


if "_hb_usuario_real_atual" in st.session_state:
    render()
