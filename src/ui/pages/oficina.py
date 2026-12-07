from __future__ import annotations

import uuid
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Any, Optional

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from src.config.database import get_session_factory
from src.models.base import (
    FormaPagamento,
    StatusOS,
    TipoItem,
)
from src.models.cadastros import BicicletaCliente, Cliente, Usuario
from src.schemas.cadastros import BicicletaWriteDTO
from src.schemas.financeiro import CondicaoPagamentoDTO
from src.schemas.oficina import (
    AberturaOSDTO,
    AtualizarDiagnosticoOSDTO,
    CancelamentoOSDTO,
    EntregaOSDTO,
    ItemPecaOSWriteDTO,
    ItemServicoOSWriteDTO,
    OrdemServicoVisaoDTO,
    TransicaoStatusOSDTO,
)
from src.schemas.vendas import eh_pagamento_a_vista
from src.services.catalogo_service import CatalogoService
from src.services.cliente_service import ClienteService
from src.services.exceptions import ErroDominio
from src.services.financeiro_service import FinanceiroService
from src.services.os_service import OrdemServicoService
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
from src.utils.pdf_comprovantes import (
    ROTULOS_FORMA_PAGAMENTO_PT,
    gerar_pdf_comprovante_os,
)

TAMANHO_PAGINA = 20
CHAVE_ULTIMA_OS_ENTREGUE = "_hb_os_recem_entregue_id"

ROTULOS_STATUS_OS: dict[str, str] = {
    StatusOS.ABERTA.value: "Aberta (Recepção)",
    StatusOS.AGUARDANDO_APROVACAO.value: "Aguardando Aprovação",
    StatusOS.EM_MANUTENCAO.value: "Em Manutenção",
    StatusOS.PRONTA.value: "Pronta p/ Retirada",
    StatusOS.ENTREGUE.value: "Entregue / Faturada",
    StatusOS.CANCELADA.value: "Cancelada / Estornada",
}

