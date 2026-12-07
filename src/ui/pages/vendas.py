from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from src.config.database import get_session_factory
from src.models.base import (
    FormaPagamento,
    PerfilUsuario,
    StatusVenda,
    TipoItem,
)
from src.models.cadastros import Cliente, Usuario
from src.schemas.financeiro import CondicaoPagamentoDTO
from src.schemas.vendas import (
    CancelamentoVendaDTO,
    ConclusaoVendaDTO,
    ItemVendaWriteDTO,
    VendaDetalheDTO,
    VendaOrcamentoWriteDTO,
    VendaVisaoDTO,
    eh_pagamento_a_vista,
)
from src.services.catalogo_service import CatalogoService
from src.services.cliente_service import ClienteService
from src.services.exceptions import ErroDominio
from src.services.financeiro_service import FinanceiroService
from src.services.rbac import (
    AcaoPermissao,
    ModuloSistema,
    pode_acessar_modulo,
    tem_permissao,
)
from src.services.venda_service import VendaService
from src.ui.components.tabelas import (
    obter_pagina_atual,
    render_controles_paginacao,
    render_tabela_selecionavel,
)
from src.ui.session import obter_contexto_sessao
from src.ui.theme import cabecalho_pagina, estado_vazio, faixa_indicadores, rotulo_secao
from src.utils.formatadores import formatar_moeda_brl
from src.utils.pdf_comprovantes import (
    ROTULOS_FORMA_PAGAMENTO_PT,
    gerar_pdf_comprovante_venda,
)

TAMANHO_PAGINA = 20
CHAVE_CARRINHO_VENDA = "_hb_carrinho_venda"
CHAVE_ORIGEM_CARRINHO_VENDA = "_hb_carrinho_venda_origem"
CHAVE_ULTIMA_VENDA_CONCLUIDA = "_hb_venda_recem_concluida_id"

ROTULOS_STATUS_VENDA: dict[str, str] = {
    StatusVenda.ORCAMENTO.value: "Orçamento",
    StatusVenda.CONCLUIDA.value: "Concluída",
    StatusVenda.CANCELADA.value: "Cancelada / Estornada",
}

