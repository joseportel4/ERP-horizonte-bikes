from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Optional

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from src.config.database import get_session_factory
from src.models.base import FormaPagamento, StatusCompra
from src.models.cadastros import Fornecedor, Usuario
from src.schemas.compras import (
    CancelamentoCompraDTO,
    CompraDetalheDTO,
    CompraVisaoDTO,
    CompraWriteDTO,
    ItemCompraWriteDTO,
    RecebimentoCompraDTO,
)
from src.schemas.financeiro import CondicaoPagamentoDTO
from src.services.catalogo_service import CatalogoService
from src.services.compra_service import CompraService
from src.services.estoque_service import calcular_novo_custo_medio
from src.services.exceptions import ErroDominio
from src.services.financeiro_service import FinanceiroService
from src.services.fornecedor_service import FornecedorService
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
CHAVE_CARRINHO_COMPRA = "_hb_carrinho_compra"
CHAVE_ORIGEM_CARRINHO = "_hb_carrinho_compra_origem"

ROTULOS_STATUS_COMPRA: dict[str, str] = {
    StatusCompra.ABERTA.value: "Aberta (Aguardando)",
    StatusCompra.RECEBIDA.value: "Recebida",
    StatusCompra.CANCELADA.value: "Cancelada / Estornada",
}

OPCOES_FORMA_PAGTO: dict[str, Optional[FormaPagamento]] = {
    "Definir na liquidação (Boleto / A prazo)": FormaPagamento.BOLETO,
    "PIX": FormaPagamento.PIX,
    "Transferência Bancária": FormaPagamento.TRANSFERENCIA,
    "Cartão de Crédito Corporativo": FormaPagamento.CARTAO_CREDITO,
    "Cartão de Débito": FormaPagamento.CARTAO_DEBITO,
    "Dinheiro": FormaPagamento.DINHEIRO,
}


