from __future__ import annotations

from typing import Optional, Sequence

import streamlit as st

CSS_AUTORAL = """
<style>
@import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;600;700&family=Material+Symbols+Outlined:opsz,wght,FILL,GRAD@20..24,500,0,0&family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap');

:root {
    --navy-950: #0E182E;
    --navy-900: #14213D;
    --navy-800: #1D2E52;
    --navy-700: #263B66;
    --cream-100: #F4EDE0;
    --cream-200: #E2D8C3;
    --cream-muted: rgba(244, 237, 224, 0.72);
    --border-on-navy: rgba(244, 237, 224, 0.15);
    --border-strong-on-navy: rgba(244, 237, 224, 0.28);
    --coral-500: #FF5C4D;
    --coral-600: #E54839;
    --coral-tint-cream: rgba(255, 92, 77, 0.14);
    --coral-tint-navy: rgba(255, 92, 77, 0.16);
}

/* Tipografia base preservando fontes de ícones nativas */
html, body, p, h1, h2, h3, h4, label, li {
    font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
}

[data-testid="stIconMaterial"] {
    font-family: 'Material Symbols Rounded' !important;
}

.hb-icon {
    font-family: 'Material Symbols Outlined' !important;
    font-weight: normal;
    font-style: normal;
    line-height: 1;
    letter-spacing: normal;
    text-transform: none;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    white-space: nowrap;
    word-wrap: normal;
    direction: ltr;
    user-select: none;
}

code, pre, .hb-mono {
    font-family: 'JetBrains Mono', monospace !important;
    font-variant-numeric: tabular-nums;
}

/* Canvas principal 60% Azul Marinho (#14213D) */
.stApp {
    background-color: var(--navy-900);
    color: var(--cream-100);
}

.block-container {
    padding-top: 1.5rem;
    padding-bottom: 2.75rem;
    max-width: 1400px;
}

/* Sidebar arquitetônica */
[data-testid="stSidebar"] {
    background-color: var(--navy-950);
    border-right: 1px solid var(--border-on-navy);
}

[data-testid="stSidebar"] .block-container {
    padding-top: 0.75rem;
}

[data-testid="stSidebarHeader"] {
    padding: 1rem 1rem 0.65rem 1rem !important;
    align-items: center !important;
}

[data-testid="stSidebarLogo"] {
    height: 38px !important;
    max-height: 38px !important;
    width: auto !important;
}

[data-testid="stSidebarNavLink"] {
    border-radius: 8px !important;
    margin: 2px 4px !important;
    padding: 0.45rem 0.65rem !important;
    border-left: 3px solid transparent;
    transition: background-color 0.15s ease, border-color 0.15s ease;
}

[data-testid="stSidebarNavLink"]:hover {
    background-color: rgba(244, 237, 224, 0.07) !important;
}

[data-testid="stSidebarNavLink"][aria-current="page"] {
    background-color: var(--coral-tint-navy) !important;
    border-left: 3px solid var(--coral-500) !important;
}

[data-testid="stSidebarNavLink"][aria-current="page"] span {
    color: var(--cream-100) !important;
    font-weight: 600 !important;
}

[data-testid="stSidebarNavLink"][aria-current="page"] [data-testid="stIconMaterial"] {
    color: var(--coral-500) !important;
}

/* Hierarquia tipográfica */
h1, h2, h3 {
    letter-spacing: -0.02em;
    color: var(--cream-100);
}

/* Barras de filtro e formulários com borda (st.container(border=True)) */
[data-testid="stVerticalBlockBorderWrapper"] {
    background-color: var(--navy-800);
    border: 1px solid var(--border-on-navy) !important;
    border-radius: 10px !important;
    padding: 0.85rem 1rem !important;
}

/* Inputs, selects e textareas */
[data-baseweb="input"] > div,
[data-baseweb="select"] > div,
[data-baseweb="textarea"] > div {
    background-color: var(--navy-800) !important;
    border-color: var(--border-strong-on-navy) !important;
    border-radius: 8px !important;
}

[data-baseweb="input"]:focus-within > div,
[data-baseweb="select"]:focus-within > div,
[data-baseweb="textarea"]:focus-within > div {
    border-color: var(--coral-500) !important;
    box-shadow: 0 0 0 1px var(--coral-500) !important;
}

/* Botões Primários — 10% Coral (#FF5C4D), sem gradientes */
.stButton > button[kind="primary"],
.stFormSubmitButton > button[kind="primary"],
.stDownloadButton > button[kind="primary"] {
    background-color: var(--coral-500) !important;
    color: #FFFFFF !important;
    border: 1px solid var(--coral-500) !important;
    border-radius: 8px !important;
    font-weight: 600 !important;
    min-height: 2.55rem;
    transition: background-color 0.15s ease, border-color 0.15s ease, transform 0.1s ease;
}

.stButton > button[kind="primary"] *,
.stFormSubmitButton > button[kind="primary"] *,
.stDownloadButton > button[kind="primary"] * {
    color: #FFFFFF !important;
}

.stButton > button[kind="primary"]:hover,
.stFormSubmitButton > button[kind="primary"]:hover,
.stDownloadButton > button[kind="primary"]:hover {
    background-color: var(--coral-600) !important;
    border-color: var(--coral-600) !important;
}

/* Botões Secundários */
.stButton > button[kind="secondary"],
.stFormSubmitButton > button[kind="secondary"],
.stDownloadButton > button[kind="secondary"] {
    background-color: rgba(244, 237, 224, 0.06) !important;
    color: var(--cream-100) !important;
    border: 1px solid var(--border-strong-on-navy) !important;
    border-radius: 8px !important;
    font-weight: 500 !important;
    min-height: 2.55rem;
    transition: background-color 0.15s ease, border-color 0.15s ease;
}

.stButton > button[kind="secondary"]:hover,
.stFormSubmitButton > button[kind="secondary"]:hover,
.stDownloadButton > button[kind="secondary"]:hover {
    background-color: rgba(244, 237, 224, 0.14) !important;
    border-color: var(--cream-100) !important;
}

.stButton > button:focus-visible,
.stFormSubmitButton > button:focus-visible,
.stDownloadButton > button:focus-visible {
    outline: 2px solid var(--coral-500) !important;
    outline-offset: 2px !important;
}

.stButton > button:disabled,
.stFormSubmitButton > button:disabled {
    opacity: 0.42 !important;
    cursor: not-allowed !important;
}

/* Abas (st.tabs) com destaque Coral */
[data-baseweb="tab-list"] {
    gap: 0.4rem !important;
    border-bottom: 1px solid var(--border-on-navy) !important;
}

[data-baseweb="tab"] {
    padding: 0.55rem 0.9rem !important;
    font-weight: 600 !important;
    color: var(--cream-muted) !important;
}

[data-baseweb="tab"][aria-selected="true"] {
    color: var(--cream-100) !important;
}

[data-baseweb="tab"][aria-selected="true"] [data-testid="stIconMaterial"] {
    color: var(--coral-500) !important;
}

[data-baseweb="tab-highlight"] {
    background-color: var(--coral-500) !important;
    height: 3px !important;
}

/* Tabelas (st.dataframe) */
[data-testid="stDataFrame"] {
    border: 1px solid var(--border-on-navy);
    border-radius: 10px;
    overflow: hidden;
}

/* Modais (@st.dialog) */
div[role="dialog"] {
    background-color: var(--navy-900) !important;
    border: 1px solid var(--border-strong-on-navy) !important;
    border-radius: 12px !important;
    box-shadow: 0 24px 48px rgba(6, 10, 22, 0.65) !important;
}

/* Cabeçalho de página com selo de ícone Coral */
.hb-page-header {
    display: flex;
    align-items: center;
    gap: 0.9rem;
    padding-bottom: 0.85rem;
    margin-bottom: 1rem;
    border-bottom: 1px solid var(--border-on-navy);
}

.hb-page-icon {
    width: 44px;
    height: 44px;
    min-width: 44px;
    border-radius: 10px;
    background-color: var(--coral-tint-navy);
    border: 1px solid rgba(255, 92, 77, 0.38);
    color: var(--coral-500);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 23px;
}

.hb-page-title {
    font-size: 1.48rem;
    font-weight: 700;
    margin: 0;
    line-height: 1.2;
    color: var(--cream-100);
}

.hb-page-subtitle {
    font-size: 0.86rem;
    color: var(--cream-muted);
    margin: 0.22rem 0 0 0;
}

/* Identidade da Marca e Card Creme do Usuário na Sidebar */
.hb-brand-row {
    display: flex;
    align-items: center;
    gap: 0.65rem;
    margin-bottom: 0.95rem;
}

.hb-brand-badge {
    width: 36px;
    height: 36px;
    min-width: 36px;
    border-radius: 9px;
    background-color: var(--coral-500);
    color: #FFFFFF;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 20px;
}

.hb-brand-title {
    font-size: 0.94rem;
    font-weight: 800;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    margin: 0;
    color: var(--cream-100);
    line-height: 1.15;
}

.hb-brand-sub {
    font-size: 0.73rem;
    color: var(--cream-muted);
    margin: 0.1rem 0 0 0;
}

/* 30% Creme (#F4EDE0) — Card do Usuário na Sidebar */
.hb-user-meta {
    background-color: var(--cream-100);
    color: var(--navy-900) !important;
    padding: 0.8rem 0.9rem;
    margin: 0.55rem 0 0.85rem 0;
    border-radius: 10px;
    border-left: 4px solid var(--coral-500);
    box-shadow: 0 6px 16px rgba(6, 10, 22, 0.28);
}

.hb-user-name {
    font-size: 0.86rem;
    font-weight: 700;
    margin: 0;
    color: var(--navy-900) !important;
}

.hb-user-email {
    font-family: 'JetBrains Mono', monospace !important;
    font-size: 0.71rem;
    color: rgba(20, 33, 61, 0.74) !important;
    margin: 0.12rem 0 0.45rem 0;
    word-break: break-all;
}

.hb-role-tag {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    font-family: 'JetBrains Mono', monospace !important;
    font-size: 0.67rem;
    font-weight: 700;
    letter-spacing: 0.04em;
    padding: 0.18rem 0.52rem;
    border-radius: 5px;
    color: var(--cream-100) !important;
    background-color: var(--navy-900);
}

/* 30% Creme (#F4EDE0) — Card Central de Login / Bloqueio */
.hb-auth-card {
    background-color: var(--cream-100);
    color: var(--navy-900) !important;
    border-top: 4px solid var(--coral-500);
    border-radius: 12px;
    padding: 1.85rem 1.75rem;
    margin-bottom: 1rem;
    box-shadow: 0 18px 40px rgba(6, 10, 22, 0.42);
}

.hb-auth-card h1,
.hb-auth-card p,
.hb-auth-card span {
    color: var(--navy-900) !important;
}

.hb-auth-brand {
    display: inline-flex;
    align-items: center;
    gap: 0.5rem;
    font-size: 0.8rem;
    font-weight: 800;
    letter-spacing: 0.08em;
    text-transform: uppercase;
    color: var(--coral-500) !important;
    margin-bottom: 0.65rem;
}

.hb-auth-title {
    font-size: 1.5rem;
    font-weight: 800;
    margin: 0 0 0.35rem 0;
    line-height: 1.22;
}

.hb-auth-sub {
    font-size: 0.88rem;
    opacity: 0.78;
    margin: 0;
}

/* 30% Creme (#F4EDE0) — Cards de Indicadores (KPI Strip) */
.hb-kpi-strip {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(200px, 1fr));
    gap: 0.9rem;
    margin: 0.25rem 0 1.25rem 0;
}

.hb-kpi-cell {
    background-color: var(--cream-100);
    color: var(--navy-900) !important;
    border: 1px solid var(--cream-200);
    border-top: 3px solid var(--coral-500);
    border-radius: 10px;
    padding: 0.9rem 1.05rem;
    box-shadow: 0 6px 18px rgba(6, 10, 22, 0.22);
}

.hb-kpi-top {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    margin-bottom: 0.35rem;
}

.hb-kpi-label {
    font-size: 0.72rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: rgba(20, 33, 61, 0.74) !important;
    margin: 0;
}

.hb-kpi-icon {
    width: 30px;
    height: 30px;
    min-width: 30px;
    border-radius: 8px;
    background-color: var(--coral-tint-cream);
    color: var(--coral-500) !important;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 18px;
}

.hb-kpi-value {
    font-family: 'JetBrains Mono', monospace !important;
    font-variant-numeric: tabular-nums;
    font-size: 1.3rem;
    font-weight: 700;
    color: var(--navy-900) !important;
    margin: 0;
    line-height: 1.22;
}

.hb-kpi-sub {
    font-size: 0.75rem;
    color: rgba(20, 33, 61, 0.70) !important;
    margin: 0.22rem 0 0 0;
}

/* 30% Creme (#F4EDE0) — Barra de Contexto / Item Selecionado */
.hb-context-bar {
    background-color: var(--cream-100);
    color: var(--navy-900) !important;
    border: 1px solid var(--cream-200);
    border-left: 4px solid var(--coral-500);
    border-radius: 9px;
    padding: 0.75rem 1.05rem;
    margin: 0.6rem 0 0.8rem 0;
    font-size: 0.86rem;
    line-height: 1.45;
    box-shadow: 0 4px 14px rgba(6, 10, 22, 0.2);
}

.hb-context-bar,
.hb-context-bar b,
.hb-context-bar strong,
.hb-context-bar span,
.hb-context-bar code {
    color: var(--navy-900) !important;
}

/* 30% Creme (#F4EDE0) — Painel de Estado Vazio */
.hb-empty-state {
    background-color: var(--cream-100);
    color: var(--navy-900) !important;
    padding: 2rem 1.5rem;
    border-radius: 10px;
    border: 1px solid var(--cream-200);
    text-align: center;
    margin: 0.75rem 0;
}

.hb-empty-icon {
    width: 46px;
    height: 46px;
    border-radius: 12px;
    background-color: var(--coral-tint-cream);
    color: var(--coral-500) !important;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    font-size: 24px;
    margin-bottom: 0.55rem;
}

.hb-empty-title {
    font-size: 0.98rem;
    font-weight: 700;
    color: var(--navy-900) !important;
    margin: 0 0 0.25rem 0;
}

.hb-empty-detail {
    font-size: 0.85rem;
    color: rgba(20, 33, 61, 0.74) !important;
    margin: 0;
}

/* Rótulo de Seção com marcador Coral */
.hb-section-label {
    display: flex;
    align-items: center;
    gap: 0.45rem;
    font-size: 0.78rem;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.06em;
    color: var(--cream-100);
    margin: 1.15rem 0 0.55rem 0;
}

.hb-section-bar {
    width: 3px;
    height: 14px;
    border-radius: 2px;
    background-color: var(--coral-500);
    display: inline-block;
}

/* Grade de Módulos na Visão Geral */
.hb-module-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(290px, 1fr));
    gap: 0.9rem;
    margin-top: 0.5rem;
}

.hb-module-card {
    background-color: var(--navy-800);
    border: 1px solid var(--border-on-navy);
    border-radius: 10px;
    padding: 1rem 1.1rem;
    display: flex;
    align-items: flex-start;
    gap: 0.85rem;
}

.hb-module-icon {
    width: 38px;
    height: 38px;
    min-width: 38px;
    border-radius: 9px;
    background-color: var(--coral-tint-navy);
    color: var(--coral-500);
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 20px;
}

.hb-module-title {
    font-size: 0.95rem;
    font-weight: 700;
    color: var(--cream-100);
    margin: 0 0 0.2rem 0;
}

.hb-module-desc {
    font-size: 0.82rem;
    color: var(--cream-muted);
    margin: 0;
    line-height: 1.4;
}
</style>
"""


