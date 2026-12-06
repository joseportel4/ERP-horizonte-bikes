from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal
from typing import Optional

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from pydantic import ValidationError

from src.config.database import get_session_factory
from src.models.base import (
    FormaPagamento,
    OrigemFinanceiro,
    StatusFinanceiro,
    TipoFinanceiro,
)
from src.models.cadastros import Usuario
from src.models.financeiro import CategoriaFinanceira
from src.schemas.financeiro import (
    CancelamentoLancamentoManualDTO,
    CategoriaFinanceiraWriteDTO,
    CondicaoPagamentoDTO,
    LancamentoFinanceiroVisaoDTO,
    LancamentoManualWriteDTO,
    LiquidacaoTituloDTO,
)
from src.services.exceptions import ErroDominio
from src.services.financeiro_service import (
    CATEGORIAS_SISTEMA_PROTEGIDAS,
    FinanceiroService,
)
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
from src.utils.pdf_comprovantes import ROTULOS_FORMA_PAGAMENTO_PT

TAMANHO_PAGINA = 20

ROTULOS_ORIGEM: dict[str, str] = {
    OrigemFinanceiro.VENDA.value: "Venda (Balcão)",
    OrigemFinanceiro.OS.value: "Oficina (OS)",
    OrigemFinanceiro.COMPRA.value: "Compra (Fornecedor)",
    OrigemFinanceiro.MANUAL.value: "Avulso (Manual)",
}

