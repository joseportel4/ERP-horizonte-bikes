from __future__ import annotations

import math
from typing import Optional

import pandas as pd
import streamlit as st


def obter_pagina_atual(
    chave_estado: str,
    assinatura_filtros: str = "",
) -> int:
    """
    Recupera a página atual (base 1) no session_state.
    Sempre que os filtros de busca mudam (`assinatura_filtros`), volta automaticamente à página 1.
    """
    chave_filtro = f"{chave_estado}__filtro"
    if st.session_state.get(chave_filtro) != assinatura_filtros:
        st.session_state[chave_filtro] = assinatura_filtros
        st.session_state[chave_estado] = 1

    pagina = int(st.session_state.get(chave_estado, 1))
    return max(1, pagina)


def render_tabela_selecionavel(
    df: pd.DataFrame,
    *,
    key: str,
    instrucao: str = "Selecione uma linha da tabela para selecionar o registro e abrir as ações.",
) -> Optional[int]:
    """
    Renderiza um st.dataframe interativo (single-row selection) ocupando 100% da largura,
    com a instrução de seleção exibida acima da tabela.
    Retorna o índice (0-based) da linha selecionada no DataFrame atual ou None.
    """
    st.caption(f":material/touch_app: {instrucao}")
    evento = st.dataframe(
        df,
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key=key,
    )

    selecao = getattr(evento, "selection", None)
    linhas = getattr(selecao, "rows", []) if selecao is not None else []
    if not linhas:
        return None

    idx = int(linhas[0])
    if 0 <= idx < len(df):
        return idx
    return None


def render_controles_paginacao(
    *,
    chave_estado: str,
    pagina_atual: int,
    total_registros: int,
    tamanho_pagina: int,
    inicio: int,
    fim: int,
) -> None:
    """Renderiza rodapé enxuto de paginação alinhado com contadores em fonte monoespaçada."""
    if total_registros <= 0:
        return

    total_paginas = max(1, math.ceil(total_registros / max(1, tamanho_pagina)))
    if pagina_atual > total_paginas:
        st.session_state[chave_estado] = total_paginas
        st.rerun()

    col_info, col_ant, col_prox = st.columns(
        [5.8, 1.45, 1.45], vertical_alignment="center"
    )
    with col_info:
        st.markdown(
            f'<span class="hb-mono" style="font-size:0.79rem; color:rgba(244, 237, 224, 0.82);">'
            f"Exibindo {inicio}–{fim} de {total_registros} registros · "
            f"Página {pagina_atual} de {total_paginas}"
            f"</span>",
            unsafe_allow_html=True,
        )
    with col_ant:
        if st.button(
            "Anterior",
            type="secondary",
            icon=":material/chevron_left:",
            use_container_width=True,
            disabled=(pagina_atual <= 1),
            key=f"{chave_estado}_btn_ant",
        ):
            st.session_state[chave_estado] = pagina_atual - 1
            st.rerun()
    with col_prox:
        if st.button(
            "Próxima",
            type="secondary",
            icon=":material/chevron_right:",
            use_container_width=True,
            disabled=(pagina_atual >= total_paginas),
            key=f"{chave_estado}_btn_prox",
        ):
            st.session_state[chave_estado] = pagina_atual + 1
            st.rerun()