LOGO_SIDEBAR_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="220" height="38" viewBox="0 0 220 38">'
    '<rect x="0" y="1" width="36" height="36" rx="9" fill="#FF5C4D"/>'
    '<g transform="translate(8, 9) scale(0.833333)">'
    '<path fill="#FFFFFF" d="M18.18 10l-1.7-4.68C16.19 4.53 15.44 4 14.6 4H12v2h2.6l1.46 4h-4.81l-.36-1H12V7H7v2h1.75l1.82 5H9.9c-.44-2.23-2.31-3.88-4.65-3.99C2.45 9.87 0 12.2 0 15c0 2.8 2.2 5 5 5 2.46 0 4.45-1.69 4.9-4h4.2c.44 2.23 2.31 3.88 4.65 3.99 2.8.13 5.25-2.19 5.25-5 0-2.8-2.2-5-5-5h-.82zM7.82 16c-.4 1.17-1.49 2-2.82 2-1.68 0-3-1.32-3-3s1.32-3 3-3c1.33 0 2.42.83 2.82 2H5v2h2.82zm6.28-2h-1.4l-.73-2H15c-.44.58-.76 1.25-.9 2zm4.9 4c-1.68 0-3-1.32-3-3 0-.93.41-1.73 1.05-2.28l.96 2.64 1.88-.68-.97-2.67c.03 0 .06-.01.09-.01 1.68 0 3 1.32 3 3s-1.32 3-3 3z"/>'
    "</g>"
    '<text x="47" y="16.5" fill="#F4EDE0" font-family="Plus Jakarta Sans, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif" font-size="14.5" font-weight="800" letter-spacing="0.85">HORIZONTE BIKES</text>'
    '<text x="47" y="31.5" fill="#F4EDE0" fill-opacity="0.72" font-family="Plus Jakarta Sans, -apple-system, BlinkMacSystemFont, Segoe UI, sans-serif" font-size="11.5" font-weight="500">ERP &amp; Gestão de Oficina</text>'
    "</svg>"
)

