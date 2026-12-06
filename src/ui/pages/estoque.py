from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from src.config.database import get_session_factory
from src.models.base import TipoItem, TipoMovimentacaoEstoque
from src.models.cadastros import Usuario
from src.schemas.cadastros import ProdutoVisaoDTO
from src.schemas.estoque import (
    AjusteInventarioWriteDTO,
    ConsumoOficinaWriteDTO,
    MovimentacaoEstoqueVisaoDTO,
    SaldoEstoqueVisaoDTO,
)
from src.services.catalogo_service import CatalogoService
from src.services.estoque_service import EstoqueService
from src.services.exceptions import ErroDominio
from src.services.rbac import (
    AcaoPermissao,
    ModuloSistema,
    pode_acessar_modulo,
    tem_permissao,
)
from src.ui.components.tabelas import (
    obter_pagina_atual,
    render_controles_paginacao,
    render_tabela_selecionavel,
)
from src.ui.session import obter_contexto_sessao
from src.ui.theme import cabecalho_pagina, estado_vazio, faixa_indicadores, rotulo_secao
from src.utils.formatadores import formatar_moeda_brl

TAMANHO_PAGINA = 20

ROTULOS_TIPO_MOV: dict[str, str] = {
    TipoMovimentacaoEstoque.ENTRADA_COMPRA.value: "Entrada por Compra",
    TipoMovimentacaoEstoque.ESTORNO_COMPRA.value: "Estorno de Compra",
    TipoMovimentacaoEstoque.CONSUMO_OFICINA.value: "Consumo de Oficina (Bancada)",
    TipoMovimentacaoEstoque.AJUSTE_ENTRADA.value: "Ajuste de Inventário (+)",
    TipoMovimentacaoEstoque.AJUSTE_SAIDA.value: "Ajuste de Inventário (-)",
    TipoMovimentacaoEstoque.SAIDA_VENDA.value: "Saída por Venda",
    TipoMovimentacaoEstoque.ESTORNO_VENDA.value: "Estorno de Venda",
    TipoMovimentacaoEstoque.SAIDA_OS.value: "Aplicação em OS",
    TipoMovimentacaoEstoque.ESTORNO_OS.value: "Estorno de OS",
}

ROTULOS_SITUACAO: dict[str, str] = {
    "ZERADO": "Sem saldo",
    "CRITICO": "Crítico (<= mín.)",
    "NORMAL": "Normal",
}