OPCOES_FORMA_LIQUIDACAO: dict[str, FormaPagamento] = {
    "PIX": FormaPagamento.PIX,
    "Transferência Bancária": FormaPagamento.TRANSFERENCIA,
    "Boleto Bancário": FormaPagamento.BOLETO,
    "Dinheiro": FormaPagamento.DINHEIRO,
    "Cartão de Débito": FormaPagamento.CARTAO_DEBITO,
    "Cartão de Crédito": FormaPagamento.CARTAO_CREDITO,
    "Crediário Próprio": FormaPagamento.CREDIARIO,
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


def _rotulo_situacao_titulo(lanc: LancamentoFinanceiroVisaoDTO) -> str:
    if lanc.status == StatusFinanceiro.CANCELADO.value:
        return "Cancelado"
    if lanc.status == StatusFinanceiro.PAGO.value:
        return "Liquidado (Pago)"
    if lanc.esta_atrasado:
        return "VENCIDO (Em atraso)"
    return "Pendente (A vencer)"


# =============================================================================
# MODAIS OPERACIONAIS (@st.dialog)
# =============================================================================


@st.dialog("Novo Lançamento Financeiro Avulso", width="large")
def modal_novo_lancamento_manual(
    ator: Usuario,
    tipo_inicial: TipoFinanceiro = TipoFinanceiro.DESPESA,
) -> None:
    SessionLocal = get_session_factory()
    fin_svc = FinanceiroService()

    opcoes_tipo = {
        "Despesa Operacional (Saída — Contas a Pagar)": TipoFinanceiro.DESPESA,
        "Receita Avulsa (Entrada — Contas a Receber)": TipoFinanceiro.RECEITA,
    }
    chaves_tipo = list(opcoes_tipo.keys())
    idx_tipo = 0 if tipo_inicial == TipoFinanceiro.DESPESA else 1

    rot_tipo = st.selectbox(
        "Natureza do lançamento *",
        options=chaves_tipo,
        index=idx_tipo,
        key="fin_man_sel_tipo",
    )
    tipo_escolhido = opcoes_tipo[rot_tipo]

    with SessionLocal() as session:
        categorias: list[CategoriaFinanceira] = fin_svc.listar_categorias(
            session,
            ator,
            tipo=tipo_escolhido.value,
            apenas_ativas=True,
        )

    if not categorias:
        st.warning("Não há categorias financeiras ativas para esta natureza.")
        return

    mapa_cat = {c.nome: c for c in categorias}
    c1, c2 = st.columns([2.2, 1.3], vertical_alignment="bottom")
    with c1:
        rot_cat = st.selectbox(
            "Categoria do plano de contas *",
            options=list(mapa_cat.keys()),
            key=f"fin_man_sel_cat_{tipo_escolhido.value}",
        )
        cat_escolhida = mapa_cat[rot_cat]
    with c2:
        dt_comp = st.date_input(
            "Data de competência *",
            value=date.today(),
            format="DD/MM/YYYY",
            key="fin_man_dt_comp",
        )

    descricao = st.text_input(
        "Descrição detalhada *",
        placeholder="Ex.: Aluguel da loja competência vigente / Conta de energia elétrica / Ferramenta de bancada...",
        key="fin_man_desc",
    )

    v1, v2 = st.columns([1.4, 2.1], vertical_alignment="bottom")
    with v1:
        valor_float = st.number_input(
            "Valor total (R$) *",
            min_value=0.01,
            step=10.0,
            format="%.2f",
            value=100.00,
            key="fin_man_valor",
        )
    with v2:
        liquidar_agora = st.checkbox(
            "Já foi pago / recebido (liquidar imediatamente em parcela única)",
            value=False,
            key="fin_man_chk_pago_agora",
        )

    valor_dec = Decimal(f"{valor_float:.2f}")

    if liquidar_agora:
        p1, p2 = st.columns([1.8, 1.5], vertical_alignment="bottom")
        with p1:
            rot_forma = st.selectbox(
                "Forma utilizada na liquidação *",
                options=list(OPCOES_FORMA_LIQUIDACAO.keys()),
                key="fin_man_forma_imediata",
            )
            forma_escolhida: Optional[FormaPagamento] = OPCOES_FORMA_LIQUIDACAO[rot_forma]
        with p2:
            dt_pagto_imediato = st.date_input(
                "Data da liquidação *",
                value=date.today(),
                max_value=date.today(),
                format="DD/MM/YYYY",
                key="fin_man_dt_pagto_imediato",
            )
        condicao = CondicaoPagamentoDTO(
            total_parcelas=1,
            primeiro_vencimento=dt_pagto_imediato,
            intervalo_dias=0,
            forma_pagamento=forma_escolhida,
        )
    else:
        p1, p2, p3, p4 = st.columns([1.8, 1.0, 1.4, 1.1], vertical_alignment="bottom")
        with p1:
            opcoes_forma_pend: dict[str, Optional[FormaPagamento]] = {
                "Definir na baixa": None,
                **OPCOES_FORMA_LIQUIDACAO,
            }
            rot_f = st.selectbox(
                "Forma prevista",
                options=list(opcoes_forma_pend.keys()),
                key="fin_man_forma_pend",
            )
            forma_escolhida = opcoes_forma_pend[rot_f]
        with p2:
            n_parc = int(
                st.number_input(
                    "Parcelas",
                    min_value=1,
                    max_value=24,
                    step=1,
                    value=1,
                    key="fin_man_n_parc",
                )
            )
        with p3:
            dt_venc1 = st.date_input(
                "1º vencimento *",
                value=date.today() + timedelta(days=10),
                format="DD/MM/YYYY",
                key="fin_man_venc1",
            )
        with p4:
            interv = int(
                st.number_input(
                    "Intervalo (d)",
                    min_value=1 if n_parc > 1 else 0,
                    max_value=365,
                    step=5,
                    value=30,
                    disabled=(n_parc == 1),
                    key="fin_man_interv",
                )
            )
        dt_pagto_imediato = None
        condicao = CondicaoPagamentoDTO(
            total_parcelas=n_parc,
            primeiro_vencimento=dt_venc1,
            intervalo_dias=interv if n_parc > 1 else 30,
            forma_pagamento=forma_escolhida,
        )

        try:
            previa = fin_svc.prever_parcelas(valor_dec, condicao)
            if len(previa) > 1:
                st.caption("Prévia exata das parcelas a vencer:")
                st.dataframe(
                    pd.DataFrame(
                        [
                            {
                                "Parcela": f"{p.numero_parcela}/{p.total_parcelas}",
                                "Vencimento": _formatar_data_br(p.data_vencimento),
                                "Valor": formatar_moeda_brl(p.valor_original),
                            }
                            for p in previa
                        ]
                    ),
                    width="stretch",
                    hide_index=True,
                )
        except ErroDominio as exc:
            st.warning(str(exc))

    observacoes = st.text_input(
        "Observações / Nº do documento (opcional)",
        placeholder="Ex.: Referente ao boleto nº 34191... / Recibo assinado",
        key="fin_man_obs",
    )

    rotulo_btn = (
        "Registrar lançamento já liquidado"
        if liquidar_agora
        else "Registrar lançamento a vencer"
    )
    if st.button(
        rotulo_btn,
        type="primary",
        icon=":material/check_circle:",
        use_container_width=True,
    ):
        try:
            dto = LancamentoManualWriteDTO(
                categoria_financeira_id=cat_escolhida.id,
                tipo=tipo_escolhido,
                descricao=descricao,
                valor_total=valor_dec,
                data_competencia=dt_comp,
                condicao_pagamento=condicao,
                liquidar_imediatamente=liquidar_agora,
                data_pagamento=dt_pagto_imediato,
                observacoes=observacoes,
            )
            with SessionLocal() as session:
                fin_svc.registrar_lancamento_manual(session, ator, dto)
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


@st.dialog("Liquidar / Baixar Título Financeiro", width="large")
def modal_liquidar_titulo(ator: Usuario, lancamento: LancamentoFinanceiroVisaoDTO) -> None:
    eh_receita = lancamento.tipo == TipoFinanceiro.RECEITA.value
    acao_verbo = "Recebimento" if eh_receita else "Pagamento"

    st.markdown(
        f'<div class="hb-context-bar">'
        f'<b>{lancamento.descricao}</b> · Parcela <span class="hb-mono">{lancamento.numero_parcela}/{lancamento.total_parcelas}</span><br/>'
        f"Categoria: {lancamento.categoria_nome} · "
        f'Vencimento: <span class="hb-mono">{_formatar_data_br(lancamento.data_vencimento)}</span> · '
        f'Valor original: <span class="hb-mono"><b>{formatar_moeda_brl(lancamento.valor_original)}</b></span>'
        f"</div>",
        unsafe_allow_html=True,
    )
    st.caption(
        ":material/info: O valor original do título permanecerá preservado para histórico de eventuais juros, multas ou descontos financeiros (RN-FIN-03)."
    )

    chaves_formas = list(OPCOES_FORMA_LIQUIDACAO.keys())
    idx_forma = 0
    if lancamento.forma_pagamento:
        for idx, ch in enumerate(chaves_formas):
            if OPCOES_FORMA_LIQUIDACAO[ch].value == lancamento.forma_pagamento:
                idx_forma = idx
                break

    c1, c2, c3 = st.columns([1.4, 1.4, 1.8], vertical_alignment="bottom")
    with c1:
        val_pago_float = st.number_input(
            f"Valor efetivo do {acao_verbo.lower()} (R$) *",
            min_value=0.01,
            step=1.0,
            format="%.2f",
            value=float(lancamento.valor_original),
            key=f"liq_val_{lancamento.id}",
        )
    with c2:
        dt_pag = st.date_input(
            f"Data do {acao_verbo.lower()} *",
            value=date.today(),
            max_value=date.today(),
            format="DD/MM/YYYY",
            key=f"liq_dt_{lancamento.id}",
        )
    with c3:
        rot_forma = st.selectbox(
            "Forma utilizada *",
            options=chaves_formas,
            index=idx_forma,
            key=f"liq_forma_{lancamento.id}",
        )
        forma_sel = OPCOES_FORMA_LIQUIDACAO[rot_forma]

    val_pago_dec = Decimal(f"{val_pago_float:.2f}")
    dif = (val_pago_dec - lancamento.valor_original).quantize(Decimal("0.01"))
    if dif > Decimal("0.00"):
        st.caption(
            f"Acréscimo (juros / multa) apurado na baixa: +{formatar_moeda_brl(dif)}"
        )
    elif dif < Decimal("0.00"):
        st.caption(
            f"Abatimento / desconto financeiro na baixa: {formatar_moeda_brl(dif)}"
        )

    obs = st.text_input(
        "Observação da liquidação (opcional)",
        placeholder="Ex.: Comprovante bancário, NSU ou observação de juros/abatimento...",
        key=f"liq_obs_{lancamento.id}",
    )

    if st.button(
        f"Confirmar {acao_verbo.lower()} do título",
        type="primary",
        icon=":material/payments:",
        use_container_width=True,
    ):
        try:
            dto = LiquidacaoTituloDTO(
                valor_pago=val_pago_dec,
                data_pagamento=dt_pag,
                forma_pagamento=forma_sel,
                observacoes=obs,
            )
            SessionLocal = get_session_factory()
            with SessionLocal() as session:
                FinanceiroService().liquidar_titulo(
                    session, ator, lancamento.id, dto
                )
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


@st.dialog("Detalhes do Título Financeiro", width="large")
def modal_detalhe_lancamento(ator: Usuario, lancamento_id: uuid.UUID) -> None:
    SessionLocal = get_session_factory()
    with SessionLocal() as session:
        d = FinanceiroService().detalhar_lancamento(session, ator, lancamento_id)

    cod = f" ({d.origem_codigo})" if d.origem_codigo else ""
    st.markdown(
        f'<div class="hb-context-bar">'
        f"<b>{d.tipo}</b> · <b>{_rotulo_situacao_titulo(d)}</b> · "
        f'Origem: <b>{ROTULOS_ORIGEM.get(d.origem, d.origem)}</b><span class="hb-mono">{cod}</span><br/>'
        f'Parcela <span class="hb-mono"><b>{d.numero_parcela}/{d.total_parcelas}</b></span> · '
        f"Categoria: <b>{d.categoria_nome}</b>"
        f"</div>",
        unsafe_allow_html=True,
    )

    st.markdown(f"**Descrição:** {d.descricao}")

    faixa_indicadores(
        [
            ("Valor Original", formatar_moeda_brl(d.valor_original), None, "receipt_long"),
            ("Valor Liquidado", formatar_moeda_brl(d.valor_pago), None, "payments"),
            (
                "Variação na Baixa",
                formatar_moeda_brl(d.diferenca_liquidacao),
                None,
                "swap_vert",
            ),
        ]
    )

    forma_str = (
        ROTULOS_FORMA_PAGAMENTO_PT.get(d.forma_pagamento, d.forma_pagamento)
        if d.forma_pagamento
        else "—"
    )
    st.caption(
        f"Competência: {_formatar_data_br(d.data_competencia)} · "
        f"Vencimento: {_formatar_data_br(d.data_vencimento)} · "
        f"Liquidação: {_formatar_data_br(d.data_pagamento)} · "
        f"Forma: {forma_str}"
    )
    st.caption(
        f"Gerado por: {d.usuario_nome or '—'}"
        + (f" · Baixado por: {d.baixado_por_nome}" if d.baixado_por_nome else "")
    )

    if d.observacoes:
        st.markdown(f"**Observações / Trilha:** {d.observacoes}")


@st.dialog("Cancelar / Estornar Lançamento Manual", width="large")
def modal_cancelar_estornar_manual(
    ator: Usuario, lancamento: LancamentoFinanceiroVisaoDTO
) -> None:
    ja_pago = lancamento.status == StatusFinanceiro.PAGO.value
    st.markdown(
        f'<div class="hb-context-bar">'
        f"Lançamento manual: <b>{lancamento.descricao}</b> "
        f'(<span class="hb-mono">{formatar_moeda_brl(lancamento.valor_original)}</span>)'
        f"</div>",
        unsafe_allow_html=True,
    )
    if ja_pago:
        st.caption(
            "Este lançamento manual já está liquidado. Para preservar a trilha histórica (RN-GER-01), "
            "o registro original será mantido e o sistema gerará automaticamente um lançamento "
            "compensatório inverso recompondo o saldo do caixa."
        )
    else:
        st.caption(
            "Este lançamento manual ainda está pendente. O cancelamento marcará o título como CANCELADO sem impacto no caixa realizado."
        )

    motivo = st.text_area(
        "Motivo do cancelamento / estorno *",
        placeholder="Ex.: Duplicidade de digitação / Despesa renegociada ou cancelada",
        height=80,
        key=f"motivo_canc_man_{lancamento.id}",
    )
    rotulo = (
        "Confirmar estorno compensatório"
        if ja_pago
        else "Confirmar cancelamento do título"
    )
    if st.button(
        rotulo,
        type="primary",
        icon=":material/undo:",
        use_container_width=True,
    ):
        try:
            dto = CancelamentoLancamentoManualDTO(motivo=motivo)
            SessionLocal = get_session_factory()
            with SessionLocal() as session:
                FinanceiroService().cancelar_ou_estornar_lancamento_manual(
                    session, ator, lancamento.id, dto
                )
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


@st.dialog("Plano de Contas Financeiro", width="large", on_dismiss="rerun")
def modal_plano_contas(ator: Usuario) -> None:
    SessionLocal = get_session_factory()
    fin_svc = FinanceiroService()

    with SessionLocal() as session:
        categorias = fin_svc.listar_categorias(session, ator, apenas_ativas=False)

    rotulo_secao("Nova Categoria Financeira", icone="account_tree")
    nc1, nc2, nc3 = st.columns([2.4, 1.4, 1.4], vertical_alignment="bottom")
    with nc1:
        novo_nome = st.text_input(
            "Nome da categoria *",
            placeholder="Ex.: Marketing e Eventos / Contabilidade",
            key="fin_cat_novo_nome",
        )
    with nc2:
        op_tp = {
            "Despesa (Saída)": TipoFinanceiro.DESPESA,
            "Receita (Entrada)": TipoFinanceiro.RECEITA,
        }
        rot_tp = st.selectbox(
            "Natureza *",
            options=list(op_tp.keys()),
            key="fin_cat_novo_tipo",
        )
    with nc3:
        if st.button(
            "Criar categoria",
            type="primary",
            icon=":material/add_circle:",
            use_container_width=True,
            key="fin_btn_criar_cat",
        ):
            try:
                dto_c = CategoriaFinanceiraWriteDTO(
                    nome=novo_nome, tipo=op_tp[rot_tp]
                )
                with SessionLocal() as session:
                    fin_svc.criar_categoria(session, ator, dto_c)
                st.rerun(scope="fragment")
            except (ErroDominio, ValidationError, ValueError) as exc:
                st.error(_extrair_mensagem_erro(exc))

    rotulo_secao("Categorias Cadastradas", icone="list_alt")
    df_cat = pd.DataFrame(
        [
            {
                "Categoria": c.nome,
                "Natureza": c.tipo,
                "Padrão do Sistema": (
                    "Sim (Protegida)"
                    if c.nome.lower() in CATEGORIAS_SISTEMA_PROTEGIDAS
                    else "Não"
                ),
                "Status": "Ativa" if c.ativo else "Inativa",
            }
            for c in categorias
        ]
    )
    idx_c = render_tabela_selecionavel(
        df_cat,
        key="tbl_fin_categorias",
        instrucao="Selecione uma categoria customizada para ativar ou inativar.",
    )
    if idx_c is not None:
        cat_sel = categorias[idx_c]
        protegida = cat_sel.nome.lower() in CATEGORIAS_SISTEMA_PROTEGIDAS
        if protegida:
            st.caption(
                f":material/lock: A categoria '{cat_sel.nome}' alimenta integrações automáticas do ERP e permanece sempre ativa."
            )
        else:
            rot_acao = (
                f"Inativar '{cat_sel.nome}'"
                if cat_sel.ativo
                else f"Reativar '{cat_sel.nome}'"
            )
            ico_acao = (
                ":material/block:" if cat_sel.ativo else ":material/check_circle:"
            )
            if st.button(
                rot_acao,
                type="secondary",
                icon=ico_acao,
                key=f"btn_toggle_cat_{cat_sel.id}",
            ):
                try:
                    with SessionLocal() as session:
                        fin_svc.alterar_status_categoria(
                            session, ator, cat_sel.id, not cat_sel.ativo
                        )
                    st.rerun(scope="fragment")
                except ErroDominio as exc:
                    st.error(str(exc))


# =============================================================================
# SEÇÕES REUTILIZÁVEIS DAS ABAS (CONTAS A RECEBER / CONTAS A PAGAR / FLUXO)
# =============================================================================


def _render_aba_titulos(
    *,
    ator: Usuario,
    tipo_fixo: TipoFinanceiro,
    prefixo: str,
) -> None:
    SessionLocal = get_session_factory()
    fin_svc = FinanceiroService()
    eh_receita = tipo_fixo == TipoFinanceiro.RECEITA

    with SessionLocal() as session:
        categorias = fin_svc.listar_categorias(
            session, ator, tipo=tipo_fixo.value, apenas_ativas=False
        )

    dt_ini: Optional[date] = None
    dt_fim: Optional[date] = None

    with st.container(border=True):
        f1, f2, f3, f4 = st.columns(
            [2.6, 2.0, 1.8, 2.0], vertical_alignment="bottom"
        )
        with f1:
            busca = st.text_input(
                "Buscar por descrição ou código",
                placeholder="Descrição, VD-..., OS-... ou CP-...",
                key=f"{prefixo}_busca",
            )
        with f2:
            mapa_sit: dict[str, tuple[Optional[str], bool]] = {
                "Pendentes + Vencidos (Em aberto)": (
                    StatusFinanceiro.PENDENTE.value,
                    False,
                ),
                "Apenas VENCIDOS (Em atraso)": (None, True),
                "Todos os status": (None, False),
                "Liquidados (Pagos)": (StatusFinanceiro.PAGO.value, False),
                "Cancelados": (StatusFinanceiro.CANCELADO.value, False),
            }
            rot_sit = st.selectbox(
                "Situação",
                options=list(mapa_sit.keys()),
                key=f"{prefixo}_sit",
            )
            status_filtro, apenas_vencidos = mapa_sit[rot_sit]
        with f3:
            mapa_orig: dict[str, Optional[str]] = {
                "Todas as origens": None,
                "Venda (Balcão)": OrigemFinanceiro.VENDA.value,
                "Oficina (OS)": OrigemFinanceiro.OS.value,
                "Compra (Fornecedor)": OrigemFinanceiro.COMPRA.value,
                "Avulso (Manual)": OrigemFinanceiro.MANUAL.value,
            }
            rot_orig = st.selectbox(
                "Origem",
                options=list(mapa_orig.keys()),
                key=f"{prefixo}_orig",
            )
            origem_filtro = mapa_orig[rot_orig]
        with f4:
            mapa_cat_f: dict[str, Optional[uuid.UUID]] = {"Todas as categorias": None}
            for c in categorias:
                mapa_cat_f[c.nome] = c.id
            rot_cat_f = st.selectbox(
                "Categoria",
                options=list(mapa_cat_f.keys()),
                key=f"{prefixo}_cat",
            )
            categoria_filtro_id = mapa_cat_f[rot_cat_f]

        p_chk, p_campo, p_ini, p_fim = st.columns(
            [1.6, 1.8, 1.6, 1.6], vertical_alignment="bottom"
        )
        with p_chk:
            filtrar_datas = st.checkbox(
                "Filtrar datas",
                value=False,
                key=f"{prefixo}_chk_dt",
            )
        with p_campo:
            mapa_campo_dt = {
                "Por vencimento": "vencimento",
                "Por pagamento": "pagamento",
                "Por competência": "competencia",
            }
            rot_campo_dt = st.selectbox(
                "Referência de data",
                options=list(mapa_campo_dt.keys()),
                disabled=not filtrar_datas,
                key=f"{prefixo}_campo_dt",
            )
            campo_data_escolhido = mapa_campo_dt[rot_campo_dt]

        if filtrar_datas:
            with p_ini:
                dt_ini = st.date_input(
                    "De",
                    value=date.today() - timedelta(days=30),
                    format="DD/MM/YYYY",
                    key=f"{prefixo}_dt_ini",
                )
            with p_fim:
                dt_fim = st.date_input(
                    "Até",
                    value=date.today() + timedelta(days=30),
                    format="DD/MM/YYYY",
                    key=f"{prefixo}_dt_fim",
                )

    assinatura = (
        f"{busca}|{status_filtro}|{apenas_vencidos}|{origem_filtro}|"
        f"{categoria_filtro_id}|{filtrar_datas}|{campo_data_escolhido}|{dt_ini}|{dt_fim}"
    )
    chave_pag = f"{prefixo}_pag_lista"
    pagina_atual = obter_pagina_atual(chave_pag, assinatura)

    try:
        with SessionLocal() as session:
            pag = fin_svc.listar_lancamentos_paginado(
                session,
                ator,
                tipo=tipo_fixo.value,
                status=status_filtro,
                apenas_vencidos=apenas_vencidos,
                origem=origem_filtro,
                categoria_id=categoria_filtro_id,
                busca=busca,
                campo_data=campo_data_escolhido,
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
            "Nenhum título encontrado para os filtros selecionados",
            "Altere o filtro de situação acima (ex.: 'Todos os status') ou registre um novo lançamento avulso.",
            icone="account_balance_wallet",
        )
        return

    df_titulos = pd.DataFrame(
        [
            {
                "Vencimento": _formatar_data_br(l.data_vencimento),
                "Origem": (
                    f"{l.origem} · {l.origem_codigo}"
                    if l.origem_codigo
                    else ROTULOS_ORIGEM.get(l.origem, l.origem)
                ),
                "Categoria": l.categoria_nome,
                "Descrição": l.descricao,
                "Parc.": f"{l.numero_parcela}/{l.total_parcelas}",
                "Valor Original": formatar_moeda_brl(l.valor_original),
                "Valor Pago": formatar_moeda_brl(l.valor_pago),
                "Situação": _rotulo_situacao_titulo(l),
            }
            for l in pag.itens
        ]
    )

    idx_sel = render_tabela_selecionavel(
        df_titulos,
        key=f"tbl_{prefixo}_{pag.pagina}",
        instrucao="Clique em um título da tabela para registrar baixa financeira, detalhar ou estornar lançamentos manuais.",
    )

    if idx_sel is not None:
        l_sel = pag.itens[idx_sel]
        st.markdown(
            f'<div class="hb-context-bar">'
            f"Selecionado: <b>{l_sel.descricao}</b> · "
            f'Venc.: <span class="hb-mono">{_formatar_data_br(l_sel.data_vencimento)}</span> · '
            f'<span class="hb-mono"><b>{formatar_moeda_brl(l_sel.valor_original)}</b></span> · '
            f"{_rotulo_situacao_titulo(l_sel)}"
            f"</div>",
            unsafe_allow_html=True,
        )

        b1, b2, b3, _esp = st.columns([2.5, 2.0, 2.4, 3.1])
        with b1:
            if l_sel.status == StatusFinanceiro.PENDENTE.value:
                rot_baixa = (
                    "Registrar recebimento"
                    if eh_receita
                    else "Registrar pagamento"
                )
                if st.button(
                    rot_baixa,
                    type="primary",
                    icon=":material/payments:",
                    use_container_width=True,
                    key=f"ctx_liq_{prefixo}_{l_sel.id}",
                ):
                    modal_liquidar_titulo(ator, l_sel)
        with b2:
            if st.button(
                "Detalhar título",
                type="secondary",
                icon=":material/receipt_long:",
                use_container_width=True,
                key=f"ctx_det_{prefixo}_{l_sel.id}",
            ):
                modal_detalhe_lancamento(ator, l_sel.id)
        with b3:
            if (
                l_sel.origem == OrigemFinanceiro.MANUAL.value
                and l_sel.status != StatusFinanceiro.CANCELADO.value
            ):
                rot_man = (
                    "Estornar manual"
                    if l_sel.status == StatusFinanceiro.PAGO.value
                    else "Cancelar manual"
                )
                if st.button(
                    rot_man,
                    type="secondary",
                    icon=":material/undo:",
                    use_container_width=True,
                    key=f"ctx_canc_man_{prefixo}_{l_sel.id}",
                ):
                    modal_cancelar_estornar_manual(ator, l_sel)

        if (
            l_sel.origem != OrigemFinanceiro.MANUAL.value
            and l_sel.status != StatusFinanceiro.CANCELADO.value
        ):
            doc_ref = f" ({l_sel.origem_codigo})" if l_sel.origem_codigo else ""
            st.caption(
                f":material/shield: Integridade protegida (RN-FIN-05): título gerado por {l_sel.origem}{doc_ref}. "
                "Eventual cancelamento deve ser feito no módulo de origem para sincronizar o Estoque."
            )

    render_controles_paginacao(
        chave_estado=chave_pag,
        pagina_atual=pag.pagina,
        total_registros=pag.total,
        tamanho_pagina=pag.tamanho_pagina,
        inicio=pag.inicio_intervalo,
        fim=pag.fim_intervalo,
    )


def _render_aba_fluxo_caixa(ator: Usuario) -> None:
    SessionLocal = get_session_factory()
    fin_svc = FinanceiroService()
    hoje = date.today()

    inicio_mes = date(hoje.year, hoje.month, 1)
    if hoje.month == 12:
        fim_mes = date(hoje.year + 1, 1, 1) - timedelta(days=1)
    else:
        fim_mes = date(hoje.year, hoje.month + 1, 1) - timedelta(days=1)

    with st.container(border=True):
        c_per, c_agrup, c_ini, c_fim = st.columns(
            [2.4, 1.6, 1.5, 1.5], vertical_alignment="bottom"
        )
        with c_per:
            opcoes_horizonte = [
                "Mês atual completo",
                "Últimos 30 dias + Próximos 30 dias",
                "Próximos 60 dias (Projeção)",
                "Últimos 6 meses (Histórico + Mês atual)",
                "Intervalo personalizado",
            ]
            horizonte = st.selectbox(
                "Horizonte de análise",
                options=opcoes_horizonte,
                key="fcx_horizonte",
            )
        with c_agrup:
            mapa_agrup = {
                "Automático": None,
                "Diário": "DIARIO",
                "Mensal": "MENSAL",
            }
            rot_agrup = st.selectbox(
                "Agrupamento temporal",
                options=list(mapa_agrup.keys()),
                key="fcx_agrup",
            )
            agrupamento = mapa_agrup[rot_agrup]

        if horizonte == "Mês atual completo":
            dt_ini_padrao, dt_fim_padrao = inicio_mes, fim_mes
        elif horizonte == "Últimos 30 dias + Próximos 30 dias":
            dt_ini_padrao, dt_fim_padrao = (
                hoje - timedelta(days=30),
                hoje + timedelta(days=30),
            )
        elif horizonte == "Próximos 60 dias (Projeção)":
            dt_ini_padrao, dt_fim_padrao = hoje, hoje + timedelta(days=60)
        elif horizonte == "Últimos 6 meses (Histórico + Mês atual)":
            dt_ini_padrao, dt_fim_padrao = hoje - timedelta(days=180), fim_mes
        else:
            dt_ini_padrao, dt_fim_padrao = inicio_mes, fim_mes

        personalizado = horizonte == "Intervalo personalizado"
        with c_ini:
            dt_ini = st.date_input(
                "Data inicial",
                value=dt_ini_padrao,
                format="DD/MM/YYYY",
                disabled=not personalizado,
                key="fcx_dt_ini",
            )
        with c_fim:
            dt_fim = st.date_input(
                "Data final",
                value=dt_fim_padrao,
                format="DD/MM/YYYY",
                disabled=not personalizado,
                key="fcx_dt_fim",
            )

    dt_ini_efetiva = dt_ini if personalizado else dt_ini_padrao
    dt_fim_efetiva = dt_fim if personalizado else dt_fim_padrao

    try:
        with SessionLocal() as session:
            fluxo = fin_svc.obter_fluxo_caixa(
                session,
                ator,
                data_inicial=dt_ini_efetiva,
                data_final=dt_fim_efetiva,
                agrupamento=agrupamento,
            )
    except ErroDominio as exc:
        st.error(str(exc))
        return

    faixa_indicadores(
        [
            (
                "Saldo Inicial (Caixa)",
                formatar_moeda_brl(fluxo.saldo_inicial_realizado),
                f"Acumulado antes de {_formatar_data_br(fluxo.data_inicial)}",
                "savings",
            ),
            (
                "Resultado Realizado",
                formatar_moeda_brl(fluxo.resultado_realizado_periodo),
                f"+{formatar_moeda_brl(fluxo.entradas_realizadas_periodo)} / -{formatar_moeda_brl(fluxo.saidas_realizadas_periodo)}",
                "swap_vert",
            ),
            (
                "Saldo Realizado Final",
                formatar_moeda_brl(fluxo.saldo_final_realizado),
                "Apenas títulos já liquidados",
                "account_balance",
            ),
            (
                "Pendências no Período",
                formatar_moeda_brl(fluxo.a_receber_periodo - fluxo.a_pagar_periodo),
                f"Receber {formatar_moeda_brl(fluxo.a_receber_periodo)} · Pagar {formatar_moeda_brl(fluxo.a_pagar_periodo)}",
                "schedule",
            ),
            (
                "Saldo Final Projetado",
                formatar_moeda_brl(fluxo.saldo_final_projetado),
                f"Posição estimada em {_formatar_data_br(fluxo.data_final)}",
                "trending_up",
            ),
        ]
    )

    rotulo_secao("Conciliação Consolidada por Módulo de Origem", icone="hub")
    df_origens = pd.DataFrame(
        [
            {
                "Módulo Gerador": ROTULOS_ORIGEM.get(o.origem, o.origem),
                "Entradas Realizadas": formatar_moeda_brl(o.entradas_realizadas),
                "Saídas Realizadas": formatar_moeda_brl(o.saidas_realizadas),
                "A Receber (Pendente)": formatar_moeda_brl(o.a_receber_pendente),
                "A Pagar (Pendente)": formatar_moeda_brl(o.a_pagar_pendente),
                "Líquido Realizado": formatar_moeda_brl(o.saldo_liquido_realizado),
                "Líquido Projetado": formatar_moeda_brl(o.saldo_liquido_projetado),
            }
            for o in fluxo.por_origem
        ]
    )
    st.dataframe(df_origens, width="stretch", hide_index=True)

    rotulo_secao(
        f"Evolução Temporal ({'Diária' if fluxo.agrupamento == 'DIARIO' else 'Mensal'}) — Realizado vs. Projetado",
        icone="stacked_bar_chart",
    )
    if not fluxo.serie_temporal:
        estado_vazio(
            "Sem movimentações financeiras neste intervalo",
            "Amplie o horizonte de datas acima ou registre operações comerciais/avulsas.",
            icone="query_stats",
        )
        return

    rotulos_x = [p.rotulo for p in fluxo.serie_temporal]
    entradas_tot = [
        float(p.entradas_realizadas + p.a_receber_projetado)
        for p in fluxo.serie_temporal
    ]
    saidas_tot = [
        float(p.saidas_realizadas + p.a_pagar_projetado)
        for p in fluxo.serie_temporal
    ]
    saldo_acum = [
        float(p.saldo_acumulado_projetado) for p in fluxo.serie_temporal
    ]

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=rotulos_x,
            y=entradas_tot,
            name="Entradas (Realizado + A Receber)",
            marker_color="#F4EDE0",
        )
    )
    fig.add_trace(
        go.Bar(
            x=rotulos_x,
            y=saidas_tot,
            name="Saídas (Realizado + A Pagar)",
            marker_color="#3A517D",
        )
    )
    fig.add_trace(
        go.Scatter(
            x=rotulos_x,
            y=saldo_acum,
            name="Saldo Acumulado Projetado",
            mode="lines+markers",
            line={"color": "#FF5C4D", "width": 3},
            marker={"size": 7, "color": "#FF5C4D"},
        )
    )
    fig.update_layout(
        barmode="group",
        height=350,
        margin={"l": 16, "r": 16, "t": 28, "b": 24},
        paper_bgcolor="#1D2E52",
        plot_bgcolor="#1D2E52",
        font={"family": "Plus Jakarta Sans, sans-serif", "color": "#F4EDE0", "size": 12},
        legend={
            "orientation": "h",
            "yanchor": "bottom",
            "y": 1.02,
            "xanchor": "left",
            "x": 0,
        },
        yaxis={
            "gridcolor": "rgba(244, 237, 224, 0.14)",
            "zerolinecolor": "rgba(244, 237, 224, 0.30)",
            "tickprefix": "R$ ",
        },
        xaxis={"showgrid": False},
    )
    with st.container(border=True):
        st.plotly_chart(fig, use_container_width=True)

    df_serie = pd.DataFrame(
        [
            {
                "Período": p.rotulo,
                "Entradas Realizadas": formatar_moeda_brl(p.entradas_realizadas),
                "Saídas Realizadas": formatar_moeda_brl(p.saidas_realizadas),
                "A Receber (Pendente)": formatar_moeda_brl(p.a_receber_projetado),
                "A Pagar (Pendente)": formatar_moeda_brl(p.a_pagar_projetado),
                "Líquido Realizado": formatar_moeda_brl(p.liquido_realizado),
                "Líquido Projetado": formatar_moeda_brl(p.liquido_projetado),
                "Saldo Acumulado Projetado": formatar_moeda_brl(
                    p.saldo_acumulado_projetado
                ),
            }
            for p in fluxo.serie_temporal
        ]
    )
    st.dataframe(df_serie, width="stretch", hide_index=True)