LOGO_ICONE_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="36" height="36" viewBox="0 0 36 36">'
    '<rect x="0" y="0" width="36" height="36" rx="9" fill="#FF5C4D"/>'
    '<g transform="translate(8, 8) scale(0.833333)">'
    '<path fill="#FFFFFF" d="M18.18 10l-1.7-4.68C16.19 4.53 15.44 4 14.6 4H12v2h2.6l1.46 4h-4.81l-.36-1H12V7H7v2h1.75l1.82 5H9.9c-.44-2.23-2.31-3.88-4.65-3.99C2.45 9.87 0 12.2 0 15c0 2.8 2.2 5 5 5 2.46 0 4.45-1.69 4.9-4h4.2c.44 2.23 2.31 3.88 4.65 3.99 2.8.13 5.25-2.19 5.25-5 0-2.8-2.2-5-5-5h-.82zM7.82 16c-.4 1.17-1.49 2-2.82 2-1.68 0-3-1.32-3-3s1.32-3 3-3c1.33 0 2.42.83 2.82 2H5v2h2.82zm6.28-2h-1.4l-.73-2H15c-.44.58-.76 1.25-.9 2zm4.9 4c-1.68 0-3-1.32-3-3 0-.93.41-1.73 1.05-2.28l.96 2.64 1.88-.68-.97-2.67c.03 0 .06-.01.09-.01 1.68 0 3 1.32 3 3s-1.32 3-3 3z"/>'
    "</g>"
    "</svg>"
)