OPCOES_PAGAMENTO_OS: dict[str, FormaPagamento] = {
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


def _formatar_data_hora_br(dt: Optional[datetime]) -> str:
    if dt is None:
        return "—"
    return dt.astimezone().strftime("%d/%m/%Y %H:%M")


def _combinar_previsao_entrega(usar_previsao: bool, d: date) -> Optional[datetime]:
    if not usar_previsao:
        return None
    return datetime.combine(d, time(18, 0), tzinfo=timezone.utc)


def _render_bloco_pagamento_os(
    *,
    valor_total: Decimal,
    prefixo_key: str,
) -> tuple[CondicaoPagamentoDTO, Optional[str]]:
    rotulo_secao("Condição de Pagamento (Contas a Receber)", icone="payments")

    rot_forma = st.selectbox(
        "Forma de pagamento *",
        options=list(OPCOES_PAGAMENTO_OS.keys()),
        key=f"{prefixo_key}_forma",
    )
    forma = OPCOES_PAGAMENTO_OS[rot_forma]
    a_vista = eh_pagamento_a_vista(forma)

    if a_vista:
        total_parcelas = 1
        primeiro_vencimento = date.today()
        intervalo_dias = 0
        st.caption(
            ":material/bolt: Liquidação imediata à vista: o título de receita da oficina nascerá quitado na data de hoje."
        )
    else:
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
        placeholder="Ex.: Comprovante PIX, NSU cartão ou observação de cobrança...",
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


@st.dialog("Recepção — Nova Ordem de Serviço", width="large")
def modal_nova_os(ator: Usuario) -> None:
    SessionLocal = get_session_factory()
    cli_svc = ClienteService()
    os_svc = OrdemServicoService()

    termo_cli = st.text_input(
        "Pesquisar cliente ativo (nome, CPF/CNPJ ou telefone)",
        placeholder="Digite para localizar o proprietário da bicicleta (até 20 resultados)...",
        key="os_novo_busca_cli",
    )
    with SessionLocal() as session:
        clientes: list[Cliente] = cli_svc.buscar_clientes_rapido(
            session, ator, busca=termo_cli, limite=20
        )
        mecanicos: list[Usuario] = os_svc.listar_mecanicos_elegiveis(session, ator)

    if not clientes:
        st.info(
            "Nenhum cliente ativo encontrado. Cadastre o cliente no módulo de Cadastros antes de abrir a OS."
        )
        return
    if not mecanicos:
        st.warning("Não há mecânicos ativos cadastrados para assumir a Ordem de Serviço.")
        return

    mapa_cli = {
        f"{c.nome} · {c.cpf_cnpj or 'Sem doc.'}": c for c in clientes
    }
    rot_cli = st.selectbox(
        "Cliente *",
        options=list(mapa_cli.keys()),
        key="os_novo_sel_cli",
    )
    cliente_sel = mapa_cli[rot_cli]

    with SessionLocal() as session:
        bikes: list[BicicletaCliente] = cli_svc.listar_bicicletas_do_cliente(
            session, ator, cliente_sel.id, apenas_ativas=True
        )

    bike_escolhida: Optional[BicicletaCliente] = None
    if bikes:
        mapa_bikes = {
            f"{b.marca} {b.modelo}"
            + (f" · Aro {b.aro}" if b.aro else "")
            + (f" · {b.cor}" if b.cor else "")
            + (f" [Série: {b.numero_serie}]" if b.numero_serie else ""): b
            for b in bikes
        }
        rot_bike = st.selectbox(
            "Bicicleta do cliente *",
            options=list(mapa_bikes.keys()),
            key=f"os_novo_sel_bike_{cliente_sel.id}",
        )
        bike_escolhida = mapa_bikes[rot_bike]
    else:
        st.warning(
            f"O cliente '{cliente_sel.nome}' ainda não possui bicicleta ativa cadastrada. "
            "Cadastre a bicicleta abaixo para continuar."
        )

    with st.expander(
        ":material/pedal_bike: Cadastrar nova bicicleta para este cliente",
        expanded=not bool(bikes),
    ):
        nb1, nb2, nb3, nb4 = st.columns([1.4, 1.6, 0.9, 1.1])
        with nb1:
            nb_marca = st.text_input("Marca *", key=f"os_nb_marca_{cliente_sel.id}")
        with nb2:
            nb_modelo = st.text_input("Modelo *", key=f"os_nb_mod_{cliente_sel.id}")
        with nb3:
            nb_aro = st.text_input(
                "Aro", placeholder="29", key=f"os_nb_aro_{cliente_sel.id}"
            )
        with nb4:
            nb_cor = st.text_input("Cor", key=f"os_nb_cor_{cliente_sel.id}")
        nb_serie = st.text_input(
            "Número de série / quadro (opcional)",
            key=f"os_nb_serie_{cliente_sel.id}",
        )
        if st.button(
            "Salvar bicicleta e vincular ao cliente",
            type="secondary",
            icon=":material/pedal_bike:",
            key=f"os_btn_salvar_bike_{cliente_sel.id}",
        ):
            try:
                dto_b = BicicletaWriteDTO(
                    cliente_id=cliente_sel.id,
                    marca=nb_marca,
                    modelo=nb_modelo,
                    aro=nb_aro,
                    cor=nb_cor,
                    numero_serie=nb_serie,
                )
                with SessionLocal() as session:
                    cli_svc.criar_bicicleta(session, ator, dto_b)
                st.rerun(scope="fragment")
            except (ErroDominio, ValidationError, ValueError) as exc:
                st.error(_extrair_mensagem_erro(exc))

    c_mec, c_prev_chk, c_prev_dt = st.columns(
        [2.2, 1.3, 1.5], vertical_alignment="bottom"
    )
    with c_mec:
        mapa_mec = {f"{m.nome} ({m.perfil})": m for m in mecanicos}
        rot_mec = st.selectbox(
            "Mecânico responsável principal *",
            options=list(mapa_mec.keys()),
            key="os_novo_sel_mec",
        )
        mecanico_sel = mapa_mec[rot_mec]
    with c_prev_chk:
        usar_previsao = st.checkbox(
            "Definir previsão",
            value=True,
            key="os_novo_chk_prev",
        )
    with c_prev_dt:
        dt_prev = st.date_input(
            "Previsão de entrega",
            value=date.today() + timedelta(days=2),
            format="DD/MM/YYYY",
            disabled=not usar_previsao,
            key="os_novo_dt_prev",
        )

    problema = st.text_area(
        "Problema relatado pelo cliente / Serviço solicitado *",
        placeholder="Ex.: Marchas pulando sob carga, barulho no movimento central e revisão dos freios hidráulicos...",
        height=85,
        key="os_novo_problema",
    )
    observacoes = st.text_input(
        "Observações de recepção / estado visual (opcional)",
        placeholder="Ex.: Deixou com bolsa de selim e ciclocomputador; arranhão prévio no garfo...",
        key="os_novo_obs",
    )

    if st.button(
        "Registrar recepção e abrir OS",
        type="primary",
        icon=":material/add_task:",
        use_container_width=True,
        disabled=(bike_escolhida is None),
    ):
        if bike_escolhida is None:
            st.error("Cadastre ou selecione uma bicicleta do cliente.")
            return
        try:
            dto = AberturaOSDTO(
                cliente_id=cliente_sel.id,
                bicicleta_id=bike_escolhida.id,
                mecanico_id=mecanico_sel.id,
                problema_relatado=problema,
                previsao_entrega=_combinar_previsao_entrega(usar_previsao, dt_prev),
                observacoes=observacoes,
            )
            with SessionLocal() as session:
                os_svc.abrir_os(session, ator, dto)
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


@st.dialog(
    "Bancada Técnica — Diagnóstico, Peças e Execução",
    width="large",
    on_dismiss="rerun",
)
def modal_bancada_os(ator: Usuario, os_id: uuid.UUID) -> None:
    SessionLocal = get_session_factory()
    os_svc = OrdemServicoService()
    cat_svc = CatalogoService()

    with SessionLocal() as session:
        d = os_svc.detalhar_os(session, ator, os_id)
        mecanicos = os_svc.listar_mecanicos_elegiveis(session, ator)

    st.markdown(
        f'<div class="hb-context-bar">'
        f'<span class="hb-mono"><b>{d.codigo}</b></span> · '
        f"Status: <b>{ROTULOS_STATUS_OS.get(d.status, d.status)}</b> · "
        f"Cliente: <b>{d.cliente_nome}</b> · Bike: <b>{d.bicicleta_descricao}</b><br/>"
        f"Relato: {d.problema_relatado}"
        f"</div>",
        unsafe_allow_html=True,
    )

    aba_diag, aba_itens, aba_etapa = st.tabs(
        [
            ":material/assignment: 1. Parecer Técnico",
            ":material/handyman: 2. Serviços e Peças",
            ":material/task_alt: 3. Avançar Etapa da OS",
        ]
    )

    with aba_diag:
        mapa_mec = {f"{m.nome} ({m.perfil})": m for m in mecanicos}
        chaves_mec = list(mapa_mec.keys())
        idx_mec = 0
        for idx, ch in enumerate(chaves_mec):
            if mapa_mec[ch].id == d.mecanico_id:
                idx_mec = idx
                break

        m1, m2, m3 = st.columns([2.2, 1.3, 1.5], vertical_alignment="bottom")
        with m1:
            rot_mec = st.selectbox(
                "Mecânico responsável",
                options=chaves_mec,
                index=idx_mec,
                key=f"banc_mec_{d.id}",
            )
            mec_escolhido = mapa_mec[rot_mec]
        with m2:
            tem_prev = st.checkbox(
                "Previsão ativa",
                value=(d.previsao_entrega is not None),
                key=f"banc_chk_prev_{d.id}",
            )
        with m3:
            dt_prev_val = (
                d.previsao_entrega.astimezone().date()
                if d.previsao_entrega is not None
                else date.today() + timedelta(days=1)
            )
            dt_prev = st.date_input(
                "Previsão",
                value=dt_prev_val,
                format="DD/MM/YYYY",
                disabled=not tem_prev,
                key=f"banc_dt_prev_{d.id}",
            )

        diag_txt = st.text_area(
            "Diagnóstico técnico da bancada",
            value=d.diagnostico_tecnico or "",
            placeholder="Descreva a avaliação mecânica, desgastes medidos e recomendações...",
            height=90,
            key=f"banc_diag_{d.id}",
        )
        obs_txt = st.text_input(
            "Observações gerais",
            value=d.observacoes or "",
            key=f"banc_obs_{d.id}",
        )
        if st.button(
            "Salvar diagnóstico e dados técnicos",
            type="secondary",
            icon=":material/save:",
            use_container_width=True,
            key=f"banc_btn_salvar_diag_{d.id}",
        ):
            try:
                dto_diag = AtualizarDiagnosticoOSDTO(
                    diagnostico_tecnico=diag_txt,
                    observacoes=obs_txt,
                    previsao_entrega=_combinar_previsao_entrega(tem_prev, dt_prev),
                    mecanico_id=mec_escolhido.id,
                )
                with SessionLocal() as session:
                    os_svc.atualizar_dados_tecnicos(session, ator, d.id, dto_diag)
                st.success("Parecer técnico atualizado.")
            except (ErroDominio, ValidationError, ValueError) as exc:
                st.error(_extrair_mensagem_erro(exc))

    with aba_itens:
        # Seção A: Serviços (Mão de Obra)
        rotulo_secao("Serviços de Mão de Obra", icone="handyman")
        busca_srv = st.text_input(
            "Buscar serviço ativo (código SRV-... ou nome)",
            placeholder="Digite para filtrar o catálogo de serviços...",
            key=f"banc_busca_srv_{d.id}",
        )
        with SessionLocal() as session:
            opcoes_srv = cat_svc.buscar_servicos_rapido(
                session, ator, busca=busca_srv, limite=20
            )

        if opcoes_srv:
            mapa_srv = {
                f"{s.codigo} — {s.nome} · {formatar_moeda_brl(s.preco_base)}"
                + (f" ({s.tempo_estimado_min} min)" if s.tempo_estimado_min else ""): s
                for s in opcoes_srv
            }
            s1, s2, s3 = st.columns([2.8, 0.9, 1.4], vertical_alignment="bottom")
            with s1:
                rot_srv = st.selectbox(
                    "Serviço",
                    options=list(mapa_srv.keys()),
                    key=f"banc_sel_srv_{d.id}",
                )
            with s2:
                qtd_srv = int(
                    st.number_input(
                        "Qtd.",
                        min_value=1,
                        step=1,
                        value=1,
                        key=f"banc_qtd_srv_{d.id}",
                    )
                )
            with s3:
                if st.button(
                    "Incluir serviço",
                    type="secondary",
                    icon=":material/add_circle:",
                    use_container_width=True,
                    key=f"banc_btn_add_srv_{d.id}",
                ):
                    try:
                        srv_sel = mapa_srv[rot_srv]
                        with SessionLocal() as session:
                            os_svc.adicionar_servico(
                                session,
                                ator,
                                d.id,
                                ItemServicoOSWriteDTO(
                                    servico_id=srv_sel.id,
                                    quantidade=qtd_srv,
                                ),
                            )
                        st.rerun(scope="fragment")
                    except (ErroDominio, ValidationError, ValueError) as exc:
                        st.error(_extrair_mensagem_erro(exc))

        if d.servicos:
            df_srv = pd.DataFrame(
                [
                    {
                        "Código": s.servico_codigo,
                        "Serviço": s.servico_nome,
                        "Qtd.": s.quantidade,
                        "Preço Unit.": formatar_moeda_brl(s.preco_unitario),
                        "Subtotal": formatar_moeda_brl(s.subtotal),
                    }
                    for s in d.servicos
                ]
            )
            st.dataframe(df_srv, width="stretch", hide_index=True)
            rs1, rs2 = st.columns([3.1, 1.5], vertical_alignment="center")
            with rs1:
                op_rem_srv = {
                    f"{s.servico_codigo} — {s.servico_nome} ({s.quantidade}x)": s.id
                    for s in d.servicos
                }
                rot_rem_s = st.selectbox(
                    "Remover serviço",
                    options=list(op_rem_srv.keys()),
                    label_visibility="collapsed",
                    key=f"banc_rem_sel_srv_{d.id}",
                )
            with rs2:
                if st.button(
                    "Remover serviço",
                    type="secondary",
                    icon=":material/delete:",
                    use_container_width=True,
                    key=f"banc_btn_rem_srv_{d.id}",
                ):
                    try:
                        with SessionLocal() as session:
                            os_svc.remover_servico(
                                session, ator, d.id, op_rem_srv[rot_rem_s]
                            )
                        st.rerun(scope="fragment")
                    except ErroDominio as exc:
                        st.error(str(exc))
        else:
            st.caption("Nenhum serviço incluído ainda (mínimo de 1 serviço para concluir a OS).")

        # Seção B: Peças Unitárias (REVENDA)
        rotulo_secao("Peças Aplicadas (Catálogo de Revenda)", icone="settings")
        if d.status == StatusOS.EM_MANUTENCAO.value:
            st.caption(
                ":material/bolt: OS em manutenção: novas peças incluídas abaixo serão baixadas imediatamente do estoque (SAIDA_OS)."
            )
        else:
            st.caption(
                ":material/info: Modo orçamento: as peças abaixo só sairão fisicamente do estoque quando a OS entrar em manutenção."
            )

        busca_peca = st.text_input(
            "Buscar peça ativa (SKU ou nome)",
            placeholder="Digite o SKU ou nome da peça unitária...",
            key=f"banc_busca_peca_{d.id}",
        )
        with SessionLocal() as session:
            opcoes_peca = cat_svc.buscar_produtos_rapido(
                session,
                ator,
                busca=busca_peca,
                tipo_item=TipoItem.REVENDA.value,
                limite=20,
            )

        if opcoes_peca:
            mapa_peca = {
                f"{p.sku} — {p.nome} · Saldo: {p.estoque_atual} {p.unidade} · {formatar_moeda_brl(p.preco_venda)}": p
                for p in opcoes_peca
            }
            p1, p2, p3 = st.columns([2.8, 0.9, 1.4], vertical_alignment="bottom")
            with p1:
                rot_peca = st.selectbox(
                    "Peça",
                    options=list(mapa_peca.keys()),
                    key=f"banc_sel_peca_{d.id}",
                )
            with p2:
                qtd_peca = int(
                    st.number_input(
                        "Qtd.",
                        min_value=1,
                        step=1,
                        value=1,
                        key=f"banc_qtd_peca_{d.id}",
                    )
                )
            with p3:
                if st.button(
                    "Incluir peça",
                    type="secondary",
                    icon=":material/add_circle:",
                    use_container_width=True,
                    key=f"banc_btn_add_peca_{d.id}",
                ):
                    try:
                        peca_sel = mapa_peca[rot_peca]
                        with SessionLocal() as session:
                            os_svc.adicionar_peca(
                                session,
                                ator,
                                d.id,
                                ItemPecaOSWriteDTO(
                                    produto_id=peca_sel.id,
                                    quantidade=qtd_peca,
                                ),
                            )
                        st.rerun(scope="fragment")
                    except (ErroDominio, ValidationError, ValueError) as exc:
                        st.error(_extrair_mensagem_erro(exc))

        if d.pecas:
            df_pecas = pd.DataFrame(
                [
                    {
                        "SKU": p.produto_sku,
                        "Peça": p.produto_nome,
                        "Qtd.": f"{p.quantidade} {p.produto_unidade}",
                        "Preço Unit.": formatar_moeda_brl(p.preco_unitario),
                        "Subtotal": formatar_moeda_brl(p.subtotal),
                        "Estoque": "Baixado" if p.estoque_baixado else "Apenas Orçado",
                    }
                    for p in d.pecas
                ]
            )
            st.dataframe(df_pecas, width="stretch", hide_index=True)
            rp1, rp2 = st.columns([3.1, 1.5], vertical_alignment="center")
            with rp1:
                op_rem_peca = {
                    f"{p.produto_sku} — {p.produto_nome} ({p.quantidade} {p.produto_unidade})": p.id
                    for p in d.pecas
                }
                rot_rem_p = st.selectbox(
                    "Remover peça",
                    options=list(op_rem_peca.keys()),
                    label_visibility="collapsed",
                    key=f"banc_rem_sel_peca_{d.id}",
                )
            with rp2:
                if st.button(
                    "Remover peça",
                    type="secondary",
                    icon=":material/delete:",
                    use_container_width=True,
                    key=f"banc_btn_rem_peca_{d.id}",
                ):
                    try:
                        with SessionLocal() as session:
                            os_svc.remover_peca(
                                session, ator, d.id, op_rem_peca[rot_rem_p]
                            )
                        st.rerun(scope="fragment")
                    except ErroDominio as exc:
                        st.error(str(exc))

        st.markdown(
            f'<div class="hb-context-bar">'
            f'Serviços: <span class="hb-mono">{formatar_moeda_brl(d.valor_servicos)}</span> · '
            f'Peças: <span class="hb-mono">{formatar_moeda_brl(d.valor_pecas)}</span> · '
            f'Total parcial da OS: <span class="hb-mono"><b>{formatar_moeda_brl(d.subtotal_bruto)}</b></span>'
            f"</div>",
            unsafe_allow_html=True,
        )

    with aba_etapa:
        obs_etapa = st.text_input(
            "Observação da mudança de etapa (registrada no histórico de SLA)",
            placeholder="Ex.: Cliente aprovou orçamento via telefone / Bicicleta revisada e testada",
            key=f"banc_obs_etapa_{d.id}",
        )

        if d.status == StatusOS.ABERTA.value:
            st.caption(
                "Próximo passo: enviar o diagnóstico e orçamento para aprovação do cliente (sem baixar estoque ainda)."
            )
            if st.button(
                "Enviar orçamento para aprovação do cliente",
                type="primary",
                icon=":material/send:",
                use_container_width=True,
                key=f"banc_avancar_aprov_{d.id}",
            ):
                try:
                    with SessionLocal() as session:
                        os_svc.enviar_para_aprovacao(
                            session,
                            ator,
                            d.id,
                            TransicaoStatusOSDTO(observacao=obs_etapa),
                        )
                    st.rerun()
                except (ErroDominio, ValidationError, ValueError) as exc:
                    st.error(_extrair_mensagem_erro(exc))

        elif d.status == StatusOS.AGUARDANDO_APROVACAO.value:
            st.caption(
                "Próximo passo: registrar a aprovação do cliente e iniciar a manutenção. "
                "Todas as peças listadas na OS serão validadas e baixadas do estoque imediatamente."
            )
            if st.button(
                "Aprovar orçamento e iniciar manutenção (baixar peças)",
                type="primary",
                icon=":material/play_circle:",
                use_container_width=True,
                key=f"banc_avancar_manut_{d.id}",
            ):
                try:
                    with SessionLocal() as session:
                        os_svc.aprovar_e_iniciar_manutencao(
                            session,
                            ator,
                            d.id,
                            TransicaoStatusOSDTO(observacao=obs_etapa),
                        )
                    st.rerun()
                except (ErroDominio, ValidationError, ValueError) as exc:
                    st.error(_extrair_mensagem_erro(exc))

        elif d.status == StatusOS.EM_MANUTENCAO.value:
            st.caption(
                "Próximo passo: concluir a execução técnica na bancada e liberar a bicicleta para entrega e faturamento no balcão."
            )
            if st.button(
                "Concluir manutenção técnica (Marcar OS como Pronta)",
                type="primary",
                icon=":material/task_alt:",
                use_container_width=True,
                key=f"banc_avancar_pronta_{d.id}",
            ):
                try:
                    with SessionLocal() as session:
                        os_svc.concluir_manutencao(
                            session,
                            ator,
                            d.id,
                            TransicaoStatusOSDTO(observacao=obs_etapa),
                        )
                    st.rerun()
                except (ErroDominio, ValidationError, ValueError) as exc:
                    st.error(_extrair_mensagem_erro(exc))


@st.dialog("Entrega e Faturamento da Ordem de Serviço", width="large")
def modal_entregar_os(ator: Usuario, os_id: uuid.UUID) -> None:
    SessionLocal = get_session_factory()
    os_svc = OrdemServicoService()

    with SessionLocal() as session:
        d = os_svc.detalhar_os(session, ator, os_id)

    pode_desc_especial = tem_permissao(ator, AcaoPermissao.DESCONTO_ESPECIAL)
    teto_perc = Decimal("30.00") if pode_desc_especial else Decimal("10.00")

    st.markdown(
        f'<div class="hb-context-bar">'
        f'OS <span class="hb-mono"><b>{d.codigo}</b></span> · '
        f"Cliente: <b>{d.cliente_nome}</b> · Bike: <b>{d.bicicleta_descricao}</b>"
        f"</div>",
        unsafe_allow_html=True,
    )

    rotulo_secao("Resumo de Serviços e Peças", icone="receipt_long")
    linhas_res = [
        {
            "Tipo": "Serviço",
            "Código/SKU": s.servico_codigo,
            "Descrição": s.servico_nome,
            "Qtd.": str(s.quantidade),
            "Subtotal": formatar_moeda_brl(s.subtotal),
        }
        for s in d.servicos
    ] + [
        {
            "Tipo": "Peça",
            "Código/SKU": p.produto_sku,
            "Descrição": p.produto_nome,
            "Qtd.": f"{p.quantidade} {p.produto_unidade}",
            "Subtotal": formatar_moeda_brl(p.subtotal),
        }
        for p in d.pecas
    ]
    st.dataframe(pd.DataFrame(linhas_res), width="stretch", hide_index=True)

    d1, d2 = st.columns([1.8, 2.2], vertical_alignment="center")
    with d1:
        desc_float = st.number_input(
            f"Desconto comercial em R$ (alçada até {int(teto_perc)}%)",
            min_value=0.0,
            step=1.0,
            format="%.2f",
            value=float(d.desconto),
            key=f"ent_desc_{d.id}",
        )
    desc_dec = Decimal(f"{desc_float:.2f}")
    total_final = max(Decimal("0.00"), d.subtotal_bruto - desc_dec)
    perc_desc = (
        ((desc_dec / d.subtotal_bruto) * Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if d.subtotal_bruto > Decimal("0.00")
        else Decimal("0.00")
    )

    with d2:
        st.markdown(
            f'<div class="hb-context-bar" style="margin:0;">'
            f'Serviços: <span class="hb-mono">{formatar_moeda_brl(d.valor_servicos)}</span> · '
            f'Peças: <span class="hb-mono">{formatar_moeda_brl(d.valor_pecas)}</span><br/>'
            f'Desconto: <span class="hb-mono">{formatar_moeda_brl(desc_dec)} ({perc_desc:.2f}%)</span> · '
            f'Total final: <span class="hb-mono"><b>{formatar_moeda_brl(total_final)}</b></span>'
            f"</div>",
            unsafe_allow_html=True,
        )

    condicao, obs_fin = _render_bloco_pagamento_os(
        valor_total=total_final,
        prefixo_key=f"ent_fin_{d.id}",
    )

    if st.button(
        "Confirmar entrega da bicicleta e faturar OS",
        type="primary",
        icon=":material/task_alt:",
        use_container_width=True,
    ):
        try:
            dto = EntregaOSDTO(
                desconto=desc_dec,
                condicao_pagamento=condicao,
                observacoes_financeiras=obs_fin,
            )
            with SessionLocal() as session:
                entregue = os_svc.entregar_e_faturar_os(session, ator, d.id, dto)
            st.session_state[CHAVE_ULTIMA_OS_ENTREGUE] = str(entregue.id)
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


@st.dialog("Detalhes da Ordem de Serviço e SLA", width="large")
def modal_detalhe_os(ator: Usuario, os_id: uuid.UUID) -> None:
    SessionLocal = get_session_factory()
    with SessionLocal() as session:
        d = OrdemServicoService().detalhar_os(session, ator, os_id)

    pode_ver_custo = tem_permissao(ator, AcaoPermissao.VER_PRECO_CUSTO)

    st.markdown(
        f'<div class="hb-context-bar">'
        f'<span class="hb-mono"><b>{d.codigo}</b></span> · '
        f"Status: <b>{ROTULOS_STATUS_OS.get(d.status, d.status)}</b> · "
        f'Total: <span class="hb-mono"><b>{formatar_moeda_brl(d.valor_total)}</b></span><br/>'
        f"Cliente: <b>{d.cliente_nome}</b> · Bike: <b>{d.bicicleta_descricao}</b>"
        f"</div>",
        unsafe_allow_html=True,
    )

    st.caption(
        f"Aberta por: {d.aberto_por_nome} em {_formatar_data_hora_br(d.criado_em)} · "
        f"Mecânico: {d.mecanico_nome} · "
        f"Tempo estimado: {d.tempo_estimado_total_min} min"
        + (
            f" · Entregue por: {d.entregue_por_nome} em {_formatar_data_hora_br(d.entregue_em)}"
            if d.entregue_em
            else ""
        )
    )

    if pode_ver_custo and d.margem_bruta_os is not None:
        st.markdown(
            f'<div class="hb-context-bar">'
            f'Visão Gerencial — Custo congelado de peças: <span class="hb-mono">{formatar_moeda_brl(d.custo_pecas_congelado)}</span> · '
            f'Margem bruta (Serviços + Peças - Custo Peças): <span class="hb-mono"><b>{formatar_moeda_brl(d.margem_bruta_os)}</b></span>'
            f"</div>",
            unsafe_allow_html=True,
        )

    if d.status == StatusOS.ENTREGUE.value:
        pdf_bytes = gerar_pdf_comprovante_os(d)
        st.download_button(
            label=f"Baixar comprovante PDF ({d.codigo}.pdf)",
            data=pdf_bytes,
            file_name=f"{d.codigo}.pdf",
            mime="application/pdf",
            type="primary",
            icon=":material/picture_as_pdf:",
            use_container_width=True,
            key=f"dl_pdf_os_modal_{d.id}",
        )

    st.markdown(f"**Relato do cliente:** {d.problema_relatado}")
    if d.diagnostico_tecnico:
        st.markdown(f"**Diagnóstico técnico:** {d.diagnostico_tecnico}")
    if d.observacoes:
        st.markdown(f"**Observações:** {d.observacoes}")
    if d.motivo_cancelamento:
        st.warning(f"Motivo do cancelamento/estorno: {d.motivo_cancelamento}")

    if d.servicos:
        rotulo_secao("Serviços Vinculados", icone="handyman")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Código": s.servico_codigo,
                        "Serviço": s.servico_nome,
                        "Tempo Est.": f"{s.tempo_estimado_min or 0} min",
                        "Qtd.": s.quantidade,
                        "Preço Unit.": formatar_moeda_brl(s.preco_unitario),
                        "Subtotal": formatar_moeda_brl(s.subtotal),
                    }
                    for s in d.servicos
                ]
            ),
            width="stretch",
            hide_index=True,
        )

    if d.pecas:
        rotulo_secao("Peças Vinculadas", icone="settings")
        linhas_p = []
        for p in d.pecas:
            lp: dict[str, Any] = {
                "SKU": p.produto_sku,
                "Peça": p.produto_nome,
                "Qtd.": f"{p.quantidade} {p.produto_unidade}",
                "Preço Unit.": formatar_moeda_brl(p.preco_unitario),
                "Subtotal": formatar_moeda_brl(p.subtotal),
                "Estoque": "Baixado" if p.estoque_baixado else "Orçado / Estornado",
            }
            if pode_ver_custo and p.custo_unitario_momento is not None:
                lp["Custo Congelado"] = formatar_moeda_brl(p.custo_unitario_momento)
            linhas_p.append(lp)
        st.dataframe(pd.DataFrame(linhas_p), width="stretch", hide_index=True)

    if d.parcelas:
        rotulo_secao("Títulos Financeiros Vinculados", icone="account_balance_wallet")
        st.dataframe(
            pd.DataFrame(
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
            ),
            width="stretch",
            hide_index=True,
        )

    if d.historico:
        rotulo_secao("Linha do Tempo de Status (SLA)", icone="timeline")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Data/Hora": _formatar_data_hora_br(h.criado_em),
                        "De": ROTULOS_STATUS_OS.get(h.status_anterior, "—")
                        if h.status_anterior
                        else "—",
                        "Para": ROTULOS_STATUS_OS.get(h.status_novo, h.status_novo),
                        "Responsável": h.usuario_nome,
                        "Observação": h.observacao or "—",
                    }
                    for h in d.historico
                ]
            ),
            width="stretch",
            hide_index=True,
        )


