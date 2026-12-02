from __future__ import annotations

from typing import Optional

import streamlit as st

CSS_AUTORAL = """
<style>
@import url('https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;600&family=Plus+Jakarta+Sans:wght@400;500;600;700&display=swap');

:root {
    --bg-primary: #F7F6F3;
    --bg-secondary: #EFECE6;
    --text-primary: #181816;
    --text-muted: #5C5A55;
    --border-subtle: #DFDBD2;
    --border-strong: #C9C4B9;
    --accent: #C84B31;
    --accent-hover: #AD3D25;
}

html, body, [class*="css"] {
    font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
    color: var(--text-primary);
}

code, pre, .hb-mono {
    font-family: 'JetBrains Mono', monospace;
    font-variant-numeric: tabular-nums;
}

/* Densidade de tela operacional */
.block-container {
    padding-top: 1.75rem;
    padding-bottom: 2.5rem;
    max-width: 1360px;
}

/* Sidebar limpa com divisor seco de 1px */
[data-testid="stSidebar"] {
    background-color: var(--bg-secondary);
    border-right: 1px solid var(--border-subtle);
}

[data-testid="stSidebar"] .block-container {
    padding-top: 1.25rem;
}

/* Hierarquia tipográfica */
h1, h2, h3 {
    font-family: 'Plus Jakarta Sans', sans-serif;
    letter-spacing: -0.02em;
    color: var(--text-primary);
}

/* Botões primários (único uso do accent) e secundários */
.stButton > button[kind="primary"],
.stFormSubmitButton > button[kind="primary"] {
    background-color: var(--accent);
    color: #FFFFFF;
    border: 1px solid var(--accent);
    border-radius: 4px;
    font-weight: 600;
    transition: background-color 0.15s ease, border-color 0.15s ease;
}

.stButton > button[kind="primary"]:hover,
.stFormSubmitButton > button[kind="primary"]:hover {
    background-color: var(--accent-hover);
    border-color: var(--accent-hover);
    color: #FFFFFF;
}

.stButton > button[kind="secondary"],
.stFormSubmitButton > button[kind="secondary"] {
    background-color: transparent;
    color: var(--text-primary);
    border: 1px solid var(--border-strong);
    border-radius: 4px;
    font-weight: 500;
    transition: background-color 0.15s ease, border-color 0.15s ease;
}

.stButton > button[kind="secondary"]:hover,
.stFormSubmitButton > button[kind="secondary"]:hover {
    background-color: var(--bg-secondary);
    border-color: var(--text-primary);
}

.stButton > button:focus-visible,
.stFormSubmitButton > button:focus-visible,
input:focus-visible,
select:focus-visible,
textarea:focus-visible {
    outline: 2px solid var(--accent) !important;
    outline-offset: 2px !important;
    box-shadow: none !important;
}

.stButton > button:disabled,
.stFormSubmitButton > button:disabled {
    opacity: 0.45;
    cursor: not-allowed;
}

/* Cabeçalhos, divisores e etiquetas discretas */
.hb-page-header {
    padding-bottom: 0.75rem;
    margin-bottom: 1.25rem;
    border-bottom: 1px solid var(--border-subtle);
}

.hb-page-title {
    font-size: 1.45rem;
    font-weight: 700;
    margin: 0;
    line-height: 1.25;
    color: var(--text-primary);
}

.hb-page-subtitle {
    font-size: 0.875rem;
    color: var(--text-muted);
    margin: 0.25rem 0 0 0;
}

.hb-brand-title {
    font-size: 0.95rem;
    font-weight: 700;
    letter-spacing: 0.06em;
    text-transform: uppercase;
    margin: 0;
    color: var(--text-primary);
}

.hb-brand-sub {
    font-size: 0.75rem;
    color: var(--text-muted);
    margin: 0.1rem 0 0.9rem 0;
}

.hb-user-meta {
    padding: 0.65rem 0;
    margin-bottom: 0.75rem;
    border-top: 1px solid var(--border-subtle);
    border-bottom: 1px solid var(--border-subtle);
}

.hb-user-name {
    font-size: 0.85rem;
    font-weight: 600;
    margin: 0;
    color: var(--text-primary);
}

.hb-user-email {
    font-family: 'JetBrains Mono', monospace;
    font-size: 0.72rem;
    color: var(--text-muted);
    margin: 0.1rem 0 0.35rem 0;
    word-break: break-all;
}

.hb-role-tag {
    display: inline-block;
    font-family: 'JetBrains Mono', monospace;
    font-size: 0.68rem;
    font-weight: 600;
    letter-spacing: 0.04em;
    padding: 0.12rem 0.45rem;
    border: 1px solid var(--border-strong);
    border-radius: 3px;
    color: var(--text-primary);
    background-color: var(--bg-primary);
}

.hb-empty-state {
    padding: 2rem 1.25rem;
    border-top: 1px solid var(--border-subtle);
    border-bottom: 1px solid var(--border-subtle);
    color: var(--text-muted);
}

.hb-empty-title {
    font-size: 0.95rem;
    font-weight: 600;
    color: var(--text-primary);
    margin: 0 0 0.25rem 0;
}

.hb-empty-detail {
    font-size: 0.85rem;
    margin: 0;
}

.hb-section-label {
    font-size: 0.78rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--text-muted);
    margin: 1rem 0 0.5rem 0;
}

/* Faixa de indicadores enxuta com divisores secos de 1px (sem cards pesados) */
.hb-kpi-strip {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    border-top: 1px solid var(--border-subtle);
    border-bottom: 1px solid var(--border-subtle);
    margin-bottom: 1.25rem;
    background-color: transparent;
}

.hb-kpi-cell {
    padding: 0.75rem 1rem;
    border-right: 1px solid var(--border-subtle);
}

.hb-kpi-cell:first-child {
    padding-left: 0.25rem;
}

.hb-kpi-cell:last-child {
    border-right: none;
}

.hb-kpi-label {
    font-size: 0.72rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--text-muted);
    margin: 0 0 0.2rem 0;
}

.hb-kpi-value {
    font-family: 'JetBrains Mono', monospace;
    font-variant-numeric: tabular-nums;
    font-size: 1.2rem;
    font-weight: 600;
    color: var(--text-primary);
    margin: 0;
    line-height: 1.25;
}

.hb-kpi-sub {
    font-size: 0.75rem;
    color: var(--text-muted);
    margin: 0.15rem 0 0 0;
}

.hb-context-bar {
    padding: 0.6rem 0.85rem;
    margin: 0.5rem 0 0.65rem 0;
    background-color: var(--bg-secondary);
    border-top: 1px solid var(--border-subtle);
    border-bottom: 1px solid var(--border-subtle);
    font-size: 0.84rem;
}
</style>
"""