def aplicar_tema() -> None:
    st.markdown(CSS_AUTORAL, unsafe_allow_html=True)


def render_marca_sidebar() -> None:
    """Renderiza a marca do sistema no topo da sidebar (acima dos módulos do st.navigation)."""
    st.logo(
        LOGO_SIDEBAR_SVG,
        size=38,
        icon_image=LOGO_ICONE_SVG,
        icon_size=32,
    )


def cabecalho_pagina(
    titulo: str,
    subtitulo: Optional[str] = None,
    icone: str = "pedal_bike",
) -> None:
    sub_html = f'<p class="hb-page-subtitle">{subtitulo}</p>' if subtitulo else ""
    st.markdown(
        f'<div class="hb-page-header">'
        f'<div class="hb-page-icon"><span class="hb-icon">{icone}</span></div>'
        f"<div>"
        f'<h1 class="hb-page-title">{titulo}</h1>'
        f"{sub_html}"
        f"</div>"
        f"</div>",
        unsafe_allow_html=True,
    )


def rotulo_secao(texto: str, icone: Optional[str] = None) -> None:
    icone_html = (
        f'<span class="hb-icon" style="font-size:16px; color:#FF5C4D;">{icone}</span>'
        if icone
        else '<span class="hb-section-bar"></span>'
    )
    st.markdown(
        f'<div class="hb-section-label">{icone_html}<span>{texto}</span></div>',
        unsafe_allow_html=True,
    )