@st.dialog("Cancelar / Estornar Ordem de Serviço", width="large")
def modal_cancelar_estornar_os(ator: Usuario, os_resumo: OrdemServicoVisaoDTO) -> None:
    ja_iniciou = os_resumo.status in (
        StatusOS.EM_MANUTENCAO.value,
        StatusOS.PRONTA.value,
        StatusOS.ENTREGUE.value,
    )
    st.markdown(
        f'<div class="hb-context-bar">'
        f'Operação sobre <span class="hb-mono"><b>{os_resumo.codigo}</b></span> · '
        f"<b>{os_resumo.cliente_nome}</b> · {os_resumo.bicicleta_descricao}"
        f"</div>",
        unsafe_allow_html=True,
    )
    if ja_iniciou:
        st.caption(
            "Esta OS já teve entrada em manutenção ou entrega. O estorno devolverá ao estoque "
            "todas as peças baixadas (ESTORNO_OS) e, caso já tenha sido faturada, cancelará/recomporá "
            "automaticamente os títulos financeiros."
        )
    else:
        st.caption(
            "Esta OS ainda está em fase de recepção/orçamento. O cancelamento encerrará a OS sem impacto em estoque ou financeiro."
        )

    motivo = st.text_area(
        "Motivo do cancelamento / estorno *",
        placeholder="Ex.: Cliente recusou orçamento / Cancelamento técnico excepcional",
        height=80,
        key=f"motivo_canc_os_{os_resumo.id}",
    )

    rotulo_btn = (
        "Confirmar estorno integrado da OS"
        if ja_iniciou
        else "Confirmar cancelamento da OS"
    )
    if st.button(
        rotulo_btn,
        type="primary",
        icon=":material/undo:",
        use_container_width=True,
    ):
        try:
            dto = CancelamentoOSDTO(motivo=motivo)
            SessionLocal = get_session_factory()
            with SessionLocal() as session:
                OrdemServicoService().cancelar_ou_estornar_os(
                    session, ator, os_resumo.id, dto
                )
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