def _extrair_mensagem_erro(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        erros = exc.errors()
        if erros:
            msg = str(erros[0].get("msg", "Dados inválidos."))
            return msg.replace("Value error, ", "")
    return str(exc)


def _formatar_data_br(d: Optional[date]) -> str:
    if d is None:
        return "—"
    return d.strftime("%d/%m/%Y")


def _formatar_data_hora_br(dt) -> str:
    if dt is None:
        return "—"
    return dt.astimezone().strftime("%d/%m/%Y %H:%M")


def _preparar_carrinho_modal(detalhe_edicao: Optional[CompraDetalheDTO]) -> None:
    identificador = str(detalhe_edicao.id) if detalhe_edicao is not None else "NOVO"
    if st.session_state.get(CHAVE_ORIGEM_CARRINHO) == identificador:
        return

    st.session_state[CHAVE_ORIGEM_CARRINHO] = identificador
    if detalhe_edicao is None:
        st.session_state[CHAVE_CARRINHO_COMPRA] = []
    else:
        st.session_state[CHAVE_CARRINHO_COMPRA] = [
            {
                "produto_id": str(it.produto_id),
                "sku": it.produto_sku,
                "nome": it.produto_nome,
                "tipo": it.produto_tipo,
                "unidade": it.produto_unidade,
                "quantidade": int(it.quantidade),
                "custo_unitario": str(it.custo_unitario),
            }
            for it in detalhe_edicao.itens
        ]


def _limpar_carrinho_modal() -> None:
    st.session_state.pop(CHAVE_CARRINHO_COMPRA, None)
    st.session_state.pop(CHAVE_ORIGEM_CARRINHO, None)


def _render_bloco_condicao_pagamento(
    *,
    valor_total: Decimal,
    prefixo_key: str,
) -> tuple[CondicaoPagamentoDTO, Optional[str]]:
    rotulo_secao("Condição de Pagamento (Contas a Pagar)", icone="payments")
    p1, p2, p3, p4 = st.columns([2.2, 1.1, 1.4, 1.3], vertical_alignment="bottom")
    with p1:
        rot_forma = st.selectbox(
            "Forma de pagamento prevista",
            options=list(OPCOES_FORMA_PAGTO.keys()),
            key=f"{prefixo_key}_forma",
        )
        forma_escolhida = OPCOES_FORMA_PAGTO[rot_forma]
    with p2:
        total_parcelas = int(
            st.number_input(
                "Parcelas *",
                min_value=1,
                max_value=24,
                step=1,
                value=1,
                key=f"{prefixo_key}_n_parc",
            )
        )
    with p3:
        primeiro_venc = st.date_input(
            "1º vencimento *",
            value=date.today() + timedelta(days=30 if total_parcelas > 1 else 0),
            format="DD/MM/YYYY",
            key=f"{prefixo_key}_venc1",
        )
    with p4:
        intervalo_dias = int(
            st.number_input(
                "Intervalo (dias)",
                min_value=1 if total_parcelas > 1 else 0,
                max_value=365,
                step=1,
                value=30 if total_parcelas > 1 else 0,
                disabled=(total_parcelas == 1),
                key=f"{prefixo_key}_interv",
            )
        )

    obs_fin = st.text_input(
        "Observações para o financeiro (opcional)",
        placeholder="Ex.: Boleto enviado junto ao DANFE / PIX chave CNPJ",
        key=f"{prefixo_key}_obs_fin",
    )

    condicao = CondicaoPagamentoDTO(
        total_parcelas=total_parcelas,
        primeiro_vencimento=primeiro_venc,
        intervalo_dias=intervalo_dias if total_parcelas > 1 else 0,
        forma_pagamento=forma_escolhida,
    )

    if valor_total > Decimal("0.00"):
        try:
            previas = FinanceiroService().prever_parcelas(valor_total, condicao)
            df_prev = pd.DataFrame(
                [
                    {
                        "Parcela": f"{p.numero_parcela}/{p.total_parcelas}",
                        "Vencimento": _formatar_data_br(p.data_vencimento),
                        "Valor (R$)": formatar_moeda_brl(p.valor_original),
                    }
                    for p in previas
                ]
            )
            st.dataframe(df_prev, width="stretch", hide_index=True)
        except (ErroDominio, ValueError) as exc:
            st.warning(str(exc))

    return condicao, obs_fin


# =============================================================================
# MODAIS (st.dialog) — NOVO/EDITAR PEDIDO, RECEBIMENTO, DETALHE E ESTORNO
# =============================================================================


@st.dialog("Pedido de Compra", width="large")
def modal_pedido_compra(
    ator: Usuario,
    detalhe_edicao: Optional[CompraDetalheDTO] = None,
) -> None:
    edicao = detalhe_edicao is not None
    _preparar_carrinho_modal(detalhe_edicao)

    SessionLocal = get_session_factory()
    forn_svc = FornecedorService()
    cat_svc = CatalogoService()
    cmp_svc = CompraService()

    # 1. Seleção de Fornecedor (LIMIT 20)
    termo_forn = st.text_input(
        "Pesquisar fornecedor ativo (razão social, fantasia ou CNPJ/CPF)",
        placeholder="Digite para filtrar fornecedores (exibe até 20 resultados)...",
        key="cmp_modal_busca_forn",
    )
    with SessionLocal() as session:
        fornecedores: list[Fornecedor] = forn_svc.buscar_fornecedores_rapido(
            session,
            ator,
            busca=termo_forn,
            incluir_id=detalhe_edicao.fornecedor_id if edicao and detalhe_edicao else None,
            limite=20,
        )

    if not fornecedores:
        st.info(
            "Nenhum fornecedor ativo encontrado. Cadastre o fornecedor antes de registrar o pedido."
        )
        return

    mapa_forn = {
        f"{f.nome_fantasia or f.razao_social} · {f.cnpj_cpf}": f for f in fornecedores
    }
    chaves_forn = list(mapa_forn.keys())
    idx_forn_padrao = 0
    if edicao and detalhe_edicao is not None:
        for idx, ch in enumerate(chaves_forn):
            if mapa_forn[ch].id == detalhe_edicao.fornecedor_id:
                idx_forn_padrao = idx
                break

    rotulo_forn = st.selectbox(
        "Fornecedor *",
        options=chaves_forn,
        index=idx_forn_padrao,
        key="cmp_modal_sel_forn",
    )
    fornecedor_escolhido = mapa_forn[rotulo_forn]

    c1, c2 = st.columns([1, 1.4])
    with c1:
        data_emissao = st.date_input(
            "Data de emissão *",
            value=detalhe_edicao.data_emissao if edicao and detalhe_edicao else date.today(),
            format="DD/MM/YYYY",
            key="cmp_modal_dt_emissao",
        )
    with c2:
        numero_nota = st.text_input(
            "Número da Nota Fiscal (opcional na abertura)",
            value=(detalhe_edicao.numero_nota or "") if edicao and detalhe_edicao else "",
            placeholder="Ex.: NF-e 000.458.120",
            key="cmp_modal_num_nota",
        )

    observacoes = st.text_input(
        "Observações do pedido",
        value=(detalhe_edicao.observacoes or "") if edicao and detalhe_edicao else "",
        placeholder="Condições comerciais, prazo de entrega acordado ou transportadora...",
        key="cmp_modal_obs",
    )

    # 2. Construtor de Itens do Pedido (LIMIT 20)
    rotulo_secao("Adicionar Itens ao Pedido", icone="add_shopping_cart")
    termo_prod = st.text_input(
        "Buscar produto ou insumo ativo (SKU ou nome)",
        placeholder="Digite o SKU ou parte do nome para localizar o item...",
        key="cmp_modal_busca_prod",
    )
    with SessionLocal() as session:
        opcoes_prod = cat_svc.buscar_produtos_rapido(
            session, ator, busca=termo_prod, limite=20
        )

    if opcoes_prod:
        mapa_prod = {
            f"{p.sku} — {p.nome} [{p.unidade}] · Saldo: {p.estoque_atual} · Custo médio: {formatar_moeda_brl(p.custo_medio or Decimal('0.00'))}": p
            for p in opcoes_prod
        }
        rot_prod = st.selectbox(
            "Item do catálogo",
            options=list(mapa_prod.keys()),
            key="cmp_modal_sel_prod",
        )
        prod_sel = mapa_prod[rot_prod]
        custo_sugerido = (
            float(prod_sel.custo_medio)
            if prod_sel.custo_medio and prod_sel.custo_medio > Decimal("0.00")
            else 10.0
        )

        ic1, ic2, ic3 = st.columns([1.1, 1.3, 1.6], vertical_alignment="bottom")
        with ic1:
            qtd_add = int(
                st.number_input(
                    f"Qtd. ({prod_sel.unidade})",
                    min_value=1,
                    step=1,
                    value=1,
                    key="cmp_modal_qtd_add",
                )
            )
        with ic2:
            custo_add = st.number_input(
                "Custo unitário (R$)",
                min_value=0.01,
                step=0.50,
                format="%.2f",
                value=custo_sugerido,
                key=f"cmp_modal_custo_add_{prod_sel.sku}",
            )
        with ic3:
            if st.button(
                "Incluir item na lista",
                type="secondary",
                icon=":material/add_circle:",
                use_container_width=True,
                key="cmp_btn_add_item",
            ):
                carrinho: list[dict[str, Any]] = list(
                    st.session_state.get(CHAVE_CARRINHO_COMPRA, [])
                )
                custo_dec = Decimal(f"{custo_add:.2f}")
                atualizado = False
                for existente in carrinho:
                    if existente["produto_id"] == str(prod_sel.id):
                        existente["quantidade"] = int(existente["quantidade"]) + qtd_add
                        existente["custo_unitario"] = str(custo_dec)
                        atualizado = True
                        break
                if not atualizado:
                    carrinho.append(
                        {
                            "produto_id": str(prod_sel.id),
                            "sku": prod_sel.sku,
                            "nome": prod_sel.nome,
                            "tipo": prod_sel.tipo_item,
                            "unidade": prod_sel.unidade,
                            "quantidade": qtd_add,
                            "custo_unitario": str(custo_dec),
                        }
                    )
                st.session_state[CHAVE_CARRINHO_COMPRA] = carrinho
    else:
        st.caption("Nenhum produto/insumo ativo corresponde ao filtro digitado.")

    # 3. Grade atual de itens no pedido
    carrinho_atual: list[dict[str, Any]] = list(
        st.session_state.get(CHAVE_CARRINHO_COMPRA, [])
    )
    valor_total_carrinho = Decimal("0.00")

    rotulo_secao("Itens do Pedido", icone="inventory_2")
    if not carrinho_atual:
        st.caption("Nenhum item incluído ainda. Adicione ao menos 1 produto ou insumo acima.")
    else:
        linhas_car = []
        for idx, it in enumerate(carrinho_atual, start=1):
            custo_d = Decimal(it["custo_unitario"])
            sub_d = (Decimal(int(it["quantidade"])) * custo_d).quantize(Decimal("0.01"))
            valor_total_carrinho += sub_d
            linhas_car.append(
                {
                    "#": idx,
                    "SKU": it["sku"],
                    "Item": it["nome"],
                    "Qtd.": f"{it['quantidade']} {it['unidade']}",
                    "Custo Unit.": formatar_moeda_brl(custo_d),
                    "Subtotal": formatar_moeda_brl(sub_d),
                }
            )
        st.dataframe(pd.DataFrame(linhas_car), width="stretch", hide_index=True)

        rc1, rc2, rc3 = st.columns([2.3, 1.5, 2.2], vertical_alignment="center")
        with rc1:
            opcoes_rem = {
                f"Remover #{i + 1}: {it['sku']}": i
                for i, it in enumerate(carrinho_atual)
            }
            rot_rem = st.selectbox(
                "Selecionar linha para remover",
                options=list(opcoes_rem.keys()),
                label_visibility="collapsed",
                key="cmp_sel_rem_item",
            )
        with rc2:
            if st.button(
                "Remover item",
                type="secondary",
                icon=":material/delete:",
                use_container_width=True,
                key="cmp_btn_rem_item",
            ):
                indice_remover = opcoes_rem[rot_rem]
                carrinho_atual.pop(indice_remover)
                st.session_state[CHAVE_CARRINHO_COMPRA] = carrinho_atual
                st.rerun()
        with rc3:
            st.markdown(
                f'<div class="hb-context-bar" style="margin:0;">'
                f'Total do pedido: <span class="hb-mono"><b>{formatar_moeda_brl(valor_total_carrinho)}</b></span>'
                f"</div>",
                unsafe_allow_html=True,
            )

    # 4. Atalho opcional "Salvar e já confirmar recebimento" (apenas na criação)
    ja_receber = False
    condicao_pagto: Optional[CondicaoPagamentoDTO] = None
    obs_financeiras: Optional[str] = None

    if not edicao:
        ja_receber = st.checkbox(
            "Salvar e já confirmar recebimento agora (dar entrada no estoque e gerar Contas a Pagar)",
            value=False,
            key="cmp_chk_ja_receber",
        )
        if ja_receber:
            condicao_pagto, obs_financeiras = _render_bloco_condicao_pagamento(
                valor_total=valor_total_carrinho,
                prefixo_key="cmp_novo_rec",
            )

    rotulo_botao_salvar = (
        "Salvar alterações do pedido"
        if edicao
        else (
            "Salvar e confirmar recebimento"
            if ja_receber
            else "Registrar pedido em aberto"
        )
    )
    icone_botao_salvar = (
        ":material/save:"
        if edicao
        else (":material/task_alt:" if ja_receber else ":material/check_circle:")
    )

    if st.button(
        rotulo_botao_salvar,
        type="primary",
        icon=icone_botao_salvar,
        use_container_width=True,
    ):
        try:
            itens_dto = [
                ItemCompraWriteDTO(
                    produto_id=uuid.UUID(it["produto_id"]),
                    quantidade=int(it["quantidade"]),
                    custo_unitario=Decimal(it["custo_unitario"]),
                )
                for it in carrinho_atual
            ]
            dto_compra = CompraWriteDTO(
                fornecedor_id=fornecedor_escolhido.id,
                numero_nota=numero_nota,
                data_emissao=data_emissao,
                observacoes=observacoes,
                itens=itens_dto,
            )
            with SessionLocal() as session:
                if edicao and detalhe_edicao is not None:
                    cmp_svc.atualizar_pedido_aberto(
                        session, ator, detalhe_edicao.id, dto_compra
                    )
                elif ja_receber and condicao_pagto is not None:
                    dto_rec = RecebimentoCompraDTO(
                        numero_nota=numero_nota,
                        condicao_pagamento=condicao_pagto,
                        observacoes_financeiras=obs_financeiras,
                    )
                    cmp_svc.criar_e_receber_compra(
                        session, ator, dto_compra, dto_rec
                    )
                else:
                    cmp_svc.criar_pedido_compra(session, ator, dto_compra)
            _limpar_carrinho_modal()
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


@st.dialog("Confirmar Recebimento de Mercadorias", width="large")
def modal_receber_compra(ator: Usuario, compra_id: uuid.UUID) -> None:
    SessionLocal = get_session_factory()
    cmp_svc = CompraService()

    with SessionLocal() as session:
        detalhe = cmp_svc.detalhar_compra(session, ator, compra_id)

    st.markdown(
        f'<div class="hb-context-bar">'
        f'Pedido <span class="hb-mono"><b>{detalhe.codigo}</b></span> · '
        f"<b>{detalhe.fornecedor_nome}</b> · Total: "
        f'<span class="hb-mono"><b>{formatar_moeda_brl(detalhe.valor_total)}</b></span>'
        f"</div>",
        unsafe_allow_html=True,
    )

    numero_nota = st.text_input(
        "Número da Nota Fiscal conferida na chegada",
        value=detalhe.numero_nota or "",
        placeholder="Ex.: NF-e 000.458.120",
        key=f"rec_nf_{detalhe.id}",
    )

    rotulo_secao("Impacto no Estoque e Custo Médio Ponderado", icone="warehouse")
    linhas_impacto = []
    for it in detalhe.itens:
        custo_ant = it.custo_medio_atual_produto
        novo_custo = calcular_novo_custo_medio(
            saldo_anterior=it.estoque_atual_produto,
            custo_medio_anterior=custo_ant,
            quantidade_entrada=it.quantidade,
            custo_unitario_entrada=it.custo_unitario,
        )
        linhas_impacto.append(
            {
                "SKU": it.produto_sku,
                "Item": it.produto_nome,
                "Entrada": f"+{it.quantidade} {it.produto_unidade}",
                "Saldo Projetado": f"{it.estoque_atual_produto} -> {it.estoque_atual_produto + it.quantidade}",
                "Custo Compra": formatar_moeda_brl(it.custo_unitario),
                "Custo Médio Projetado": f"{formatar_moeda_brl(custo_ant)} -> {formatar_moeda_brl(novo_custo)}",
            }
        )
    st.dataframe(pd.DataFrame(linhas_impacto), width="stretch", hide_index=True)

    condicao_pagto, obs_fin = _render_bloco_condicao_pagamento(
        valor_total=detalhe.valor_total,
        prefixo_key=f"rec_fin_{detalhe.id}",
    )

    if st.button(
        "Confirmar entrada física e gerar Contas a Pagar",
        type="primary",
        icon=":material/task_alt:",
        use_container_width=True,
    ):
        try:
            dto = RecebimentoCompraDTO(
                numero_nota=numero_nota,
                condicao_pagamento=condicao_pagto,
                observacoes_financeiras=obs_fin,
            )
            with SessionLocal() as session:
                cmp_svc.receber_compra(session, ator, detalhe.id, dto)
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


@st.dialog("Detalhamento da Compra", width="large")
def modal_detalhe_compra(ator: Usuario, compra_id: uuid.UUID) -> None:
    SessionLocal = get_session_factory()
    cmp_svc = CompraService()
    with SessionLocal() as session:
        d = cmp_svc.detalhar_compra(session, ator, compra_id)

    st.markdown(
        f'<div class="hb-context-bar">'
        f'<span class="hb-mono"><b>{d.codigo}</b></span> · '
        f"Status: <b>{ROTULOS_STATUS_COMPRA.get(d.status, d.status)}</b> · "
        f'Total: <span class="hb-mono"><b>{formatar_moeda_brl(d.valor_total)}</b></span><br/>'
        f'Fornecedor: <b>{d.fornecedor_nome}</b> (<span class="hb-mono">{d.fornecedor_documento}</span>) · '
        f'Emissão: <span class="hb-mono">{_formatar_data_br(d.data_emissao)}</span> · '
        f'NF: <span class="hb-mono">{d.numero_nota or "Não informada"}</span>'
        f"</div>",
        unsafe_allow_html=True,
    )
    if d.recebida_em:
        st.caption(
            f"Recebida em {_formatar_data_hora_br(d.recebida_em)} por {d.recebido_por_nome or d.usuario_nome}."
        )
    if d.cancelada_em:
        st.caption(
            f"Cancelada/Estornada em {_formatar_data_hora_br(d.cancelada_em)} · Motivo: {d.motivo_cancelamento or '—'}"
        )
    if d.observacoes:
        st.caption(f"Observações: {d.observacoes}")

    rotulo_secao("Itens da Compra", icone="inventory_2")
    df_itens = pd.DataFrame(
        [
            {
                "SKU": it.produto_sku,
                "Item": it.produto_nome,
                "Natureza": (
                    "Revenda" if it.produto_tipo == "REVENDA" else "Insumo Oficina"
                ),
                "Qtd.": f"{it.quantidade} {it.produto_unidade}",
                "Custo Unit.": formatar_moeda_brl(it.custo_unitario),
                "Subtotal": formatar_moeda_brl(it.subtotal),
            }
            for it in d.itens
        ]
    )
    st.dataframe(df_itens, width="stretch", hide_index=True)

    rotulo_secao("Títulos Vinculados no Financeiro", icone="account_balance_wallet")
    if not d.parcelas:
        st.caption(
            "Nenhum título financeiro gerado (a compra ainda não foi recebida ou foi cancelada antes da entrada)."
        )
    else:
        df_parc = pd.DataFrame(
            [
                {
                    "Parcela": f"{p.numero_parcela}/{p.total_parcelas}",
                    "Tipo": p.tipo,
                    "Descrição": p.descricao,
                    "Vencimento": _formatar_data_br(p.data_vencimento),
                    "Valor": formatar_moeda_brl(p.valor_original),
                    "Status": (
                        "VENCIDO"
                        if p.esta_atrasado
                        else p.status
                    ),
                }
                for p in d.parcelas
            ]
        )
        st.dataframe(df_parc, width="stretch", hide_index=True)


@st.dialog("Cancelar / Estornar Compra", width="large")
def modal_cancelar_estornar_compra(ator: Usuario, compra: CompraVisaoDTO) -> None:
    eh_estorno = compra.status == StatusCompra.RECEBIDA.value
    st.markdown(
        f'<div class="hb-context-bar">'
        f'Operação sobre <span class="hb-mono"><b>{compra.codigo}</b></span> · '
        f'<b>{compra.fornecedor_nome}</b> (<span class="hb-mono">{formatar_moeda_brl(compra.valor_total)}</span>)'
        f"</div>",
        unsafe_allow_html=True,
    )
    if eh_estorno:
        st.caption(
            "Esta compra já foi recebida. O estorno reverterá o saldo dos itens no estoque "
            "(exigindo saldo disponível), cancelará as parcelas pendentes e recomporá "
            "automaticamente eventuais parcelas já liquidadas."
        )
    else:
        st.caption(
            "Este pedido ainda está em aberto. O cancelamento encerrará o pedido sem impacto no estoque ou financeiro."
        )

    motivo = st.text_area(
        "Motivo do cancelamento / estorno *",
        placeholder="Ex.: Divergência na conferência física da NF / Devolução integral ao fornecedor",
        height=80,
        key=f"motivo_canc_{compra.id}",
    )

    rotulo_acao = (
        "Confirmar estorno integrado"
        if eh_estorno
        else "Confirmar cancelamento do pedido"
    )
    if st.button(
        rotulo_acao,
        type="primary",
        icon=":material/undo:",
        use_container_width=True,
    ):
        try:
            dto = CancelamentoCompraDTO(motivo=motivo)
            SessionLocal = get_session_factory()
            with SessionLocal() as session:
                CompraService().cancelar_ou_estornar_compra(
                    session, ator, compra.id, dto
                )
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


# =============================================================================
# TELA PRINCIPAL DE COMPRAS
# =============================================================================


def render() -> None:
    _usuario_real, usuario_efetivo = obter_contexto_sessao()
    if not pode_acessar_modulo(usuario_efetivo, ModuloSistema.COMPRAS):
        st.error("Acesso não autorizado a este módulo.")
        return

    SessionLocal = get_session_factory()
    cmp_svc = CompraService()
    pode_operar = tem_permissao(usuario_efetivo, AcaoPermissao.OPERAR_COMPRAS)
    pode_estornar = tem_permissao(usuario_efetivo, AcaoPermissao.ESTORNAR_OPERACAO)

    if pode_operar:
        col_hdr, col_novo = st.columns([7.3, 2.7], vertical_alignment="center")
        with col_hdr:
            cabecalho_pagina(
                "Compras e Recebimento",
                "Pedidos de reposição a fornecedores, entrada física com custo médio ponderado e Contas a Pagar.",
                icone="local_shipping",
            )
        with col_novo:
            if st.button(
                "Novo pedido de compra",
                type="primary",
                icon=":material/add_shopping_cart:",
                use_container_width=True,
            ):
                _limpar_carrinho_modal()
                modal_pedido_compra(usuario_efetivo)
    else:
        cabecalho_pagina(
            "Compras e Recebimento",
            "Pedidos de reposição a fornecedores, entrada física com custo médio ponderado e Contas a Pagar.",
            icone="local_shipping",
        )

    with SessionLocal() as session:
        resumo = cmp_svc.obter_resumo(session, usuario_efetivo)

    faixa_indicadores(
        [
            (
                "Pedidos em Aberto",
                str(resumo.pedidos_abertos),
                "Aguardando chegada",
                "pending_actions",
            ),
            (
                "Recebidas no Mês",
                str(resumo.recebidas_mes_atual),
                "Entradas confirmadas",
                "inventory",
            ),
            (
                "Volume Recebido (Mês)",
                formatar_moeda_brl(resumo.valor_recebido_mes_atual),
                "Integrado ao estoque",
                "payments",
            ),
            (
                "Estoque Crítico",
                str(resumo.itens_estoque_critico),
                "Menos itens que o estoque mínimo",
                "warning",
            ),
        ]
    )

    dt_ini: Optional[date] = None
    dt_fim: Optional[date] = None

    with st.container(border=True):
        f1, f2, f3 = st.columns([3.2, 2.0, 1.8], vertical_alignment="bottom")
        with f1:
            busca = st.text_input(
                "Buscar compra",
                placeholder="Código CP-..., Nº da NF, fornecedor ou CNPJ...",
                key="cmp_filtro_busca",
            )
        with f2:
            mapa_status: dict[str, Optional[str]] = {
                "Todos os status": None,
                "Abertas (Aguardando)": StatusCompra.ABERTA.value,
                "Recebidas": StatusCompra.RECEBIDA.value,
                "Canceladas / Estornadas": StatusCompra.CANCELADA.value,
            }
            rot_status = st.selectbox(
                "Status",
                options=list(mapa_status.keys()),
                key="cmp_filtro_status",
            )
            status_escolhido = mapa_status[rot_status]
        with f3:
            filtrar_periodo = st.checkbox(
                "Filtrar por emissão",
                value=False,
                key="cmp_chk_periodo",
            )

        if filtrar_periodo:
            d1, d2, _ = st.columns([1.8, 1.8, 4.4], vertical_alignment="bottom")
            with d1:
                dt_ini = st.date_input(
                    "Emissão inicial",
                    value=date.today() - timedelta(days=30),
                    format="DD/MM/YYYY",
                    key="cmp_dt_ini",
                )
            with d2:
                dt_fim = st.date_input(
                    "Emissão final",
                    value=date.today(),
                    format="DD/MM/YYYY",
                    key="cmp_dt_fim",
                )

    assinatura = f"{busca}|{status_escolhido}|{filtrar_periodo}|{dt_ini}|{dt_fim}"
    pagina_atual = obter_pagina_atual("cmp_pag_lista", assinatura)

    try:
        with SessionLocal() as session:
            pag = cmp_svc.listar_compras_paginado(
                session,
                usuario_efetivo,
                busca=busca,
                status=status_escolhido,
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
            "Nenhuma compra registrada para este filtro",
            "Clique em 'Novo pedido de compra' para registrar uma reposição junto a um fornecedor ativo.",
            icone="local_shipping",
        )
        return

    df_compras = pd.DataFrame(
        [
            {
                "Código": c.codigo,
                "Emissão": _formatar_data_br(c.data_emissao),
                "Fornecedor": c.fornecedor_nome,
                "Nº Nota": c.numero_nota or "—",
                "Itens": f"{c.qtd_itens_distintos} ({c.qtd_unidades_total} un.)",
                "Valor Total": formatar_moeda_brl(c.valor_total),
                "Status": ROTULOS_STATUS_COMPRA.get(c.status, c.status),
                "Responsável": c.usuario_nome,
            }
            for c in pag.itens
        ]
    )

    idx_sel = render_tabela_selecionavel(
        df_compras,
        key=f"tbl_compras_{pag.pagina}",
        instrucao="Clique em uma compra da tabela para detalhar itens, confirmar recebimento ou estornar.",
    )

    if idx_sel is not None:
        c_sel = pag.itens[idx_sel]
        st.markdown(
            f'<div class="hb-context-bar">'
            f'Selecionada: <span class="hb-mono"><b>{c_sel.codigo}</b></span> · '
            f"<b>{c_sel.fornecedor_nome}</b> · "
            f'<span class="hb-mono">{formatar_moeda_brl(c_sel.valor_total)}</span> · '
            f"{ROTULOS_STATUS_COMPRA.get(c_sel.status, c_sel.status)}"
            f"</div>",
            unsafe_allow_html=True,
        )

        if c_sel.status == StatusCompra.ABERTA.value and pode_operar:
            b1, b2, b3, b4, _esp = st.columns([2.4, 1.8, 1.6, 2.0, 2.2])
            with b1:
                if st.button(
                    "Confirmar recebimento",
                    type="primary",
                    icon=":material/task_alt:",
                    use_container_width=True,
                    key="ctx_cmp_receber",
                ):
                    modal_receber_compra(usuario_efetivo, c_sel.id)
            with b2:
                if st.button(
                    "Editar pedido",
                    type="secondary",
                    icon=":material/edit:",
                    use_container_width=True,
                    key="ctx_cmp_editar",
                ):
                    with SessionLocal() as session:
                        det_ed = cmp_svc.detalhar_compra(
                            session, usuario_efetivo, c_sel.id
                        )
                    _limpar_carrinho_modal()
                    modal_pedido_compra(usuario_efetivo, detalhe_edicao=det_ed)
            with b3:
                if st.button(
                    "Detalhar",
                    type="secondary",
                    icon=":material/visibility:",
                    use_container_width=True,
                    key="ctx_cmp_det_aberta",
                ):
                    modal_detalhe_compra(usuario_efetivo, c_sel.id)
            with b4:
                if st.button(
                    "Cancelar pedido",
                    type="secondary",
                    icon=":material/undo:",
                    use_container_width=True,
                    key="ctx_cmp_cancelar",
                ):
                    modal_cancelar_estornar_compra(usuario_efetivo, c_sel)
        elif c_sel.status == StatusCompra.RECEBIDA.value:
            b1, b2, _esp = st.columns([2.6, 2.2, 5.2])
            with b1:
                if st.button(
                    "Detalhar compra e parcelas",
                    type="secondary",
                    icon=":material/visibility:",
                    use_container_width=True,
                    key="ctx_cmp_det_rec",
                ):
                    modal_detalhe_compra(usuario_efetivo, c_sel.id)
            with b2:
                if pode_estornar:
                    if st.button(
                        "Estornar compra",
                        type="secondary",
                        icon=":material/undo:",
                        use_container_width=True,
                        key="ctx_cmp_estornar",
                    ):
                        modal_cancelar_estornar_compra(usuario_efetivo, c_sel)
        else:
            b1, _esp = st.columns([2.5, 7.5])
            with b1:
                if st.button(
                    "Detalhar histórico",
                    type="secondary",
                    icon=":material/visibility:",
                    use_container_width=True,
                    key="ctx_cmp_det_canc",
                ):
                    modal_detalhe_compra(usuario_efetivo, c_sel.id)

    render_controles_paginacao(
        chave_estado="cmp_pag_lista",
        pagina_atual=pag.pagina,
        total_registros=pag.total,
        tamanho_pagina=pag.tamanho_pagina,
        inicio=pag.inicio_intervalo,
        fim=pag.fim_intervalo,
    )


if "_hb_usuario_real_atual" in st.session_state:
    render()