def estado_vazio(
    titulo: str,
    detalhe: str,
    icone: str = "inbox",
) -> None:
    st.markdown(
        f'<div class="hb-empty-state">'
        f'<div class="hb-empty-icon"><span class="hb-icon">{icone}</span></div>'
        f'<p class="hb-empty-title">{titulo}</p>'
        f'<p class="hb-empty-detail">{detalhe}</p>'
        f"</div>",
        unsafe_allow_html=True,
    )


def faixa_indicadores(metricas: Sequence[tuple]) -> None:
    """
    Renderiza cards sólidos em Creme (#F4EDE0) com destaque Coral (#FF5C4D).
    Aceita tuplas de 3 itens (rotulo, valor, detalhe) ou 4 itens (rotulo, valor, detalhe, icone).
    """
    if not metricas:
        return
    celulas = []
    for item in metricas:
        rotulo = item[0]
        valor = item[1]
        detalhe = item[2] if len(item) > 2 else None
        icone = item[3] if len(item) > 3 and item[3] else "analytics"

        sub = f'<p class="hb-kpi-sub">{detalhe}</p>' if detalhe else ""
        celulas.append(
            f'<div class="hb-kpi-cell">'
            f'<div class="hb-kpi-top">'
            f'<p class="hb-kpi-label">{rotulo}</p>'
            f'<div class="hb-kpi-icon"><span class="hb-icon">{icone}</span></div>'
            f"</div>"
            f'<p class="hb-kpi-value">{valor}</p>'
            f"{sub}"
            f"</div>"
        )
    st.markdown(
        f'<div class="hb-kpi-strip">{"".join(celulas)}</div>',
        unsafe_allow_html=True,
    )