# =============================================================================
# TELA PRINCIPAL DO MÓDULO FINANCEIRO
# =============================================================================


def render() -> None:
    _usuario_real, usuario_efetivo = obter_contexto_sessao()
    if not pode_acessar_modulo(usuario_efetivo, ModuloSistema.FINANCEIRO):
        st.error("Acesso não autorizado a este módulo.")
        return

    SessionLocal = get_session_factory()
    fin_svc = FinanceiroService()
    pode_operar = tem_permissao(usuario_efetivo, AcaoPermissao.OPERAR_FINANCEIRO)

    if pode_operar:
        col_hdr, col_cat, col_novo = st.columns(
            [5.3, 2.1, 2.6], vertical_alignment="center"
        )
        with col_hdr:
            cabecalho_pagina(
                "Gestão Financeira e Fluxo de Caixa",
                "Consolidação de Contas a Receber, Contas a Pagar, despesas operacionais avulsas e projeção de tesouraria.",
                icone="account_balance_wallet",
            )
        with col_cat:
            if st.button(
                "Plano de contas",
                type="secondary",
                icon=":material/account_tree:",
                use_container_width=True,
            ):
                modal_plano_contas(usuario_efetivo)
        with col_novo:
            if st.button(
                "Novo lançamento avulso",
                type="primary",
                icon=":material/add_card:",
                use_container_width=True,
            ):
                modal_novo_lancamento_manual(usuario_efetivo)
    else:
        cabecalho_pagina(
            "Gestão Financeira e Fluxo de Caixa",
            "Consolidação de Contas a Receber, Contas a Pagar, despesas operacionais avulsas e projeção de tesouraria.",
            icone="account_balance_wallet",
        )

    with SessionLocal() as session:
        resumo = fin_svc.obter_resumo_painel(session, usuario_efetivo)

    det_rec_venc = (
        f"Em atraso: {formatar_moeda_brl(resumo.a_receber_vencido)} ({resumo.qtd_receber_vencido})"
        if resumo.qtd_receber_vencido > 0
        else "Nenhum título vencido"
    )
    det_pag_venc = (
        f"Vencido: {formatar_moeda_brl(resumo.a_pagar_vencido)} ({resumo.qtd_pagar_vencido})"
        if resumo.qtd_pagar_vencido > 0
        else "Em dia com fornecedores"
    )

    faixa_indicadores(
        [
            (
                "Saldo Atual em Caixa",
                formatar_moeda_brl(resumo.saldo_atual_caixa),
                "Entradas pagas − Saídas pagas",
                "account_balance_wallet",
            ),
            (
                "Contas a Receber",
                formatar_moeda_brl(resumo.a_receber_pendente),
                det_rec_venc,
                "south_west",
            ),
            (
                "Contas a Pagar",
                formatar_moeda_brl(resumo.a_pagar_pendente),
                det_pag_venc,
                "north_east",
            ),
            (
                "Resultado Realizado (Mês)",
                formatar_moeda_brl(resumo.resultado_realizado_mes),
                f"+{formatar_moeda_brl(resumo.receitas_pagas_mes)} / -{formatar_moeda_brl(resumo.despesas_pagas_mes)}",
                "monitoring",
            ),
        ]
    )

    aba_receber, aba_pagar, aba_fluxo = st.tabs(
        [
            ":material/south_west: Contas a Receber",
            ":material/north_east: Contas a Pagar",
            ":material/stacked_bar_chart: Fluxo de Caixa (Realizado vs. Projetado)",
        ]
    )

    with aba_receber:
        _render_aba_titulos(
            ator=usuario_efetivo,
            tipo_fixo=TipoFinanceiro.RECEITA,
            prefixo="fin_rec",
        )

    with aba_pagar:
        _render_aba_titulos(
            ator=usuario_efetivo,
            tipo_fixo=TipoFinanceiro.DESPESA,
            prefixo="fin_pag",
        )

    with aba_fluxo:
        _render_aba_fluxo_caixa(usuario_efetivo)


if "_hb_usuario_real_atual" in st.session_state:
    render()