def _extrair_mensagem_erro(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        erros = exc.errors()
        if erros:
            msg = str(erros[0].get("msg", "Dados inválidos."))
            return msg.replace("Value error, ", "")
    return str(exc)


def _formatar_data_hora_br(dt) -> str:
    if dt is None:
        return "—"
    return dt.astimezone().strftime("%d/%m/%Y %H:%M")


# =============================================================================
# MODAIS (st.dialog) — AJUSTE, CONSUMO DE BANCADA E EXTRATO POR ITEM
# =============================================================================


@st.dialog("Ajuste Manual de Inventário", width="large")
def modal_ajuste_inventario(
    ator: Usuario,
    produto_fixo: Optional[SaldoEstoqueVisaoDTO] = None,
) -> None:
    SessionLocal = get_session_factory()
    cat_svc = CatalogoService()
    est_svc = EstoqueService()

    produto_escolhido_id: Optional[uuid.UUID] = None
    custo_atual_ref: Optional[Decimal] = None
    unidade_ref = "UN"
    saldo_ref = 0

    if produto_fixo is not None:
        st.markdown(
            f'<div class="hb-context-bar">'
            f'Item selecionado: <span class="hb-mono"><b>{produto_fixo.sku}</b></span> · '
            f"<b>{produto_fixo.nome}</b> · Saldo atual: "
            f'<span class="hb-mono">{produto_fixo.estoque_atual} {produto_fixo.unidade}</span>'
            f"</div>",
            unsafe_allow_html=True,
        )
        produto_escolhido_id = produto_fixo.id
        custo_atual_ref = produto_fixo.custo_medio
        unidade_ref = produto_fixo.unidade
        saldo_ref = produto_fixo.estoque_atual
    else:
        termo = st.text_input(
            "Pesquisar item ativo (SKU, nome ou localização)",
            placeholder="Digite para filtrar (exibe até 20 resultados)...",
            key="busca_modal_ajuste_prod",
        )
        with SessionLocal() as session:
            opcoes: list[ProdutoVisaoDTO] = cat_svc.buscar_produtos_rapido(
                session, ator, busca=termo, limite=20
            )

        if not opcoes:
            st.info("Nenhum item ativo encontrado para o termo informado.")
            return

        mapa_opcoes = {
            f"{p.sku} — {p.nome} (Saldo: {p.estoque_atual} {p.unidade})": p
            for p in opcoes
        }
        rotulo_sel = st.selectbox(
            "Item para ajuste *",
            options=list(mapa_opcoes.keys()),
            key="sel_modal_ajuste_prod",
        )
        prod_sel = mapa_opcoes[rotulo_sel]
        produto_escolhido_id = prod_sel.id
        custo_atual_ref = prod_sel.custo_medio
        unidade_ref = prod_sel.unidade
        saldo_ref = prod_sel.estoque_atual

    c1, c2 = st.columns([1.4, 1])
    with c1:
        opcoes_tipo = {
            "Entrada de ajuste (sobra de contagem / carga inicial)": "AJUSTE_ENTRADA",
            "Saída de ajuste (perda, avaria ou quebra)": "AJUSTE_SAIDA",
        }
        rotulo_tipo = st.selectbox(
            "Natureza do ajuste *",
            options=list(opcoes_tipo.keys()),
            key="tipo_modal_ajuste",
        )
        tipo_escolhido = opcoes_tipo[rotulo_tipo]
    with c2:
        quantidade = st.number_input(
            f"Quantidade ({unidade_ref}) *",
            min_value=1,
            step=1,
            value=1,
            key="qtd_modal_ajuste",
        )

    custo_informado: Optional[Decimal] = None
    if tipo_escolhido == "AJUSTE_ENTRADA":
        custo_sugerido = (
            float(custo_atual_ref)
            if custo_atual_ref is not None and custo_atual_ref > Decimal("0.00")
            else 0.0
        )
        ajuda_custo = (
            "Pré-preenchido com o custo médio atual. Altere apenas se desejar valorar esta entrada com custo específico."
            if custo_sugerido > 0
            else "Este item ainda não possui custo médio histórico. Informe o custo unitário para valorar o estoque."
        )
        valor_custo_num = st.number_input(
            "Custo unitário da entrada (R$) *",
            min_value=0.0,
            step=0.50,
            format="%.2f",
            value=custo_sugerido,
            help=ajuda_custo,
            key="custo_modal_ajuste",
        )
        if valor_custo_num > 0:
            custo_informado = Decimal(f"{valor_custo_num:.2f}")
    else:
        st.caption(
            f"Saldo resultante após saída: {max(0, saldo_ref - int(quantidade))} {unidade_ref} "
            f"(disponível atualmente: {saldo_ref} {unidade_ref})."
        )

    motivo = st.text_area(
        "Justificativa obrigatória para auditoria *",
        placeholder="Ex.: Contagem cíclica mensal na prateleira B2 / Avaria identificada na embalagem",
        height=76,
        key="motivo_modal_ajuste",
    )

    if st.button(
        "Confirmar ajuste de inventário",
        type="primary",
        icon=":material/check_circle:",
        use_container_width=True,
    ):
        try:
            dto = AjusteInventarioWriteDTO(
                produto_id=produto_escolhido_id,
                tipo=tipo_escolhido,
                quantidade=int(quantidade),
                motivo=motivo,
                custo_unitario=custo_informado,
            )
            with SessionLocal() as session:
                est_svc.registrar_ajuste_inventario(session, ator, dto)
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


@st.dialog("Requisição de Insumo para Bancada", width="large")
def modal_consumo_oficina(
    ator: Usuario,
    insumo_fixo: Optional[SaldoEstoqueVisaoDTO] = None,
) -> None:
    st.caption(
        ":material/science: Registra a baixa de embalagem fechada (graxa, fluido, óleo ou desengraxante) "
        "aberta para uso compartilhado na oficina (RN-EST-05)."
    )
    SessionLocal = get_session_factory()
    cat_svc = CatalogoService()
    est_svc = EstoqueService()

    insumo_id: Optional[uuid.UUID] = None
    unidade_ref = "UN"
    saldo_ref = 0

    if insumo_fixo is not None:
        st.markdown(
            f'<div class="hb-context-bar">'
            f'Insumo selecionado: <span class="hb-mono"><b>{insumo_fixo.sku}</b></span> · '
            f"<b>{insumo_fixo.nome}</b> · Disponível: "
            f'<span class="hb-mono">{insumo_fixo.estoque_atual} {insumo_fixo.unidade}</span>'
            f"</div>",
            unsafe_allow_html=True,
        )
        insumo_id = insumo_fixo.id
        unidade_ref = insumo_fixo.unidade
        saldo_ref = insumo_fixo.estoque_atual
    else:
        termo = st.text_input(
            "Pesquisar insumo de oficina (SKU ou nome)",
            placeholder="Digite para filtrar insumos ativos (exibe até 20 resultados)...",
            key="busca_modal_consumo_ins",
        )
        with SessionLocal() as session:
            opcoes = cat_svc.buscar_produtos_rapido(
                session,
                ator,
                busca=termo,
                tipo_item=TipoItem.INSUMO_OFICINA.value,
                limite=20,
            )

        if not opcoes:
            st.info(
                "Nenhum item classificado como Insumo de Oficina ativo foi encontrado."
            )
            return

        mapa_opcoes = {
            f"{p.sku} — {p.nome} (Disponível: {p.estoque_atual} {p.unidade})": p
            for p in opcoes
        }
        rotulo_sel = st.selectbox(
            "Insumo requisitado *",
            options=list(mapa_opcoes.keys()),
            key="sel_modal_consumo_ins",
        )
        escolhido = mapa_opcoes[rotulo_sel]
        insumo_id = escolhido.id
        unidade_ref = escolhido.unidade
        saldo_ref = escolhido.estoque_atual

    quantidade = st.number_input(
        f"Quantidade de embalagens fechadas ({unidade_ref}) *",
        min_value=1,
        step=1,
        value=1,
        help=f"Saldo disponível no almoxarifado: {saldo_ref} {unidade_ref}.",
        key="qtd_modal_consumo",
    )
    motivo = st.text_input(
        "Bancada / observação de uso *",
        placeholder="Ex.: Reposição da Bancada 01 — início de pote novo",
        key="motivo_modal_consumo",
    )

    if st.button(
        "Registrar baixa para bancada",
        type="primary",
        icon=":material/science:",
        use_container_width=True,
    ):
        try:
            dto = ConsumoOficinaWriteDTO(
                produto_id=insumo_id,
                quantidade=int(quantidade),
                motivo=motivo,
            )
            with SessionLocal() as session:
                est_svc.requisitar_insumo_oficina(session, ator, dto)
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


@st.dialog("Extrato do Item no Livro-Razão", width="large")
def modal_extrato_produto(ator: Usuario, item: SaldoEstoqueVisaoDTO) -> None:
    pode_ver_custo = tem_permissao(ator, AcaoPermissao.VER_PRECO_CUSTO)
    st.markdown(
        f'<div class="hb-context-bar">'
        f'<span class="hb-mono"><b>{item.sku}</b></span> · <b>{item.nome}</b> · '
        f'Saldo atual: <span class="hb-mono"><b>{item.estoque_atual} {item.unidade}</b></span> '
        f'(Mínimo: <span class="hb-mono">{item.estoque_minimo} {item.unidade}</span>)'
        f"</div>",
        unsafe_allow_html=True,
    )

    SessionLocal = get_session_factory()
    est_svc = EstoqueService()
    with SessionLocal() as session:
        pag = est_svc.listar_movimentacoes_paginado(
            session,
            ator,
            produto_id=item.id,
            pagina=1,
            tamanho_pagina=30,
        )

    if not pag.itens:
        estado_vazio(
            "Sem movimentações registradas",
            "Este item ainda não teve entradas, baixas ou ajustes de inventário.",
            icone="history",
        )
        return

    linhas = []
    for m in pag.itens:
        sinal = "+" if m.natureza == "ENTRADA" else "-"
        registro = {
            "Data/Hora": _formatar_data_hora_br(m.criado_em),
            "Operação": ROTULOS_TIPO_MOV.get(m.tipo, m.tipo),
            "Qtd.": f"{sinal}{m.quantidade} {m.produto_unidade}",
            "Saldo": f"{m.saldo_anterior} -> {m.saldo_posterior}",
            "Origem": m.origem_rotulo,
            "Responsável": m.usuario_nome,
            "Observação / Motivo": m.motivo or "—",
        }
        if pode_ver_custo:
            registro["Custo Unit."] = (
                formatar_moeda_brl(m.custo_unitario)
                if m.custo_unitario is not None
                else "—"
            )
        linhas.append(registro)

    st.dataframe(pd.DataFrame(linhas), width="stretch", hide_index=True)
    if pag.total > len(pag.itens):
        st.caption(
            f"Exibindo as {len(pag.itens)} movimentações mais recentes de {pag.total}. "
            "Use a aba Livro-Razão para filtrar por período completo."
        )


# =============================================================================
# ABAS DA TELA DE ESTOQUE
# =============================================================================


def render_aba_saldos(ator: Usuario) -> None:
    SessionLocal = get_session_factory()
    cat_svc = CatalogoService()
    est_svc = EstoqueService()

    pode_ver_custo = tem_permissao(ator, AcaoPermissao.VER_PRECO_CUSTO)
    pode_ajustar = tem_permissao(ator, AcaoPermissao.AJUSTAR_INVENTARIO)
    pode_consumo = tem_permissao(ator, AcaoPermissao.REQUISITAR_INSUMO_OFICINA)

    with SessionLocal() as session:
        categorias = cat_svc.listar_categorias(session, ator, apenas_ativas=True)

    with st.container(border=True):
        f1, f2, f3, f4 = st.columns(
            [2.6, 1.8, 1.6, 1.8], vertical_alignment="bottom"
        )
        with f1:
            busca = st.text_input(
                "Buscar item",
                placeholder="SKU, nome ou localização física...",
                key="est_filtro_busca",
            )
        with f2:
            mapa_cat: dict[str, Optional[uuid.UUID]] = {"Todas as categorias": None}
            for c in categorias:
                mapa_cat[c.nome] = c.id
            rotulo_cat = st.selectbox(
                "Categoria",
                options=list(mapa_cat.keys()),
                key="est_filtro_cat",
            )
            categoria_id = mapa_cat[rotulo_cat]
        with f3:
            mapa_tipo = {
                "Todos os tipos": None,
                "Revenda (Loja/OS)": TipoItem.REVENDA.value,
                "Insumo de Oficina": TipoItem.INSUMO_OFICINA.value,
            }
            rotulo_tipo = st.selectbox(
                "Natureza",
                options=list(mapa_tipo.keys()),
                key="est_filtro_tipo",
            )
            tipo_item = mapa_tipo[rotulo_tipo]
        with f4:
            escopo = st.selectbox(
                "Recorte de saldo",
                options=[
                    "Todos os ativos",
                    "Apenas estoque crítico (<= mín.)",
                    "Incluir inativos",
                ],
                key="est_filtro_escopo",
            )

    apenas_criticos = escopo == "Apenas estoque crítico (<= mín.)"
    apenas_ativos = escopo != "Incluir inativos"

    assinatura = f"{busca}|{categoria_id}|{tipo_item}|{escopo}"
    pagina_atual = obter_pagina_atual("est_pag_saldos", assinatura)

    with SessionLocal() as session:
        pag = est_svc.listar_saldos_paginado(
            session,
            ator,
            busca=busca,
            categoria_id=categoria_id,
            tipo_item=tipo_item,
            apenas_criticos=apenas_criticos,
            apenas_ativos=apenas_ativos,
            pagina=pagina_atual,
            tamanho_pagina=TAMANHO_PAGINA,
        )

    if not pag.itens:
        estado_vazio(
            "Nenhum item encontrado para este recorte",
            "Ajuste os filtros de busca ou cadastre novos produtos e insumos em Cadastros Mestres.",
            icone="inventory_2",
        )
        return

    linhas_df = []
    for item in pag.itens:
        linha = {
            "SKU": item.sku,
            "Item": item.nome,
            "Natureza": (
                "Revenda" if item.tipo_item == TipoItem.REVENDA.value else "Insumo Oficina"
            ),
            "Categoria": item.categoria_nome,
            "Localização": item.localizacao or "—",
            "Saldo": f"{item.estoque_atual} {item.unidade}",
            "Mínimo": f"{item.estoque_minimo} {item.unidade}",
            "Situação": ROTULOS_SITUACAO.get(item.situacao_estoque, item.situacao_estoque),
            "Preço Venda": (
                formatar_moeda_brl(item.preco_venda)
                if item.preco_venda is not None
                else "Uso interno"
            ),
        }
        if pode_ver_custo:
            linha["Custo Médio"] = (
                formatar_moeda_brl(item.custo_medio)
                if item.custo_medio is not None
                else "—"
            )
            linha["Valor Total"] = (
                formatar_moeda_brl(item.valor_total_item)
                if item.valor_total_item is not None
                else "—"
            )
        if not apenas_ativos:
            linha["Cadastro"] = "Ativo" if item.ativo else "Inativo"
        linhas_df.append(linha)

    idx_sel = render_tabela_selecionavel(
        pd.DataFrame(linhas_df),
        key=f"tbl_est_saldos_{pag.pagina}",
        instrucao="Clique em um item da tabela para abrir o extrato individual, ajustar saldo ou requisitar para bancada.",
    )

    if idx_sel is not None:
        item_sel = pag.itens[idx_sel]
        st.markdown(
            f'<div class="hb-context-bar">'
            f'Selecionado: <span class="hb-mono"><b>{item_sel.sku}</b></span> · '
            f"<b>{item_sel.nome}</b> · Saldo disponível: "
            f'<span class="hb-mono">{item_sel.estoque_atual} {item_sel.unidade}</span>'
            f"</div>",
            unsafe_allow_html=True,
        )

        pode_ajustar_item = pode_ajustar and item_sel.ativo
        pode_baixar_insumo = (
            pode_consumo
            and item_sel.ativo
            and item_sel.tipo_item == TipoItem.INSUMO_OFICINA.value
        )

        b1, b2, b3, _esp = st.columns([2.2, 2.2, 2.6, 3.0])
        with b1:
            if st.button(
                "Ver extrato do item",
                type="secondary",
                icon=":material/history:",
                use_container_width=True,
                key="ctx_est_extrato",
            ):
                modal_extrato_produto(ator, item_sel)
        with b2:
            if pode_ajustar_item:
                if st.button(
                    "Ajustar saldo",
                    type="secondary",
                    icon=":material/tune:",
                    use_container_width=True,
                    key="ctx_est_ajustar",
                ):
                    modal_ajuste_inventario(ator, produto_fixo=item_sel)
        with b3:
            if pode_baixar_insumo:
                if st.button(
                    "Baixar embalagem p/ bancada",
                    type="secondary",
                    icon=":material/science:",
                    use_container_width=True,
                    key="ctx_est_consumo",
                ):
                    modal_consumo_oficina(ator, insumo_fixo=item_sel)

    render_controles_paginacao(
        chave_estado="est_pag_saldos",
        pagina_atual=pag.pagina,
        total_registros=pag.total,
        tamanho_pagina=pag.tamanho_pagina,
        inicio=pag.inicio_intervalo,
        fim=pag.fim_intervalo,
    )


def render_aba_livro_razao(ator: Usuario) -> None:
    SessionLocal = get_session_factory()
    est_svc = EstoqueService()
    pode_ver_custo = tem_permissao(ator, AcaoPermissao.VER_PRECO_CUSTO)

    dt_ini: Optional[date] = None
    dt_fim: Optional[date] = None

    with st.container(border=True):
        c1, c2, c3 = st.columns([3.0, 2.2, 1.8], vertical_alignment="bottom")
        with c1:
            busca = st.text_input(
                "Filtrar movimentações",
                placeholder="SKU, nome do item ou justificativa...",
                key="mov_filtro_busca",
            )
        with c2:
            mapa_tipos: dict[str, Optional[str]] = {"Todos os tipos de movimento": None}
            for cod, rot in ROTULOS_TIPO_MOV.items():
                mapa_tipos[rot] = cod
            rot_tipo = st.selectbox(
                "Tipo de operação",
                options=list(mapa_tipos.keys()),
                key="mov_filtro_tipo",
            )
            tipo_escolhido = mapa_tipos[rot_tipo]
        with c3:
            filtrar_datas = st.checkbox(
                "Filtrar por período",
                value=False,
                key="mov_chk_periodo",
            )

        if filtrar_datas:
            d1, d2, _ = st.columns([1.8, 1.8, 4.4], vertical_alignment="bottom")
            with d1:
                dt_ini = st.date_input(
                    "Data inicial",
                    value=date.today() - timedelta(days=30),
                    format="DD/MM/YYYY",
                    key="mov_dt_ini",
                )
            with d2:
                dt_fim = st.date_input(
                    "Data final",
                    value=date.today(),
                    format="DD/MM/YYYY",
                    key="mov_dt_fim",
                )

    assinatura = f"{busca}|{tipo_escolhido}|{filtrar_datas}|{dt_ini}|{dt_fim}"
    pagina_atual = obter_pagina_atual("est_pag_razao", assinatura)

    try:
        with SessionLocal() as session:
            pag = est_svc.listar_movimentacoes_paginado(
                session,
                ator,
                busca=busca,
                tipo=tipo_escolhido,
                data_inicial=dt_ini,
                data_final=dt_fim,
                pagina=pagina_atual,
                tamanho_pagina=TAMANHO_PAGINA,
            )
    except ErroDominio as exc:
        st.error(str(exc))
        return

    if not pag.itens:
        estado_vazio(
            "Nenhuma movimentação encontrada",
            "O livro-razão registra automaticamente todas as entradas de compras, baixas operacionais, estornos e ajustes.",
            icone="receipt_long",
        )
        return

    linhas_mov = []
    for m in pag.itens:
        sinal = "+" if m.natureza == "ENTRADA" else "-"
        reg = {
            "Data/Hora": _formatar_data_hora_br(m.criado_em),
            "SKU": m.produto_sku,
            "Item": m.produto_nome,
            "Tipo": ROTULOS_TIPO_MOV.get(m.tipo, m.tipo),
            "Qtd.": f"{sinal}{m.quantidade} {m.produto_unidade}",
            "Saldo (Ant. -> Post.)": f"{m.saldo_anterior} -> {m.saldo_posterior}",
            "Origem": m.origem_rotulo,
            "Responsável": m.usuario_nome,
            "Motivo / Obs.": m.motivo or "—",
        }
        if pode_ver_custo:
            reg["Custo Unit."] = (
                formatar_moeda_brl(m.custo_unitario)
                if m.custo_unitario is not None
                else "—"
            )
        linhas_mov.append(reg)

    idx_mov = render_tabela_selecionavel(
        pd.DataFrame(linhas_mov),
        key=f"tbl_est_razao_{pag.pagina}",
        instrucao="Clique em uma linha para inspecionar a descrição completa de auditoria.",
    )
    if idx_mov is not None:
        m_sel: MovimentacaoEstoqueVisaoDTO = pag.itens[idx_mov]
        rotulo_secao("Detalhe de Auditoria do Registro", icone="policy")
        st.markdown(
            f'<div class="hb-context-bar">'
            f"<b>{ROTULOS_TIPO_MOV.get(m_sel.tipo, m_sel.tipo)}</b> · "
            f'<span class="hb-mono">{m_sel.produto_sku}</span> ({m_sel.produto_nome}) · '
            f"Origem: <b>{m_sel.origem_rotulo}</b> · "
            f"Executado por <b>{m_sel.usuario_nome}</b> em "
            f'<span class="hb-mono">{_formatar_data_hora_br(m_sel.criado_em)}</span><br/>'
            f"Motivo / Observação: <b>{m_sel.motivo or 'Sem observações adicionais.'}</b>"
            f"</div>",
            unsafe_allow_html=True,
        )

    render_controles_paginacao(
        chave_estado="est_pag_razao",
        pagina_atual=pag.pagina,
        total_registros=pag.total,
        tamanho_pagina=pag.tamanho_pagina,
        inicio=pag.inicio_intervalo,
        fim=pag.fim_intervalo,
    )


def render() -> None:
    _usuario_real, usuario_efetivo = obter_contexto_sessao()
    if not pode_acessar_modulo(usuario_efetivo, ModuloSistema.ESTOQUE):
        st.error("Acesso não autorizado a este módulo.")
        return

    pode_ajustar = tem_permissao(usuario_efetivo, AcaoPermissao.AJUSTAR_INVENTARIO)
    pode_consumo = tem_permissao(
        usuario_efetivo, AcaoPermissao.REQUISITAR_INSUMO_OFICINA
    )

    if pode_ajustar and pode_consumo:
        col_hdr, col_btn1, col_btn2 = st.columns(
            [5.2, 2.5, 2.3], vertical_alignment="center"
        )
        with col_hdr:
            cabecalho_pagina(
                "Estoque e Insumos",
                "Saldos disponíveis, alertas de ponto de reposição, requisição para bancada e livro-razão imutável.",
                icone="inventory_2",
            )
        with col_btn1:
            if st.button(
                "Requisitar insumo p/ bancada",
                type="secondary",
                icon=":material/science:",
                use_container_width=True,
            ):
                modal_consumo_oficina(usuario_efetivo)
        with col_btn2:
            if st.button(
                "Ajuste de inventário",
                type="primary",
                icon=":material/tune:",
                use_container_width=True,
            ):
                modal_ajuste_inventario(usuario_efetivo)
    elif pode_ajustar:
        col_hdr, col_btn = st.columns([7.5, 2.5], vertical_alignment="center")
        with col_hdr:
            cabecalho_pagina(
                "Estoque e Insumos",
                "Saldos disponíveis, alertas de ponto de reposição, requisição para bancada e livro-razão imutável.",
                icone="inventory_2",
            )
        with col_btn:
            if st.button(
                "Ajuste de inventário",
                type="primary",
                icon=":material/tune:",
                use_container_width=True,
            ):
                modal_ajuste_inventario(usuario_efetivo)
    elif pode_consumo:
        col_hdr, col_btn = st.columns([7.2, 2.8], vertical_alignment="center")
        with col_hdr:
            cabecalho_pagina(
                "Estoque e Insumos",
                "Saldos disponíveis, alertas de ponto de reposição, requisição para bancada e livro-razão imutável.",
                icone="inventory_2",
            )
        with col_btn:
            if st.button(
                "Requisitar insumo p/ bancada",
                type="primary",
                icon=":material/science:",
                use_container_width=True,
            ):
                modal_consumo_oficina(usuario_efetivo)
    else:
        cabecalho_pagina(
            "Estoque e Insumos",
            "Saldos disponíveis, alertas de ponto de reposição, requisição para bancada e livro-razão imutável.",
            icone="inventory_2",
        )

    SessionLocal = get_session_factory()
    est_svc = EstoqueService()
    with SessionLocal() as session:
        resumo = est_svc.obter_resumo(session, usuario_efetivo)

    metricas: list[tuple] = [
        ("Itens Ativos", str(resumo.total_ativos), "Catálogo operacional", "inventory_2"),
        (
            "Ponto de Reposição",
            str(resumo.total_criticos),
            "Saldo menor ou igual ao estoque mínimo",
            "warning",
        ),
        (
            "Sem Saldo",
            str(resumo.total_zerados),
            "Saldo igual a zero",
            "production_quantity_limits",
        ),
    ]
    if resumo.valor_total_estoque is not None:
        metricas.append(
            (
                "Valor em Estoque",
                formatar_moeda_brl(resumo.valor_total_estoque),
                "Pelo custo médio ponderado",
                "payments",
            )
        )
    faixa_indicadores(metricas)

    aba_saldos, aba_razao = st.tabs(
        [":material/warehouse: Posição de Saldos", ":material/receipt_long: Livro-Razão"]
    )
    with aba_saldos:
        render_aba_saldos(usuario_efetivo)
    with aba_razao:
        render_aba_livro_razao(usuario_efetivo)


if "_hb_usuario_real_atual" in st.session_state:
    render()