def aplicar_tema() -> None:
    st.markdown(CSS_AUTORAL, unsafe_allow_html=True)


def cabecalho_pagina(titulo: str, subtitulo: Optional[str] = None) -> None:
    sub_html = f'<p class="hb-page-subtitle">{subtitulo}</p>' if subtitulo else ""
    st.markdown(
        f'<div class="hb-page-header">'
        f'<h1 class="hb-page-title">{titulo}</h1>'
        f"{sub_html}"
        f"</div>",
        unsafe_allow_html=True,
    )


def rotulo_secao(texto: str) -> None:
    st.markdown(f'<div class="hb-section-label">{texto}</div>', unsafe_allow_html=True)


def estado_vazio(titulo: str, detalhe: str) -> None:
    st.markdown(
        f'<div class="hb-empty-state">'
        f'<p class="hb-empty-title">{titulo}</p>'
        f'<p class="hb-empty-detail">{detalhe}</p>'
        f"</div>",
        unsafe_allow_html=True,
    )


def faixa_indicadores(metricas: list[tuple[str, str, Optional[str]]]) -> None:
    """
    Renderiza grade horizontal enxuta de indicadores operacionais [(rotulo, valor, detalhe)].
    """
    if not metricas:
        return
    celulas = []
    for rotulo, valor, detalhe in metricas:
        sub = f'<p class="hb-kpi-sub">{detalhe}</p>' if detalhe else ""
        celulas.append(
            f'<div class="hb-kpi-cell">'
            f'<p class="hb-kpi-label">{rotulo}</p>'
            f'<p class="hb-kpi-value">{valor}</p>'
            f"{sub}"
            f"</div>"
        )
    st.markdown(
        f'<div class="hb-kpi-strip">{"".join(celulas)}</div>',
        unsafe_allow_html=True,
    )