OPCOES_PAGAMENTO_VENDA: dict[str, FormaPagamento] = {
    "PIX (À vista)": FormaPagamento.PIX,
    "Dinheiro (À vista)": FormaPagamento.DINHEIRO,
    "Cartão de Débito (À vista)": FormaPagamento.CARTAO_DEBITO,
    "Cartão de Crédito (A prazo / Parcelado)": FormaPagamento.CARTAO_CREDITO,
    "Crediário Próprio (A prazo)": FormaPagamento.CREDIARIO,
    "Boleto Bancário (A prazo)": FormaPagamento.BOLETO,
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


def _preparar_carrinho_modal(detalhe_edicao: Optional[VendaDetalheDTO]) -> None:
    identificador = str(detalhe_edicao.id) if detalhe_edicao is not None else "NOVO"
    if st.session_state.get(CHAVE_ORIGEM_CARRINHO_VENDA) == identificador:
        return

    st.session_state[CHAVE_ORIGEM_CARRINHO_VENDA] = identificador
    if detalhe_edicao is None:
        st.session_state[CHAVE_CARRINHO_VENDA] = []
    else:
        st.session_state[CHAVE_CARRINHO_VENDA] = [
            {
                "produto_id": str(it.produto_id),
                "sku": it.produto_sku,
                "nome": it.produto_nome,
                "unidade": it.produto_unidade,
                "estoque_atual": int(it.estoque_atual_produto),
                "quantidade": int(it.quantidade),
                "preco_unitario": str(it.preco_unitario),
            }
            for it in detalhe_edicao.itens
        ]


def _limpar_carrinho_modal() -> None:
    st.session_state.pop(CHAVE_CARRINHO_VENDA, None)
    st.session_state.pop(CHAVE_ORIGEM_CARRINHO_VENDA, None)


def _carregar_opcoes_clientes(
    session,
    cli_svc: ClienteService,
    ator: Usuario,
    *,
    busca: str,
    cliente_pre_id: Optional[uuid.UUID] = None,
) -> list[Cliente]:
    encontrados = cli_svc.buscar_clientes_rapido(
        session, ator, busca=busca, limite=20
    )
    if cliente_pre_id is not None and not any(c.id == cliente_pre_id for c in encontrados):
        try:
            cli_fixo = cli_svc.obter_cliente_por_id(session, ator, cliente_pre_id)
            if cli_fixo.ativo:
                encontrados = [cli_fixo] + encontrados
        except ErroDominio:
            pass
    return encontrados


def _render_bloco_pagamento_venda(
    *,
    valor_total: Decimal,
    cliente_selecionado_id: Optional[uuid.UUID],
    prefixo_key: str,
) -> tuple[CondicaoPagamentoDTO, Optional[str]]:
    rotulo_secao("Condição de Pagamento (Contas a Receber)", icone="payments")

    rot_forma = st.selectbox(
        "Forma de pagamento *",
        options=list(OPCOES_PAGAMENTO_VENDA.keys()),
        key=f"{prefixo_key}_forma",
    )
    forma = OPCOES_PAGAMENTO_VENDA[rot_forma]
    a_vista = eh_pagamento_a_vista(forma)

    if a_vista:
        total_parcelas = 1
        primeiro_vencimento = date.today()
        intervalo_dias = 0
        st.caption(
            ":material/bolt: Liquidação imediata à vista: o lançamento de Contas a Receber nascerá quitado na data de hoje."
        )
    else:
        if cliente_selecionado_id is None:
            st.warning(
                "Modalidades a prazo ou parceladas exigem a seleção de um cliente cadastrado (RN-VEN-02)."
            )
        p1, p2, p3 = st.columns([1.2, 1.5, 1.3], vertical_alignment="bottom")
        with p1:
            total_parcelas = int(
                st.number_input(
                    "Parcelas",
                    min_value=1,
                    max_value=24,
                    step=1,
                    value=1,
                    key=f"{prefixo_key}_parcelas",
                )
            )
        with p2:
            primeiro_vencimento = st.date_input(
                "1º vencimento",
                value=date.today() + timedelta(days=30),
                format="DD/MM/YYYY",
                key=f"{prefixo_key}_venc1",
            )
        with p3:
            intervalo_dias = int(
                st.number_input(
                    "Intervalo (dias)",
                    min_value=1 if total_parcelas > 1 else 0,
                    max_value=365,
                    step=5,
                    value=30,
                    disabled=(total_parcelas == 1),
                    key=f"{prefixo_key}_interv",
                )
            )

    obs_fin = st.text_input(
        "Observação financeira (opcional)",
        placeholder="Ex.: NSU da maquininha, chave PIX ou acordo comercial...",
        key=f"{prefixo_key}_obs_fin",
    )

    condicao = CondicaoPagamentoDTO(
        total_parcelas=total_parcelas,
        primeiro_vencimento=primeiro_vencimento,
        intervalo_dias=intervalo_dias if total_parcelas > 1 else 30,
        forma_pagamento=forma,
    )

    if valor_total > Decimal("0.00"):
        try:
            previa = FinanceiroService().prever_parcelas(valor_total, condicao)
            df_previa = pd.DataFrame(
                [
                    {
                        "Parcela": f"{p.numero_parcela}/{p.total_parcelas}",
                        "Vencimento": _formatar_data_br(p.data_vencimento),
                        "Valor": formatar_moeda_brl(p.valor_original),
                        "Situação inicial": "PAGO (Imediato)" if a_vista else "PENDENTE",
                    }
                    for p in previa
                ]
            )
            st.caption("Prévia exata dos títulos em Contas a Receber:")
            st.dataframe(df_previa, width="stretch", hide_index=True)
        except ErroDominio as exc:
            st.warning(str(exc))

    return condicao, obs_fin


# =============================================================================
# MODAIS OPERACIONAIS (@st.dialog)
# =============================================================================


@st.dialog("Venda de Balcão / Orçamento", width="large")
def modal_venda_orcamento(
    ator: Usuario,
    detalhe_edicao: Optional[VendaDetalheDTO] = None,
) -> None:
    edicao = detalhe_edicao is not None
    _preparar_carrinho_modal(detalhe_edicao)

    SessionLocal = get_session_factory()
    cli_svc = ClienteService()
    cat_svc = CatalogoService()
    ven_svc = VendaService()

    pode_desconto_especial = tem_permissao(ator, AcaoPermissao.DESCONTO_ESPECIAL)
    teto_perc = Decimal("30.00") if pode_desconto_especial else Decimal("10.00")
    pode_escolher_vendedor = ator.perfil in (
        PerfilUsuario.ADMIN.value,
        PerfilUsuario.GERENTE.value,
    )

    with SessionLocal() as session:
        vendedores = ven_svc.listar_vendedores_elegiveis(session, ator)

    # 1. Cliente e Vendedor Responsável
    c_cli, c_vend = st.columns([2.1, 1.4], vertical_alignment="bottom")
    with c_cli:
        termo_cli = st.text_input(
            "Pesquisar cliente ativo (nome, CPF/CNPJ ou telefone)",
            placeholder="Deixe sem cliente para Consumidor Final (vendas à vista)...",
            key="ven_modal_busca_cli",
        )
        with SessionLocal() as session:
            clientes = _carregar_opcoes_clientes(
                session,
                cli_svc,
                ator,
                busca=termo_cli,
                cliente_pre_id=detalhe_edicao.cliente_id if edicao and detalhe_edicao else None,
            )

        rotulo_sem_cli = "Consumidor Final (Sem vínculo cadastral)"
        mapa_cli: dict[str, Optional[Cliente]] = {rotulo_sem_cli: None}
        for c in clientes:
            doc_str = c.cpf_cnpj or "Sem doc."
            mapa_cli[f"{c.nome} · {doc_str}"] = c

        chaves_cli = list(mapa_cli.keys())
        idx_cli_padrao = 0
        if edicao and detalhe_edicao and detalhe_edicao.cliente_id is not None:
            for idx, ch in enumerate(chaves_cli):
                cli_obj = mapa_cli[ch]
                if cli_obj is not None and cli_obj.id == detalhe_edicao.cliente_id:
                    idx_cli_padrao = idx
                    break

        rot_cli = st.selectbox(
            "Cliente",
            options=chaves_cli,
            index=idx_cli_padrao,
            key="ven_modal_sel_cli",
        )
        cliente_escolhido = mapa_cli[rot_cli]

    with c_vend:
        mapa_vend = {f"{u.nome} ({u.perfil})": u for u in vendedores}
        chaves_vend = list(mapa_vend.keys())
        alvo_vend_id = (
            detalhe_edicao.vendedor_id if edicao and detalhe_edicao else ator.id
        )
        idx_vend = 0
        for idx, ch in enumerate(chaves_vend):
            if mapa_vend[ch].id == alvo_vend_id:
                idx_vend = idx
                break

        rot_vend = st.selectbox(
            "Vendedor(a) responsável *",
            options=chaves_vend,
            index=idx_vend,
            disabled=not pode_escolher_vendedor,
            key="ven_modal_sel_vend",
        )
        vendedor_escolhido = mapa_vend[rot_vend]

    observacoes = st.text_input(
        "Observações comerciais",
        value=(detalhe_edicao.observacoes or "") if edicao and detalhe_edicao else "",
        placeholder="Validade da cotação, condições combinadas ou observações de entrega...",
        key="ven_modal_obs",
    )

    # 2. Busca Rápida de Produtos de Revenda (LIMIT 20 — bloqueia INSUMO_OFICINA na origem)
    rotulo_secao("Adicionar Produtos de Revenda", icone="add_shopping_cart")
    termo_prod = st.text_input(
        "Buscar produto de revenda ativo (SKU, nome ou localização)",
        placeholder="Digite o SKU ou nome da bicicleta/peça/acessório...",
        key="ven_modal_busca_prod",
    )
    with SessionLocal() as session:
        opcoes_prod = cat_svc.buscar_produtos_rapido(
            session,
            ator,
            busca=termo_prod,
            tipo_item=TipoItem.REVENDA.value,
            limite=20,
        )

    if opcoes_prod:
        mapa_prod = {
            f"{p.sku} — {p.nome} [{p.unidade}] · Saldo: {p.estoque_atual} · Preço: {formatar_moeda_brl(p.preco_venda)}": p
            for p in opcoes_prod
        }
        rot_prod = st.selectbox(
            "Produto do catálogo",
            options=list(mapa_prod.keys()),
            key="ven_modal_sel_prod",
        )
        prod_sel = mapa_prod[rot_prod]

        ic1, ic2, ic3 = st.columns([1.1, 1.3, 1.6], vertical_alignment="bottom")
        with ic1:
            qtd_add = int(
                st.number_input(
                    f"Qtd. ({prod_sel.unidade})",
                    min_value=1,
                    step=1,
                    value=1,
                    key="ven_modal_qtd_add",
                )
            )
        with ic2:
            st.text_input(
                "Preço de tabela",
                value=formatar_moeda_brl(prod_sel.preco_venda),
                disabled=True,
                key=f"ven_modal_preco_fixo_{prod_sel.sku}",
            )
        with ic3:
            if st.button(
                "Adicionar ao carrinho",
                type="secondary",
                icon=":material/add_shopping_cart:",
                use_container_width=True,
                key="ven_btn_add_item",
            ):
                carrinho: list[dict[str, Any]] = list(
                    st.session_state.get(CHAVE_CARRINHO_VENDA, [])
                )
                preco_dec = (prod_sel.preco_venda or Decimal("0.00")).quantize(
                    Decimal("0.01")
                )
                atualizado = False
                for existente in carrinho:
                    if existente["produto_id"] == str(prod_sel.id):
                        existente["quantidade"] = int(existente["quantidade"]) + qtd_add
                        existente["preco_unitario"] = str(preco_dec)
                        existente["estoque_atual"] = int(prod_sel.estoque_atual)
                        atualizado = True
                        break
                if not atualizado:
                    carrinho.append(
                        {
                            "produto_id": str(prod_sel.id),
                            "sku": prod_sel.sku,
                            "nome": prod_sel.nome,
                            "unidade": prod_sel.unidade,
                            "estoque_atual": int(prod_sel.estoque_atual),
                            "quantidade": qtd_add,
                            "preco_unitario": str(preco_dec),
                        }
                    )
                st.session_state[CHAVE_CARRINHO_VENDA] = carrinho
    else:
        st.caption("Nenhum produto de revenda ativo encontrado para o termo informado.")

    # 3. Grade do Carrinho e Cálculo de Desconto
    carrinho_atual: list[dict[str, Any]] = list(
        st.session_state.get(CHAVE_CARRINHO_VENDA, [])
    )
    subtotal_carrinho = Decimal("0.00")
    itens_sem_saldo: list[str] = []

    rotulo_secao("Itens Selecionados", icone="shopping_bag")
    if not carrinho_atual:
        st.caption("Carrinho vazio. Adicione ao menos 1 produto acima.")
    else:
        linhas_car = []
        for idx, it in enumerate(carrinho_atual, start=1):
            preco_d = Decimal(it["preco_unitario"])
            qtd_i = int(it["quantidade"])
            est_i = int(it["estoque_atual"])
            sub_d = (Decimal(qtd_i) * preco_d).quantize(Decimal("0.01"))
            subtotal_carrinho += sub_d
            if qtd_i > est_i:
                itens_sem_saldo.append(
                    f"{it['sku']} (solicitado {qtd_i}, disponível {est_i})"
                )
            linhas_car.append(
                {
                    "#": idx,
                    "SKU": it["sku"],
                    "Produto": it["nome"],
                    "Saldo Atual": f"{est_i} {it['unidade']}",
                    "Qtd.": f"{qtd_i} {it['unidade']}",
                    "Preço Unit.": formatar_moeda_brl(preco_d),
                    "Subtotal": formatar_moeda_brl(sub_d),
                }
            )
        st.dataframe(pd.DataFrame(linhas_car), width="stretch", hide_index=True)

        if itens_sem_saldo:
            st.caption(
                f":material/warning: Atenção de estoque: {', '.join(itens_sem_saldo)}. "
                "É permitido salvar como orçamento, mas o faturamento exigirá saldo disponível."
            )

        rc1, rc2, _esp = st.columns([2.6, 1.5, 1.9], vertical_alignment="center")
        with rc1:
            opcoes_rem = {
                f"Remover #{i + 1}: {it['sku']}": i
                for i, it in enumerate(carrinho_atual)
            }
            rot_rem = st.selectbox(
                "Remover item",
                options=list(opcoes_rem.keys()),
                label_visibility="collapsed",
                key="ven_sel_rem_item",
            )
        with rc2:
            if st.button(
                "Remover item",
                type="secondary",
                icon=":material/delete:",
                use_container_width=True,
                key="ven_btn_rem_item",
            ):
                carrinho_atual.pop(opcoes_rem[rot_rem])
                st.session_state[CHAVE_CARRINHO_VENDA] = carrinho_atual
                st.rerun()

    # Bloco de Desconto e Resumo Comercial
    rotulo_secao("Desconto e Totalização", icone="sell")
    desc_padrao_float = (
        float(detalhe_edicao.desconto) if edicao and detalhe_edicao else 0.0
    )
    max_desc_reais = float(
        (subtotal_carrinho * (teto_perc / Decimal("100"))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    )
    d1, d2 = st.columns([1.8, 2.2], vertical_alignment="center")
    with d1:
        desconto_float = st.number_input(
            f"Desconto em R$ (alçada atual até {int(teto_perc)}%)",
            min_value=0.0,
            step=1.0,
            format="%.2f",
            value=min(desc_padrao_float, max_desc_reais)
            if subtotal_carrinho > Decimal("0.00") and not edicao
            else desc_padrao_float,
            key="ven_modal_desconto_reais",
        )
    desconto_dec = Decimal(f"{desconto_float:.2f}")
    total_liquido = max(Decimal("0.00"), subtotal_carrinho - desconto_dec)
    perc_aplicado = (
        ((desconto_dec / subtotal_carrinho) * Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if subtotal_carrinho > Decimal("0.00")
        else Decimal("0.00")
    )

    with d2:
        st.markdown(
            f'<div class="hb-context-bar" style="margin:0;">'
            f'Subtotal: <span class="hb-mono">{formatar_moeda_brl(subtotal_carrinho)}</span> · '
            f'Desconto: <span class="hb-mono">{formatar_moeda_brl(desconto_dec)} ({perc_aplicado:.2f}%)</span><br/>'
            f'Total final: <span class="hb-mono"><b>{formatar_moeda_brl(total_liquido)}</b></span>'
            f"</div>",
            unsafe_allow_html=True,
        )

    # 4. Modo de Fechamento: Orçamento vs. Conclusão Imediata no Balcão
    ja_faturar = False
    condicao_pagto: Optional[CondicaoPagamentoDTO] = None
    obs_fin: Optional[str] = None

    if not edicao:
        ja_faturar = st.checkbox(
            "Concluir e faturar venda agora (baixar estoque, gerar Contas a Receber e liberar PDF)",
            value=True,
            key="ven_chk_ja_faturar",
        )
        if ja_faturar:
            condicao_pagto, obs_fin = _render_bloco_pagamento_venda(
                valor_total=total_liquido,
                cliente_selecionado_id=(
                    cliente_escolhido.id if cliente_escolhido is not None else None
                ),
                prefixo_key="ven_novo_fat",
            )

    rotulo_acao = (
        "Salvar alterações do orçamento"
        if edicao
        else (
            "Concluir venda e emitir comprovante"
            if ja_faturar
            else "Salvar apenas como orçamento"
        )
    )
    icone_acao = (
        ":material/save:"
        if edicao
        else (":material/check_circle:" if ja_faturar else ":material/request_quote:")
    )

    if st.button(
        rotulo_acao,
        type="primary",
        icon=icone_acao,
        use_container_width=True,
    ):
        try:
            itens_dto = [
                ItemVendaWriteDTO(
                    produto_id=uuid.UUID(it["produto_id"]),
                    quantidade=int(it["quantidade"]),
                )
                for it in carrinho_atual
            ]
            dto_venda = VendaOrcamentoWriteDTO(
                cliente_id=cliente_escolhido.id if cliente_escolhido is not None else None,
                vendedor_id=vendedor_escolhido.id,
                desconto=desconto_dec,
                observacoes=observacoes,
                itens=itens_dto,
            )
            with SessionLocal() as session:
                if edicao and detalhe_edicao is not None:
                    ven_svc.atualizar_orcamento(
                        session, ator, detalhe_edicao.id, dto_venda
                    )
                elif ja_faturar and condicao_pagto is not None:
                    dto_conc = ConclusaoVendaDTO(
                        cliente_id=(
                            cliente_escolhido.id if cliente_escolhido is not None else None
                        ),
                        desconto=desconto_dec,
                        condicao_pagamento=condicao_pagto,
                        observacoes_financeiras=obs_fin,
                    )
                    concluida = ven_svc.criar_e_concluir_venda(
                        session, ator, dto_venda, dto_conc
                    )
                    st.session_state[CHAVE_ULTIMA_VENDA_CONCLUIDA] = str(concluida.id)
                else:
                    ven_svc.criar_orcamento(session, ator, dto_venda)

            _limpar_carrinho_modal()
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


@st.dialog("Concluir e Faturar Orçamento", width="large")
def modal_concluir_orcamento(ator: Usuario, venda_id: uuid.UUID) -> None:
    SessionLocal = get_session_factory()
    ven_svc = VendaService()
    cli_svc = ClienteService()

    with SessionLocal() as session:
        detalhe = ven_svc.detalhar_venda(session, ator, venda_id)

    st.markdown(
        f'<div class="hb-context-bar">'
        f'Orçamento <span class="hb-mono"><b>{detalhe.codigo}</b></span> · '
        f"Vendedor(a): <b>{detalhe.vendedor_nome}</b>"
        f"</div>",
        unsafe_allow_html=True,
    )

    df_itens = pd.DataFrame(
        [
            {
                "SKU": it.produto_sku,
                "Produto": it.produto_nome,
                "Saldo Atual": f"{it.estoque_atual_produto} {it.produto_unidade}",
                "Qtd.": f"{it.quantidade} {it.produto_unidade}",
                "Preço Unit.": formatar_moeda_brl(it.preco_unitario),
                "Subtotal": formatar_moeda_brl(it.subtotal),
            }
            for it in detalhe.itens
        ]
    )
    st.dataframe(df_itens, width="stretch", hide_index=True)

    # Permite vincular cliente caso o orçamento tenha nascido como Consumidor Final e vá fechar a prazo
    termo_cli = st.text_input(
        "Cliente vinculado (obrigatório para pagamento a prazo)",
        placeholder="Pesquisar nome ou CPF/CNPJ...",
        key=f"conc_busca_cli_{detalhe.id}",
    )
    with SessionLocal() as session:
        clientes = _carregar_opcoes_clientes(
            session,
            cli_svc,
            ator,
            busca=termo_cli,
            cliente_pre_id=detalhe.cliente_id,
        )

    rotulo_sem_cli = "Consumidor Final (Sem vínculo cadastral)"
    mapa_cli: dict[str, Optional[Cliente]] = {rotulo_sem_cli: None}
    for c in clientes:
        mapa_cli[f"{c.nome} · {c.cpf_cnpj or 'Sem doc.'}"] = c

    chaves_cli = list(mapa_cli.keys())
    idx_cli = 0
    if detalhe.cliente_id is not None:
        for idx, ch in enumerate(chaves_cli):
            cli_obj = mapa_cli[ch]
            if cli_obj is not None and cli_obj.id == detalhe.cliente_id:
                idx_cli = idx
                break

    rot_cli = st.selectbox(
        "Cliente",
        options=chaves_cli,
        index=idx_cli,
        key=f"conc_sel_cli_{detalhe.id}",
    )
    cli_sel = mapa_cli[rot_cli]

    st.markdown(
        f'<div class="hb-context-bar">'
        f'Subtotal: <span class="hb-mono">{formatar_moeda_brl(detalhe.subtotal)}</span> · '
        f'Desconto: <span class="hb-mono">{formatar_moeda_brl(detalhe.desconto)} ({detalhe.percentual_desconto:.2f}%)</span> · '
        f'Total a faturar: <span class="hb-mono"><b>{formatar_moeda_brl(detalhe.valor_total)}</b></span>'
        f"</div>",
        unsafe_allow_html=True,
    )

    condicao, obs_fin = _render_bloco_pagamento_venda(
        valor_total=detalhe.valor_total,
        cliente_selecionado_id=cli_sel.id if cli_sel is not None else None,
        prefixo_key=f"conc_fin_{detalhe.id}",
    )

    if st.button(
        "Confirmar faturamento e baixar estoque",
        type="primary",
        icon=":material/check_circle:",
        use_container_width=True,
    ):
        try:
            dto = ConclusaoVendaDTO(
                cliente_id=cli_sel.id if cli_sel is not None else None,
                desconto=detalhe.desconto,
                condicao_pagamento=condicao,
                observacoes_financeiras=obs_fin,
            )
            with SessionLocal() as session:
                concluida = ven_svc.concluir_orcamento(
                    session, ator, detalhe.id, dto
                )
            st.session_state[CHAVE_ULTIMA_VENDA_CONCLUIDA] = str(concluida.id)
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


@st.dialog("Detalhes da Venda / Orçamento", width="large")
def modal_detalhe_venda(ator: Usuario, venda_id: uuid.UUID) -> None:
    SessionLocal = get_session_factory()
    with SessionLocal() as session:
        d = VendaService().detalhar_venda(session, ator, venda_id)

    pode_ver_custo = tem_permissao(ator, AcaoPermissao.VER_PRECO_CUSTO)

    doc = f" ({d.cliente_documento})" if d.cliente_documento else ""
    st.markdown(
        f'<div class="hb-context-bar">'
        f'<span class="hb-mono"><b>{d.codigo}</b></span> · '
        f"Status: <b>{ROTULOS_STATUS_VENDA.get(d.status, d.status)}</b> · "
        f'Total líquido: <span class="hb-mono"><b>{formatar_moeda_brl(d.valor_total)}</b></span><br/>'
        f"Cliente: <b>{d.cliente_nome}</b>{doc}"
        f"</div>",
        unsafe_allow_html=True,
    )

    forma_str = (
        ROTULOS_FORMA_PAGAMENTO_PT.get(d.forma_pagamento, d.forma_pagamento)
        if d.forma_pagamento
        else "A definir"
    )
    meta = (
        f"Criado em {_formatar_data_hora_br(d.criado_em)} · "
        f"Vendedor(a): {d.vendedor_nome} · "
        f"Pagamento: {forma_str} ({d.numero_parcelas}x)"
    )
    if d.concluida_em:
        meta += f" · Concluída em {_formatar_data_hora_br(d.concluida_em)}"
    st.caption(meta)

    if pode_ver_custo and d.margem_bruta_valor is not None:
        st.markdown(
            f'<div class="hb-context-bar">'
            f'Visão Gerencial — CMV congelado: <span class="hb-mono">{formatar_moeda_brl(d.custo_total_momento)}</span> · '
            f'Margem bruta apurada: <span class="hb-mono"><b>{formatar_moeda_brl(d.margem_bruta_valor)}</b></span>'
            f"</div>",
            unsafe_allow_html=True,
        )

    if d.status == StatusVenda.CONCLUIDA.value:
        pdf_bytes = gerar_pdf_comprovante_venda(d)
        st.download_button(
            label=f"Baixar comprovante PDF ({d.codigo}.pdf)",
            data=pdf_bytes,
            file_name=f"{d.codigo}.pdf",
            mime="application/pdf",
            type="primary",
            icon=":material/picture_as_pdf:",
            use_container_width=True,
            key=f"dl_pdf_modal_{d.id}",
        )

    if d.observacoes:
        st.markdown(f"**Observações:** {d.observacoes}")
    if d.motivo_cancelamento:
        st.warning(f"Motivo do cancelamento/estorno: {d.motivo_cancelamento}")

    rotulo_secao("Itens da Operação", icone="shopping_bag")
    linhas_itens = []
    for it in d.itens:
        linha: dict[str, Any] = {
            "SKU": it.produto_sku,
            "Produto": it.produto_nome,
            "Qtd.": f"{it.quantidade} {it.produto_unidade}",
            "Preço Unit.": formatar_moeda_brl(it.preco_unitario),
            "Subtotal": formatar_moeda_brl(it.subtotal),
        }
        if pode_ver_custo and it.custo_unitario_momento is not None:
            linha["Custo Congelado"] = formatar_moeda_brl(it.custo_unitario_momento)
            linha["Lucro Item"] = formatar_moeda_brl(it.lucro_bruto_item)
        linhas_itens.append(linha)
    st.dataframe(pd.DataFrame(linhas_itens), width="stretch", hide_index=True)

    if d.parcelas:
        rotulo_secao("Títulos Financeiros Vinculados", icone="account_balance_wallet")
        df_parc = pd.DataFrame(
            [
                {
                    "Parcela": f"{p.numero_parcela}/{p.total_parcelas}",
                    "Natureza": p.tipo,
                    "Descrição": p.descricao,
                    "Vencimento": _formatar_data_br(p.data_vencimento),
                    "Valor": formatar_moeda_brl(p.valor_original),
                    "Status": "VENCIDO" if p.esta_atrasado else p.status,
                }
                for p in d.parcelas
            ]
        )
        st.dataframe(df_parc, width="stretch", hide_index=True)


@st.dialog("Cancelar Orçamento / Estornar Venda", width="large")
def modal_cancelar_estornar_venda(ator: Usuario, venda: VendaVisaoDTO) -> None:
    eh_estorno = venda.status == StatusVenda.CONCLUIDA.value
    st.markdown(
        f'<div class="hb-context-bar">'
        f'Operação sobre <span class="hb-mono"><b>{venda.codigo}</b></span> · '
        f'<b>{venda.cliente_nome}</b> (<span class="hb-mono">{formatar_moeda_brl(venda.valor_total)}</span>)'
        f"</div>",
        unsafe_allow_html=True,
    )
    if eh_estorno:
        st.caption(
            "Esta venda já foi concluída. O estorno devolverá integralmente os produtos ao estoque "
            "(ESTORNO_VENDA), cancelará parcelas pendentes e registrará recomposição automática "
            "para valores já recebidos."
        )
    else:
        st.caption(
            "Este orçamento ainda não foi faturado. O cancelamento encerrará a cotação sem impacto em estoque ou financeiro."
        )

    motivo = st.text_area(
        "Motivo do cancelamento / estorno *",
        placeholder="Ex.: Desistência do cliente / Devolução de mercadoria dentro do prazo",
        height=80,
        key=f"motivo_canc_ven_{venda.id}",
    )

    rotulo_btn = (
        "Confirmar estorno integrado da venda"
        if eh_estorno
        else "Confirmar cancelamento do orçamento"
    )
    if st.button(
        rotulo_btn,
        type="primary",
        icon=":material/undo:",
        use_container_width=True,
    ):
        try:
            dto = CancelamentoVendaDTO(motivo=motivo)
            SessionLocal = get_session_factory()
            with SessionLocal() as session:
                VendaService().cancelar_ou_estornar_venda(
                    session, ator, venda.id, dto
                )
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


# =============================================================================
# TELA PRINCIPAL DE VENDAS
# =============================================================================


def render() -> None:
    _usuario_real, usuario_efetivo = obter_contexto_sessao()
    if not pode_acessar_modulo(usuario_efetivo, ModuloSistema.VENDAS):
        st.error("Acesso não autorizado a este módulo.")
        return

    SessionLocal = get_session_factory()
    ven_svc = VendaService()
    pode_operar = tem_permissao(usuario_efetivo, AcaoPermissao.OPERAR_VENDAS)
    pode_estornar = tem_permissao(usuario_efetivo, AcaoPermissao.ESTORNAR_OPERACAO)

    if pode_operar:
        col_hdr, col_novo = st.columns([7.2, 2.8], vertical_alignment="center")
        with col_hdr:
            cabecalho_pagina(
                "Vendas de Balcão e Orçamentos",
                "Ponto de venda (PDV), controle de cotações, integração com estoque/financeiro e comprovantes em PDF.",
                icone="point_of_sale",
            )
        with col_novo:
            if st.button(
                "Nova venda / orçamento",
                type="primary",
                icon=":material/add_shopping_cart:",
                use_container_width=True,
            ):
                _limpar_carrinho_modal()
                modal_venda_orcamento(usuario_efetivo)
    else:
        cabecalho_pagina(
            "Vendas de Balcão e Orçamentos",
            "Ponto de venda (PDV), controle de cotações, integração com estoque/financeiro e comprovantes em PDF.",
            icone="point_of_sale",
        )

    # Faixa de download rápido quando uma venda acabou de ser concluída nesta sessão
    id_recem_str = st.session_state.get(CHAVE_ULTIMA_VENDA_CONCLUIDA)
    if id_recem_str:
        try:
            with SessionLocal() as session:
                det_recem = ven_svc.detalhar_venda(
                    session, usuario_efetivo, uuid.UUID(str(id_recem_str))
                )
            if det_recem.status == StatusVenda.CONCLUIDA.value:
                b_msg, b_pdf, b_fechar = st.columns(
                    [5.4, 2.8, 1.4], vertical_alignment="center"
                )
                with b_msg:
                    st.markdown(
                        f'<div class="hb-context-bar">'
                        f'Venda <span class="hb-mono"><b>{det_recem.codigo}</b></span> concluída · '
                        f"Cliente: <b>{det_recem.cliente_nome}</b> · "
                        f'Total: <span class="hb-mono">{formatar_moeda_brl(det_recem.valor_total)}</span>'
                        f"</div>",
                        unsafe_allow_html=True,
                    )
                with b_pdf:
                    st.download_button(
                        label=f"Baixar PDF ({det_recem.codigo})",
                        data=gerar_pdf_comprovante_venda(det_recem),
                        file_name=f"{det_recem.codigo}.pdf",
                        mime="application/pdf",
                        type="primary",
                        icon=":material/picture_as_pdf:",
                        use_container_width=True,
                        key="btn_dl_recem_concluida",
                    )
                with b_fechar:
                    if st.button(
                        "Ocultar",
                        type="secondary",
                        icon=":material/close:",
                        use_container_width=True,
                        key="btn_fechar_aviso_recem",
                    ):
                        st.session_state.pop(CHAVE_ULTIMA_VENDA_CONCLUIDA, None)
                        st.rerun()
        except Exception:
            st.session_state.pop(CHAVE_ULTIMA_VENDA_CONCLUIDA, None)

    with SessionLocal() as session:
        resumo = ven_svc.obter_resumo(session, usuario_efetivo)

    faixa_indicadores(
        [
            (
                "Orçamentos em Aberto",
                str(resumo.orcamentos_abertos),
                "Aguardando fechamento",
                "request_quote",
            ),
            (
                "Vendas no Mês",
                str(resumo.vendas_concluidas_mes),
                "Operações faturadas",
                "shopping_bag",
            ),
            (
                "Faturamento (Mês)",
                formatar_moeda_brl(resumo.faturamento_mes),
                "Receita comercial de balcão",
                "payments",
            ),
            (
                "Ticket Médio (Mês)",
                formatar_moeda_brl(resumo.ticket_medio_mes),
                "Média por venda concluída",
                "analytics",
            ),
        ]
    )

    dt_ini: Optional[date] = None
    dt_fim: Optional[date] = None

    with st.container(border=True):
        f1, f2, f3 = st.columns([3.2, 2.0, 1.8], vertical_alignment="bottom")
        with f1:
            busca = st.text_input(
                "Buscar venda ou orçamento",
                placeholder="Código VD-..., nome/CPF do cliente ou vendedor...",
                key="ven_filtro_busca",
            )
        with f2:
            mapa_status: dict[str, Optional[str]] = {
                "Todos os status": None,
                "Orçamentos em aberto": StatusVenda.ORCAMENTO.value,
                "Vendas concluídas": StatusVenda.CONCLUIDA.value,
                "Canceladas / Estornadas": StatusVenda.CANCELADA.value,
            }
            rot_status = st.selectbox(
                "Status",
                options=list(mapa_status.keys()),
                key="ven_filtro_status",
            )
            status_escolhido = mapa_status[rot_status]
        with f3:
            filtrar_periodo = st.checkbox(
                "Filtrar por período",
                value=False,
                key="ven_chk_periodo",
            )

        if filtrar_periodo:
            d1, d2, _ = st.columns([1.8, 1.8, 4.4], vertical_alignment="bottom")
            with d1:
                dt_ini = st.date_input(
                    "Data inicial",
                    value=date.today() - timedelta(days=30),
                    format="DD/MM/YYYY",
                    key="ven_dt_ini",
                )
            with d2:
                dt_fim = st.date_input(
                    "Data final",
                    value=date.today(),
                    format="DD/MM/YYYY",
                    key="ven_dt_fim",
                )

    assinatura = f"{busca}|{status_escolhido}|{filtrar_periodo}|{dt_ini}|{dt_fim}"
    pagina_atual = obter_pagina_atual("ven_pag_lista", assinatura)

    try:
        with SessionLocal() as session:
            pag = ven_svc.listar_vendas_paginado(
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
            "Nenhuma venda ou orçamento encontrado para este filtro",
            "Clique em 'Nova venda / orçamento' para registrar um atendimento de balcão.",
            icone="point_of_sale",
        )
        return

    df_vendas = pd.DataFrame(
        [
            {
                "Código": v.codigo,
                "Data/Hora": _formatar_data_hora_br(v.concluida_em or v.criado_em),
                "Cliente": v.cliente_nome,
                "Itens": f"{v.qtd_itens_distintos} ({v.qtd_unidades_total} un.)",
                "Desconto": (
                    formatar_moeda_brl(v.desconto)
                    if v.desconto > Decimal("0.00")
                    else "—"
                ),
                "Valor Total": formatar_moeda_brl(v.valor_total),
                "Pagamento": (
                    f"{ROTULOS_FORMA_PAGAMENTO_PT.get(v.forma_pagamento, v.forma_pagamento)} ({v.numero_parcelas}x)"
                    if v.forma_pagamento
                    else "—"
                ),
                "Status": ROTULOS_STATUS_VENDA.get(v.status, v.status),
                "Vendedor(a)": v.vendedor_nome,
            }
            for v in pag.itens
        ]
    )

    idx_sel = render_tabela_selecionavel(
        df_vendas,
        key=f"tbl_vendas_{pag.pagina}",
        instrucao="Selecione uma linha da tabela para detalhar, concluir orçamento, baixar PDF ou estornar.",
    )

    if idx_sel is not None:
        v_sel = pag.itens[idx_sel]
        st.markdown(
            f'<div class="hb-context-bar">'
            f'Selecionada: <span class="hb-mono"><b>{v_sel.codigo}</b></span> · '
            f"<b>{v_sel.cliente_nome}</b> · "
            f'<span class="hb-mono">{formatar_moeda_brl(v_sel.valor_total)}</span> · '
            f"{ROTULOS_STATUS_VENDA.get(v_sel.status, v_sel.status)}"
            f"</div>",
            unsafe_allow_html=True,
        )

        if v_sel.status == StatusVenda.ORCAMENTO.value and pode_operar:
            b1, b2, b3, b4, _esp = st.columns([2.3, 1.9, 1.6, 2.0, 2.2])
            with b1:
                if st.button(
                    "Concluir / Faturar",
                    type="primary",
                    icon=":material/check_circle:",
                    use_container_width=True,
                    key="ctx_ven_concluir",
                ):
                    modal_concluir_orcamento(usuario_efetivo, v_sel.id)
            with b2:
                if st.button(
                    "Editar orçamento",
                    type="secondary",
                    icon=":material/edit:",
                    use_container_width=True,
                    key="ctx_ven_editar",
                ):
                    with SessionLocal() as session:
                        det_ed = ven_svc.detalhar_venda(
                            session, usuario_efetivo, v_sel.id
                        )
                    _limpar_carrinho_modal()
                    modal_venda_orcamento(usuario_efetivo, detalhe_edicao=det_ed)
            with b3:
                if st.button(
                    "Detalhar",
                    type="secondary",
                    icon=":material/receipt_long:",
                    use_container_width=True,
                    key="ctx_ven_det_orc",
                ):
                    modal_detalhe_venda(usuario_efetivo, v_sel.id)
            with b4:
                if st.button(
                    "Cancelar orçamento",
                    type="secondary",
                    icon=":material/undo:",
                    use_container_width=True,
                    key="ctx_ven_cancelar",
                ):
                    modal_cancelar_estornar_venda(usuario_efetivo, v_sel)

        elif v_sel.status == StatusVenda.CONCLUIDA.value:
            with SessionLocal() as session:
                det_pdf = ven_svc.detalhar_venda(session, usuario_efetivo, v_sel.id)
            pdf_bytes_sel = gerar_pdf_comprovante_venda(det_pdf)

            b1, b2, b3, _esp = st.columns([2.4, 2.5, 2.0, 3.1])
            with b1:
                st.download_button(
                    label="Baixar comprovante PDF",
                    data=pdf_bytes_sel,
                    file_name=f"{v_sel.codigo}.pdf",
                    mime="application/pdf",
                    type="primary",
                    icon=":material/picture_as_pdf:",
                    use_container_width=True,
                    key=f"ctx_ven_pdf_{v_sel.id}",
                )
            with b2:
                if st.button(
                    "Detalhar venda e parcelas",
                    type="secondary",
                    icon=":material/receipt_long:",
                    use_container_width=True,
                    key="ctx_ven_det_conc",
                ):
                    modal_detalhe_venda(usuario_efetivo, v_sel.id)
            with b3:
                if pode_estornar:
                    if st.button(
                        "Estornar venda",
                        type="secondary",
                        icon=":material/undo:",
                        use_container_width=True,
                        key="ctx_ven_estornar",
                    ):
                        modal_cancelar_estornar_venda(usuario_efetivo, v_sel)
        else:
            b1, _esp = st.columns([2.5, 7.5])
            with b1:
                if st.button(
                    "Detalhar histórico",
                    type="secondary",
                    icon=":material/receipt_long:",
                    use_container_width=True,
                    key="ctx_ven_det_canc",
                ):
                    modal_detalhe_venda(usuario_efetivo, v_sel.id)

    render_controles_paginacao(
        chave_estado="ven_pag_lista",
        pagina_atual=pag.pagina,
        total_registros=pag.total,
        tamanho_pagina=pag.tamanho_pagina,
        inicio=pag.inicio_intervalo,
        fim=pag.fim_intervalo,
    )


if "_hb_usuario_real_atual" in st.session_state:
    render()