# =============================================================================
# TELA PRINCIPAL DA OFICINA
# =============================================================================


def render() -> None:
    _usuario_real, usuario_efetivo = obter_contexto_sessao()
    if not pode_acessar_modulo(usuario_efetivo, ModuloSistema.OFICINA):
        st.error("Acesso não autorizado a este módulo.")
        return

    SessionLocal = get_session_factory()
    os_svc = OrdemServicoService()

    pode_balcao = tem_permissao(usuario_efetivo, AcaoPermissao.ABRIR_E_ENTREGAR_OS)
    pode_bancada = tem_permissao(usuario_efetivo, AcaoPermissao.EXECUTAR_OS_BANCADA)
    pode_estornar = tem_permissao(usuario_efetivo, AcaoPermissao.ESTORNAR_OPERACAO)

    if pode_balcao:
        col_hdr, col_nova = st.columns([7.0, 3.0], vertical_alignment="center")
        with col_hdr:
            cabecalho_pagina(
                "Oficina — Ordens de Serviço",
                "Recepção de bicicletas, diagnóstico de bancada, controle de peças/serviços, SLA e faturamento.",
                icone="handyman",
            )
        with col_nova:
            if st.button(
                "Nova Ordem de Serviço",
                type="primary",
                icon=":material/build:",
                use_container_width=True,
            ):
                modal_nova_os(usuario_efetivo)
    else:
        cabecalho_pagina(
            "Oficina — Ordens de Serviço",
            "Recepção de bicicletas, diagnóstico de bancada, controle de peças/serviços, SLA e faturamento.",
            icone="handyman",
        )

    # Faixa de download imediato quando uma OS acabou de ser entregue e faturada
    id_recem_str = st.session_state.get(CHAVE_ULTIMA_OS_ENTREGUE)
    if id_recem_str:
        try:
            with SessionLocal() as session:
                det_recem = os_svc.detalhar_os(
                    session, usuario_efetivo, uuid.UUID(str(id_recem_str))
                )
            if det_recem.status == StatusOS.ENTREGUE.value:
                b_msg, b_pdf, b_fechar = st.columns(
                    [5.4, 2.8, 1.4], vertical_alignment="center"
                )
                with b_msg:
                    st.markdown(
                        f'<div class="hb-context-bar">'
                        f'OS <span class="hb-mono"><b>{det_recem.codigo}</b></span> entregue e faturada · '
                        f"Cliente: <b>{det_recem.cliente_nome}</b> · "
                        f'Total: <span class="hb-mono">{formatar_moeda_brl(det_recem.valor_total)}</span>'
                        f"</div>",
                        unsafe_allow_html=True,
                    )
                with b_pdf:
                    st.download_button(
                        label=f"Baixar PDF ({det_recem.codigo})",
                        data=gerar_pdf_comprovante_os(det_recem),
                        file_name=f"{det_recem.codigo}.pdf",
                        mime="application/pdf",
                        type="primary",
                        icon=":material/picture_as_pdf:",
                        use_container_width=True,
                        key="btn_dl_os_recem_entregue",
                    )
                with b_fechar:
                    if st.button(
                        "Ocultar",
                        type="secondary",
                        icon=":material/close:",
                        use_container_width=True,
                        key="btn_fechar_aviso_os_recem",
                    ):
                        st.session_state.pop(CHAVE_ULTIMA_OS_ENTREGUE, None)
                        st.rerun()
        except Exception:
            st.session_state.pop(CHAVE_ULTIMA_OS_ENTREGUE, None)

    with SessionLocal() as session:
        resumo = os_svc.obter_resumo(session, usuario_efetivo)
        mecanicos_filtro = os_svc.listar_mecanicos_elegiveis(session, usuario_efetivo)

    sub_entregues = (
        f"Receita mês: {formatar_moeda_brl(resumo.receita_entregues_mes)}"
        if pode_balcao
        else "Concluídas e entregues"
    )
    faixa_indicadores(
        [
            (
                "Fila / Orçamento",
                str(resumo.aguardando_fila),
                "Abertas + Aguard. aprovação",
                "pending_actions",
            ),
            (
                "Em Manutenção",
                str(resumo.em_manutencao),
                "Peças baixadas na bancada",
                "build_circle",
            ),
            (
                "Prontas p/ Retirada",
                str(resumo.prontas_retirada),
                "Aguardando entrega no balcão",
                "task_alt",
            ),
            (
                "Entregues (Mês)",
                str(resumo.entregues_mes),
                sub_entregues,
                "verified",
            ),
        ]
    )

    dt_ini: Optional[date] = None
    dt_fim: Optional[date] = None

    with st.container(border=True):
        f1, f2, f3, f4 = st.columns(
            [2.8, 2.1, 2.0, 1.5], vertical_alignment="bottom"
        )
        with f1:
            busca = st.text_input(
                "Buscar OS",
                placeholder="Código OS-..., cliente, CPF/CNPJ ou marca/modelo/série da bike...",
                key="os_filtro_busca",
            )
        with f2:
            mapa_status: dict[str, tuple[Optional[str], bool]] = {
                "Fila ativa (Abertas → Prontas)": (None, True),
                "Todos os status": (None, False),
                "Abertas (Recepção)": (StatusOS.ABERTA.value, False),
                "Aguardando Aprovação": (StatusOS.AGUARDANDO_APROVACAO.value, False),
                "Em Manutenção": (StatusOS.EM_MANUTENCAO.value, False),
                "Prontas p/ Retirada": (StatusOS.PRONTA.value, False),
                "Entregues / Faturadas": (StatusOS.ENTREGUE.value, False),
                "Canceladas / Estornadas": (StatusOS.CANCELADA.value, False),
            }
            rot_st = st.selectbox(
                "Etapa / Status",
                options=list(mapa_status.keys()),
                key="os_filtro_status",
            )
            status_escolhido, apenas_ativas_bancada = mapa_status[rot_st]
        with f3:
            mapa_mec_filtro: dict[str, Optional[uuid.UUID]] = {
                "Todos os mecânicos": None
            }
            for m in mecanicos_filtro:
                mapa_mec_filtro[m.nome] = m.id
            rot_mec_f = st.selectbox(
                "Mecânico",
                options=list(mapa_mec_filtro.keys()),
                key="os_filtro_mec",
            )
            mecanico_filtro_id = mapa_mec_filtro[rot_mec_f]
        with f4:
            filtrar_periodo = st.checkbox(
                "Filtrar datas",
                value=False,
                key="os_chk_periodo",
            )

        if filtrar_periodo:
            d1, d2, _ = st.columns([1.8, 1.8, 4.4], vertical_alignment="bottom")
            with d1:
                dt_ini = st.date_input(
                    "Entrada inicial",
                    value=date.today() - timedelta(days=30),
                    format="DD/MM/YYYY",
                    key="os_dt_ini",
                )
            with d2:
                dt_fim = st.date_input(
                    "Entrada final",
                    value=date.today(),
                    format="DD/MM/YYYY",
                    key="os_dt_fim",
                )

    assinatura = (
        f"{busca}|{status_escolhido}|{apenas_ativas_bancada}|"
        f"{mecanico_filtro_id}|{filtrar_periodo}|{dt_ini}|{dt_fim}"
    )
    pagina_atual = obter_pagina_atual("os_pag_lista", assinatura)

    try:
        with SessionLocal() as session:
            pag = os_svc.listar_os_paginado(
                session,
                usuario_efetivo,
                busca=busca,
                status=status_escolhido,
                apenas_ativas_bancada=apenas_ativas_bancada,
                mecanico_id=mecanico_filtro_id,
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
            "Nenhuma Ordem de Serviço encontrada para este filtro",
            "Altere o filtro de etapa acima ou clique em 'Nova Ordem de Serviço' na recepção.",
            icone="handyman",
        )
        return

    df_os = pd.DataFrame(
        [
            {
                "Código": o.codigo,
                "Entrada": _formatar_data_hora_br(o.criado_em),
                "Cliente": o.cliente_nome,
                "Bicicleta": o.bicicleta_descricao,
                "Mecânico": o.mecanico_nome,
                "Itens": f"{o.qtd_servicos} srv · {o.qtd_pecas} pç",
                "Total": formatar_moeda_brl(o.valor_total),
                "Status": ROTULOS_STATUS_OS.get(o.status, o.status),
            }
            for o in pag.itens
        ]
    )

    idx_sel = render_tabela_selecionavel(
        df_os,
        key=f"tbl_os_{pag.pagina}",
        instrucao="Selecione uma Ordem de Serviço para operar a bancada, registrar entrega, consultar SLA ou emitir PDF.",
    )

    if idx_sel is not None:
        o_sel = pag.itens[idx_sel]
        st.markdown(
            f'<div class="hb-context-bar">'
            f'Selecionada: <span class="hb-mono"><b>{o_sel.codigo}</b></span> · '
            f"<b>{o_sel.cliente_nome}</b> ({o_sel.bicicleta_descricao}) · "
            f'<span class="hb-mono">{formatar_moeda_brl(o_sel.valor_total)}</span> · '
            f"{ROTULOS_STATUS_OS.get(o_sel.status, o_sel.status)}"
            f"</div>",
            unsafe_allow_html=True,
        )

        # Barra de ações contextuais adaptada ao status da OS e ao perfil logado
        if o_sel.status in (
            StatusOS.ABERTA.value,
            StatusOS.AGUARDANDO_APROVACAO.value,
            StatusOS.EM_MANUTENCAO.value,
        ):
            b1, b2, b3, _esp = st.columns([2.8, 2.3, 2.2, 2.7])
            with b1:
                if pode_bancada:
                    if st.button(
                        "Operar bancada / Orçamento",
                        type="primary",
                        icon=":material/handyman:",
                        use_container_width=True,
                        key="ctx_os_bancada",
                    ):
                        modal_bancada_os(usuario_efetivo, o_sel.id)
                elif (
                    pode_balcao
                    and o_sel.status == StatusOS.AGUARDANDO_APROVACAO.value
                ):
                    if st.button(
                        "Aprovar orçamento (Iniciar)",
                        type="primary",
                        icon=":material/play_circle:",
                        use_container_width=True,
                        key="ctx_os_aprovar_balcao",
                    ):
                        try:
                            with SessionLocal() as session:
                                os_svc.aprovar_e_iniciar_manutencao(
                                    session,
                                    usuario_efetivo,
                                    o_sel.id,
                                    TransicaoStatusOSDTO(
                                        observacao="Aprovação do cliente registrada pela recepção"
                                    ),
                                )
                            st.rerun()
                        except ErroDominio as exc:
                            st.error(str(exc))
            with b2:
                if st.button(
                    "Detalhar OS e SLA",
                    type="secondary",
                    icon=":material/timeline:",
                    use_container_width=True,
                    key="ctx_os_det_andamento",
                ):
                    modal_detalhe_os(usuario_efetivo, o_sel.id)
            with b3:
                pode_canc_etapa = (
                    o_sel.status
                    in (StatusOS.ABERTA.value, StatusOS.AGUARDANDO_APROVACAO.value)
                    and (pode_balcao or pode_bancada)
                ) or (
                    o_sel.status == StatusOS.EM_MANUTENCAO.value and pode_estornar
                )
                if pode_canc_etapa:
                    rot_canc = (
                        "Estornar manutenção"
                        if o_sel.status == StatusOS.EM_MANUTENCAO.value
                        else "Cancelar OS"
                    )
                    if st.button(
                        rot_canc,
                        type="secondary",
                        icon=":material/undo:",
                        use_container_width=True,
                        key="ctx_os_canc_andamento",
                    ):
                        modal_cancelar_estornar_os(usuario_efetivo, o_sel)

        elif o_sel.status == StatusOS.PRONTA.value:
            b1, b2, b3, _esp = st.columns([2.8, 2.2, 2.0, 3.0])
            with b1:
                if pode_balcao:
                    if st.button(
                        "Registrar entrega e faturar",
                        type="primary",
                        icon=":material/task_alt:",
                        use_container_width=True,
                        key="ctx_os_entregar",
                    ):
                        modal_entregar_os(usuario_efetivo, o_sel.id)
                else:
                    st.caption(":material/schedule: Aguardando entrega financeira pelo Balcão.")
            with b2:
                if st.button(
                    "Detalhar OS e SLA",
                    type="secondary",
                    icon=":material/timeline:",
                    use_container_width=True,
                    key="ctx_os_det_pronta",
                ):
                    modal_detalhe_os(usuario_efetivo, o_sel.id)
            with b3:
                if pode_estornar:
                    if st.button(
                        "Estornar OS",
                        type="secondary",
                        icon=":material/undo:",
                        use_container_width=True,
                        key="ctx_os_est_pronta",
                    ):
                        modal_cancelar_estornar_os(usuario_efetivo, o_sel)

        elif o_sel.status == StatusOS.ENTREGUE.value:
            with SessionLocal() as session:
                det_pdf = os_svc.detalhar_os(session, usuario_efetivo, o_sel.id)
            pdf_bytes_os = gerar_pdf_comprovante_os(det_pdf)

            b1, b2, b3, _esp = st.columns([2.4, 2.5, 2.0, 3.1])
            with b1:
                st.download_button(
                    label="Baixar comprovante PDF",
                    data=pdf_bytes_os,
                    file_name=f"{o_sel.codigo}.pdf",
                    mime="application/pdf",
                    type="primary",
                    icon=":material/picture_as_pdf:",
                    use_container_width=True,
                    key=f"ctx_os_pdf_{o_sel.id}",
                )
            with b2:
                if st.button(
                    "Detalhar OS, SLA e parcelas",
                    type="secondary",
                    icon=":material/timeline:",
                    use_container_width=True,
                    key="ctx_os_det_entregue",
                ):
                    modal_detalhe_os(usuario_efetivo, o_sel.id)
            with b3:
                if pode_estornar:
                    if st.button(
                        "Estornar OS",
                        type="secondary",
                        icon=":material/undo:",
                        use_container_width=True,
                        key="ctx_os_est_entregue",
                    ):
                        modal_cancelar_estornar_os(usuario_efetivo, o_sel)

        else:
            b1, _esp = st.columns([2.6, 7.4])
            with b1:
                if st.button(
                    "Detalhar histórico e SLA",
                    type="secondary",
                    icon=":material/timeline:",
                    use_container_width=True,
                    key="ctx_os_det_canc",
                ):
                    modal_detalhe_os(usuario_efetivo, o_sel.id)

    render_controles_paginacao(
        chave_estado="os_pag_lista",
        pagina_atual=pag.pagina,
        total_registros=pag.total,
        tamanho_pagina=pag.tamanho_pagina,
        inicio=pag.inicio_intervalo,
        fim=pag.fim_intervalo,
    )


if "_hb_usuario_real_atual" in st.session_state:
    render()
