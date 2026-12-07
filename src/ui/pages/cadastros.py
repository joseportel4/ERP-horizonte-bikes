from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Optional

import pandas as pd
import streamlit as st
from pydantic import ValidationError

from src.config.database import get_session_factory
from src.models.base import TipoItem
from src.models.cadastros import (
    BicicletaCliente,
    CategoriaProduto,
    Cliente,
    Fornecedor,
    Servico,
    Usuario,
)
from src.schemas.cadastros import (
    UNIDADES_VALIDAS,
    BicicletaWriteDTO,
    CategoriaProdutoWriteDTO,
    ClienteWriteDTO,
    FornecedorWriteDTO,
    ProdutoVisaoDTO,
    ProdutoWriteDTO,
    ServicoWriteDTO,
)
from src.services.catalogo_service import CatalogoService
from src.services.cliente_service import ClienteService
from src.services.exceptions import ErroDominio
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
from src.ui.theme import cabecalho_pagina, estado_vazio, rotulo_secao
from src.utils.formatadores import formatar_moeda_brl

TAMANHO_PAGINA = 20


def _extrair_mensagem_erro(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        erros = exc.errors()
        if erros:
            msg = str(erros[0].get("msg", "Dados inválidos."))
            return msg.replace("Value error, ", "")
    return str(exc)


# =============================================================================
# MODAIS (st.dialog) — CLIENTES E BICICLETAS
# =============================================================================


@st.dialog("Cadastro de Cliente", width="large")
def modal_cliente(ator: Usuario, cliente_atual: Optional[Cliente] = None) -> None:
    edicao = cliente_atual is not None
    c1, c2 = st.columns([2, 1])
    with c1:
        nome = st.text_input(
            "Nome completo / Razão social *",
            value=cliente_atual.nome if edicao and cliente_atual else "",
        )
    with c2:
        cpf_cnpj = st.text_input(
            "CPF ou CNPJ (opcional)",
            value=(cliente_atual.cpf_cnpj or "") if edicao and cliente_atual else "",
            placeholder="000.000.000-00",
        )

    c3, c4 = st.columns(2)
    with c3:
        telefone = st.text_input(
            "Telefone",
            value=(cliente_atual.telefone or "") if edicao and cliente_atual else "",
            placeholder="(87) 99999-9999",
        )
    with c4:
        email = st.text_input(
            "E-mail",
            value=(cliente_atual.email or "") if edicao and cliente_atual else "",
        )

    endereco = st.text_input(
        "Endereço",
        value=(cliente_atual.endereco or "") if edicao and cliente_atual else "",
    )
    observacoes = st.text_area(
        "Observações",
        value=(cliente_atual.observacoes or "") if edicao and cliente_atual else "",
        height=72,
    )

    if st.button(
        "Salvar alterações" if edicao else "Cadastrar cliente",
        type="primary",
        icon=":material/save:" if edicao else ":material/person_add:",
        use_container_width=True,
    ):
        try:
            dto = ClienteWriteDTO(
                nome=nome,
                cpf_cnpj=cpf_cnpj,
                telefone=telefone,
                email=email,
                endereco=endereco,
                observacoes=observacoes,
            )
            SessionLocal = get_session_factory()
            svc = ClienteService()
            with SessionLocal() as session:
                if edicao and cliente_atual is not None:
                    svc.atualizar_cliente(session, ator, cliente_atual.id, dto)
                else:
                    svc.criar_cliente(session, ator, dto)
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


@st.dialog("Cadastro de Bicicleta", width="large")
def modal_bicicleta(
    ator: Usuario,
    cliente_fixo: Optional[Cliente] = None,
    bike_atual: Optional[BicicletaCliente] = None,
) -> None:
    edicao = bike_atual is not None
    SessionLocal = get_session_factory()
    svc = ClienteService()

    cliente_id_escolhido: Optional[uuid.UUID] = None

    if cliente_fixo is not None:
        st.markdown(
            f'<div class="hb-context-bar">'
            f"Proprietário vinculado: <b>{cliente_fixo.nome}</b> · "
            f'<span class="hb-mono">{cliente_fixo.cpf_cnpj or "Sem doc."}</span>'
            f"</div>",
            unsafe_allow_html=True,
        )
        cliente_id_escolhido = cliente_fixo.id
    else:
        termo_cli = st.text_input(
            "Pesquisar proprietário (nome, CPF/CNPJ ou telefone)",
            placeholder="Digite para filtrar clientes ativos (exibe até 20 resultados)...",
            key="busca_modal_bike_cli",
        )
        with SessionLocal() as session:
            opcoes_cli = svc.buscar_clientes_rapido(
                session, ator, busca=termo_cli, limite=20
            )

        if not opcoes_cli:
            st.warning(
                "Nenhum cliente ativo encontrado para o termo informado. "
                "Ajuste a pesquisa ou cadastre o cliente primeiro."
            )
            return

        mapa_cli = {
            f"{c.nome} ({c.cpf_cnpj or 'Sem doc.'})": c.id for c in opcoes_cli
        }
        chave_cli = st.selectbox(
            "Selecionar proprietário *", options=list(mapa_cli.keys())
        )
        cliente_id_escolhido = mapa_cli[chave_cli]

    c1, c2 = st.columns(2)
    with c1:
        marca = st.text_input(
            "Marca *",
            value=bike_atual.marca if edicao and bike_atual else "",
            placeholder="Ex.: Sense, Caloi, Specialized",
        )
    with c2:
        modelo = st.text_input(
            "Modelo *",
            value=bike_atual.modelo if edicao and bike_atual else "",
            placeholder="Ex.: Impact Pro",
        )

    c3, c4, c5 = st.columns(3)
    with c3:
        aro = st.text_input(
            "Aro",
            value=(bike_atual.aro or "") if edicao and bike_atual else "",
            placeholder="Ex.: 29, 700c, 26",
        )
    with c4:
        cor = st.text_input(
            "Cor predominante",
            value=(bike_atual.cor or "") if edicao and bike_atual else "",
        )
    with c5:
        numero_serie = st.text_input(
            "Nº de série / Quadro",
            value=(bike_atual.numero_serie or "") if edicao and bike_atual else "",
        )

    observacoes = st.text_area(
        "Observações técnicas",
        value=(bike_atual.observacoes or "") if edicao and bike_atual else "",
        height=72,
    )

    if st.button(
        "Salvar bicicleta" if edicao else "Vincular bicicleta",
        type="primary",
        icon=":material/save:" if edicao else ":material/pedal_bike:",
        use_container_width=True,
    ):
        try:
            dto = BicicletaWriteDTO(
                cliente_id=cliente_id_escolhido,
                marca=marca,
                modelo=modelo,
                aro=aro,
                cor=cor,
                numero_serie=numero_serie,
                observacoes=observacoes,
            )
            with SessionLocal() as session:
                if edicao and bike_atual is not None:
                    svc.atualizar_bicicleta(session, ator, bike_atual.id, dto)
                else:
                    svc.criar_bicicleta(session, ator, dto)
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


# =============================================================================
# MODAIS (st.dialog) — CATEGORIAS, PRODUTOS E SERVIÇOS
# =============================================================================


@st.dialog("Categorias de Produto", width="large")
def modal_categorias(ator: Usuario, categorias: list[CategoriaProduto]) -> None:
    rotulo_secao("Nova categoria", icone="category")
    c_nome, c_desc, c_btn = st.columns([2, 3, 1.5], vertical_alignment="bottom")
    with c_nome:
        novo_nome = st.text_input("Nome *", key="cat_novo_nome")
    with c_desc:
        nova_desc = st.text_input("Descrição", key="cat_nova_desc")
    with c_btn:
        criar = st.button(
            "Adicionar",
            type="primary",
            icon=":material/add_circle:",
            use_container_width=True,
        )

    if criar:
        try:
            dto = CategoriaProdutoWriteDTO(nome=novo_nome, descricao=nova_desc)
            SessionLocal = get_session_factory()
            with SessionLocal() as session:
                CatalogoService().criar_categoria(session, ator, dto)
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))

    if categorias:
        rotulo_secao("Categorias cadastradas", icone="list_alt")
        df_cat = pd.DataFrame(
            [
                {
                    "Categoria": c.nome,
                    "Descrição": c.descricao or "—",
                    "Status": "Ativa" if c.ativo else "Inativa",
                }
                for c in categorias
            ]
        )
        idx_cat = render_tabela_selecionavel(
            df_cat,
            key="tbl_modal_categorias",
            instrucao="Selecione uma categoria da lista para ativar ou inativar.",
        )
        if idx_cat is not None:
            alvo = categorias[idx_cat]
            c_info, c_acao = st.columns([3.5, 1.5], vertical_alignment="center")
            with c_info:
                st.markdown(
                    f'<div class="hb-context-bar">Selecionada: <b>{alvo.nome}</b></div>',
                    unsafe_allow_html=True,
                )
            with c_acao:
                txt_btn = "Inativar" if alvo.ativo else "Reativar"
                ico_btn = (
                    ":material/block:" if alvo.ativo else ":material/check_circle:"
                )
                if st.button(
                    txt_btn,
                    type="secondary",
                    icon=ico_btn,
                    use_container_width=True,
                ):
                    try:
                        SessionLocal = get_session_factory()
                        with SessionLocal() as session:
                            CatalogoService().alterar_status_categoria(
                                session, ator, alvo.id, not alvo.ativo
                            )
                        st.rerun()
                    except ErroDominio as exc:
                        st.error(str(exc))


@st.dialog("Item de Catálogo (Produto / Insumo)", width="large")
def modal_produto(
    ator: Usuario,
    categorias_ativas: list[CategoriaProduto],
    produto_atual: Optional[ProdutoVisaoDTO] = None,
) -> None:
    if not categorias_ativas:
        st.warning("Nenhuma categoria ativa encontrada. Cadastre uma categoria primeiro.")
        return

    edicao = produto_atual is not None
    mapa_cat = {c.nome: c.id for c in categorias_ativas}
    nomes_cat = list(mapa_cat.keys())
    idx_cat = 0
    if edicao and produto_atual:
        if produto_atual.categoria_nome in mapa_cat:
            idx_cat = nomes_cat.index(produto_atual.categoria_nome)

    c1, c2, c3 = st.columns([1.4, 1.6, 2])
    with c1:
        sku = st.text_input(
            "SKU *",
            value=produto_atual.sku if edicao and produto_atual else "",
            placeholder="Ex.: PNEU-29-001",
        )
    with c2:
        opcoes_tipo = [TipoItem.REVENDA.value, TipoItem.INSUMO_OFICINA.value]
        idx_tipo = (
            opcoes_tipo.index(produto_atual.tipo_item)
            if edicao and produto_atual
            else 0
        )
        tipo_escolhido = st.selectbox(
            "Natureza do item *", options=opcoes_tipo, index=idx_tipo
        )
    with c3:
        cat_nome = st.selectbox("Categoria *", options=nomes_cat, index=idx_cat)

    nome = st.text_input(
        "Nome do produto / insumo *",
        value=produto_atual.nome if edicao and produto_atual else "",
    )

    c4, c5, c6, c7 = st.columns([1.1, 1.5, 1.3, 2.1])
    with c4:
        op_un = list(UNIDADES_VALIDAS)
        idx_un = (
            op_un.index(produto_atual.unidade)
            if edicao and produto_atual and produto_atual.unidade in op_un
            else 0
        )
        unidade = st.selectbox("Unidade *", options=op_un, index=idx_un)
    with c5:
        eh_insumo = tipo_escolhido == TipoItem.INSUMO_OFICINA.value
        valor_inicial_preco = (
            float(produto_atual.preco_venda)
            if edicao and produto_atual and produto_atual.preco_venda is not None
            else 0.0
        )
        preco_num = st.number_input(
            "Preço de venda (R$)",
            min_value=0.0,
            step=1.0,
            format="%.2f",
            value=0.0 if eh_insumo else valor_inicial_preco,
            disabled=eh_insumo,
            help="Insumos de oficina são de uso interno e não possuem preço de venda.",
        )
    with c6:
        estoque_minimo = st.number_input(
            "Estoque mínimo",
            min_value=0,
            step=1,
            value=int(produto_atual.estoque_minimo) if edicao and produto_atual else 0,
        )
    with c7:
        localizacao = st.text_input(
            "Localização física",
            value=(produto_atual.localizacao or "") if edicao and produto_atual else "",
            placeholder="Ex.: Corredor A - Prat. 2",
        )

    descricao = st.text_area(
        "Descrição técnica",
        value=(produto_atual.descricao or "") if edicao and produto_atual else "",
        height=68,
    )

    st.caption(
        ":material/info: Saldo atual e custo médio são controlados exclusivamente pelos módulos de Compras e Estoque."
    )

    if st.button(
        "Salvar alterações" if edicao else "Cadastrar item",
        type="primary",
        icon=":material/save:" if edicao else ":material/add_box:",
        use_container_width=True,
    ):
        try:
            preco_decimal = None if eh_insumo else Decimal(f"{preco_num:.2f}")
            dto = ProdutoWriteDTO(
                categoria_id=mapa_cat[cat_nome],
                sku=sku,
                nome=nome,
                descricao=descricao,
                tipo_item=TipoItem(tipo_escolhido),
                unidade=unidade,
                preco_venda=preco_decimal,
                estoque_minimo=int(estoque_minimo),
                localizacao=localizacao,
            )
            SessionLocal = get_session_factory()
            svc = CatalogoService()
            with SessionLocal() as session:
                if edicao and produto_atual is not None:
                    svc.atualizar_produto(session, ator, produto_atual.id, dto)
                else:
                    svc.criar_produto(session, ator, dto)
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


@st.dialog("Cadastro de Serviço (Mão de Obra)", width="large")
def modal_servico(ator: Usuario, servico_atual: Optional[Servico] = None) -> None:
    edicao = servico_atual is not None
    c1, c2 = st.columns([1.3, 2.7])
    with c1:
        codigo = st.text_input(
            "Código *",
            value=servico_atual.codigo if edicao and servico_atual else "",
            placeholder="SRV-REV-010",
        )
    with c2:
        nome = st.text_input(
            "Nome do serviço *",
            value=servico_atual.nome if edicao and servico_atual else "",
        )

    c3, c4 = st.columns(2)
    with c3:
        preco_num = st.number_input(
            "Preço base da mão de obra (R$) *",
            min_value=0.0,
            step=5.0,
            format="%.2f",
            value=float(servico_atual.preco_base) if edicao and servico_atual else 50.0,
        )
    with c4:
        tempo_est = st.number_input(
            "Tempo estimado (minutos)",
            min_value=0,
            step=5,
            value=(
                int(servico_atual.tempo_estimado_min)
                if edicao and servico_atual and servico_atual.tempo_estimado_min
                else 30
            ),
            help="Informe 0 caso não deseje definir tempo estimado.",
        )

    descricao = st.text_area(
        "Escopo do serviço (inclui insumos básicos de bancada)",
        value=(servico_atual.descricao or "") if edicao and servico_atual else "",
        height=72,
    )

    if st.button(
        "Salvar serviço" if edicao else "Cadastrar serviço",
        type="primary",
        icon=":material/save:" if edicao else ":material/handyman:",
        use_container_width=True,
    ):
        try:
            dto = ServicoWriteDTO(
                codigo=codigo,
                nome=nome,
                descricao=descricao,
                preco_base=Decimal(f"{preco_num:.2f}"),
                tempo_estimado_min=int(tempo_est) if int(tempo_est) > 0 else None,
            )
            SessionLocal = get_session_factory()
            svc = CatalogoService()
            with SessionLocal() as session:
                if edicao and servico_atual is not None:
                    svc.atualizar_servico(session, ator, servico_atual.id, dto)
                else:
                    svc.criar_servico(session, ator, dto)
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


# =============================================================================
# MODAL (st.dialog) — FORNECEDORES
# =============================================================================


@st.dialog("Cadastro de Fornecedor", width="large")
def modal_fornecedor(
    ator: Usuario, fornecedor_atual: Optional[Fornecedor] = None
) -> None:
    edicao = fornecedor_atual is not None
    c1, c2 = st.columns([2, 1.3])
    with c1:
        razao_social = st.text_input(
            "Razão social *",
            value=fornecedor_atual.razao_social if edicao and fornecedor_atual else "",
        )
    with c2:
        cnpj_cpf = st.text_input(
            "CNPJ ou CPF *",
            value=fornecedor_atual.cnpj_cpf if edicao and fornecedor_atual else "",
            placeholder="00.000.000/0000-00",
        )

    c3, c4 = st.columns(2)
    with c3:
        nome_fantasia = st.text_input(
            "Nome fantasia",
            value=(fornecedor_atual.nome_fantasia or "")
            if edicao and fornecedor_atual
            else "",
        )
    with c4:
        contato_nome = st.text_input(
            "Pessoa de contato",
            value=(fornecedor_atual.contato_nome or "")
            if edicao and fornecedor_atual
            else "",
        )

    c5, c6 = st.columns(2)
    with c5:
        telefone = st.text_input(
            "Telefone",
            value=(fornecedor_atual.telefone or "")
            if edicao and fornecedor_atual
            else "",
        )
    with c6:
        email = st.text_input(
            "E-mail comercial",
            value=(fornecedor_atual.email or "") if edicao and fornecedor_atual else "",
        )

    observacoes = st.text_area(
        "Observações comerciais / Prazo",
        value=(fornecedor_atual.observacoes or "")
        if edicao and fornecedor_atual
        else "",
        height=68,
    )

    if st.button(
        "Salvar fornecedor" if edicao else "Cadastrar fornecedor",
        type="primary",
        icon=":material/save:" if edicao else ":material/domain_add:",
        use_container_width=True,
    ):
        try:
            dto = FornecedorWriteDTO(
                razao_social=razao_social,
                nome_fantasia=nome_fantasia,
                cnpj_cpf=cnpj_cpf,
                contato_nome=contato_nome,
                telefone=telefone,
                email=email,
                observacoes=observacoes,
            )
            SessionLocal = get_session_factory()
            svc = FornecedorService()
            with SessionLocal() as session:
                if edicao and fornecedor_atual is not None:
                    svc.atualizar_fornecedor(session, ator, fornecedor_atual.id, dto)
                else:
                    svc.criar_fornecedor(session, ator, dto)
            st.rerun()
        except (ErroDominio, ValidationError, ValueError) as exc:
            st.error(_extrair_mensagem_erro(exc))


# =============================================================================
# SEÇÕES DE CADA ABA (OPÇÃO A: SELEÇÃO DIRETA DE LINHA + PAGINAÇÃO SQL)
# =============================================================================


def render_aba_clientes_bikes(ator: Usuario) -> None:
    pode_gerenciar_cli = tem_permissao(ator, AcaoPermissao.GERENCIAR_CLIENTES_BIKES)
    pode_cadastrar_bike = tem_permissao(ator, AcaoPermissao.CADASTRAR_BIKE_OFICINA)

    with st.container(border=True):
        c_busca, c_status, c_btn_cli, c_btn_bike = st.columns(
            [3.5, 1.4, 1.6, 1.6], vertical_alignment="center"
        )
        with c_busca:
            busca = st.text_input(
                "Buscar cliente",
                placeholder="Nome, CPF/CNPJ ou telefone...",
                key="busca_clientes",
                label_visibility="collapsed",
            )
        with c_status:
            exibir_inativos = st.checkbox(
                "Incluir inativos", value=False, key="inativos_cli"
            )

        chave_pag = "pag_clientes"
        pagina = obter_pagina_atual(chave_pag, f"{busca}|{exibir_inativos}")

        SessionLocal = get_session_factory()
        svc = ClienteService()
        with SessionLocal() as session:
            res = svc.listar_clientes_paginado(
                session,
                ator,
                busca=busca,
                apenas_ativos=not exibir_inativos,
                pagina=pagina,
                tamanho_pagina=TAMANHO_PAGINA,
            )
            existe_algum_ativo = (
                len(svc.buscar_clientes_rapido(session, ator, limite=1)) > 0
            )

        with c_btn_cli:
            if pode_gerenciar_cli:
                if st.button(
                    "Novo cliente",
                    type="primary",
                    icon=":material/person_add:",
                    use_container_width=True,
                ):
                    modal_cliente(ator)
        with c_btn_bike:
            if pode_cadastrar_bike:
                if st.button(
                    "Nova bicicleta",
                    type="secondary" if pode_gerenciar_cli else "primary",
                    icon=":material/pedal_bike:",
                    use_container_width=True,
                    disabled=not existe_algum_ativo,
                ):
                    modal_bicicleta(ator)

    if not res.itens:
        estado_vazio(
            "Nenhum cliente encontrado",
            "Ajuste os filtros de busca ou cadastre o primeiro cliente.",
            icone="group_off",
        )
        return

    df_cli = pd.DataFrame(
        [
            {
                "Nome": c.nome,
                "CPF / CNPJ": c.cpf_cnpj or "—",
                "Telefone": c.telefone or "—",
                "E-mail": c.email or "—",
                "Bikes Ativas": sum(1 for b in c.bicicletas if b.ativo),
                "Status": "Ativo" if c.ativo else "Inativo",
            }
            for c in res.itens
        ]
    )
    idx_cli = render_tabela_selecionavel(
        df_cli,
        key=f"tbl_clientes_p{res.pagina}",
        instrucao="Selecione um cliente da tabela para ver suas bicicletas, editar ou alterar status.",
    )
    render_controles_paginacao(
        chave_estado=chave_pag,
        pagina_atual=res.pagina,
        total_registros=res.total,
        tamanho_pagina=res.tamanho_pagina,
        inicio=res.inicio_intervalo,
        fim=res.fim_intervalo,
    )

    if idx_cli is None:
        return

    cliente_foco = res.itens[idx_cli]
    rotulo_secao("Cliente selecionado e frota de bicicletas", icone="directions_bike")
    st.markdown(
        f'<div class="hb-context-bar">'
        f"Cliente em foco: <b>{cliente_foco.nome}</b> · "
        f'<span class="hb-mono">{cliente_foco.cpf_cnpj or "Sem doc."}</span> · '
        f"Telefone: <b>{cliente_foco.telefone or '—'}</b> · "
        f"Status: <b>{'Ativo' if cliente_foco.ativo else 'Inativo'}</b>"
        f"</div>",
        unsafe_allow_html=True,
    )

    c_edit_cli, c_toggle_cli, c_add_bike, _esp_cli = st.columns([1.8, 1.8, 2.2, 4.2])
    with c_edit_cli:
        if pode_gerenciar_cli:
            if st.button(
                "Editar cliente",
                type="secondary",
                icon=":material/edit:",
                use_container_width=True,
            ):
                modal_cliente(ator, cliente_foco)
    with c_toggle_cli:
        if pode_gerenciar_cli:
            txt_st = "Inativar" if cliente_foco.ativo else "Reativar"
            ico_st = (
                ":material/person_off:"
                if cliente_foco.ativo
                else ":material/how_to_reg:"
            )
            if st.button(
                txt_st,
                type="secondary",
                icon=ico_st,
                use_container_width=True,
                key="btn_toggle_cli",
            ):
                try:
                    with SessionLocal() as session:
                        svc.alterar_status_cliente(
                            session, ator, cliente_foco.id, not cliente_foco.ativo
                        )
                    st.rerun()
                except ErroDominio as exc:
                    st.error(str(exc))
    with c_add_bike:
        if pode_cadastrar_bike and cliente_foco.ativo:
            if st.button(
                "Vincular bicicleta",
                type="primary",
                icon=":material/pedal_bike:",
                use_container_width=True,
            ):
                modal_bicicleta(ator, cliente_fixo=cliente_foco)

    bikes = sorted(
        cliente_foco.bicicletas,
        key=lambda b: (not b.ativo, b.marca.lower(), b.modelo.lower()),
    )
    if not bikes:
        estado_vazio(
            "Sem bicicletas vinculadas",
            f"O cliente '{cliente_foco.nome}' ainda não possui bicicletas cadastradas.",
            icone="pedal_bike",
        )
        return

    df_bikes = pd.DataFrame(
        [
            {
                "Marca": b.marca,
                "Modelo": b.modelo,
                "Aro": b.aro or "—",
                "Cor": b.cor or "—",
                "Nº de Série": b.numero_serie or "—",
                "Observações": b.observacoes or "—",
                "Status": "Ativa" if b.ativo else "Inativa",
            }
            for b in bikes
        ]
    )
    idx_bike = render_tabela_selecionavel(
        df_bikes,
        key=f"tbl_bikes_{cliente_foco.id}",
        instrucao="Selecione uma bicicleta da lista acima para editar dados técnicos ou alterar status.",
    )
    if idx_bike is not None:
        bike_foco = bikes[idx_bike]
        st.markdown(
            f'<div class="hb-context-bar">'
            f"Bicicleta selecionada: <b>{bike_foco.marca} {bike_foco.modelo}</b> · "
            f'Série: <span class="hb-mono">{bike_foco.numero_serie or "Sem série"}</span> · '
            f"Aro: <b>{bike_foco.aro or '—'}</b>"
            f"</div>",
            unsafe_allow_html=True,
        )
        cb_edit, cb_status, _esp_bike = st.columns([2.2, 2.2, 5.6])
        with cb_edit:
            if pode_cadastrar_bike:
                if st.button(
                    "Editar bicicleta",
                    type="primary" if not pode_gerenciar_cli else "secondary",
                    icon=":material/edit:",
                    use_container_width=True,
                ):
                    modal_bicicleta(
                        ator, cliente_fixo=cliente_foco, bike_atual=bike_foco
                    )
        with cb_status:
            if pode_gerenciar_cli:
                txt_b = "Inativar bike" if bike_foco.ativo else "Reativar bike"
                ico_b = (
                    ":material/block:" if bike_foco.ativo else ":material/check_circle:"
                )
                if st.button(
                    txt_b,
                    type="secondary",
                    icon=ico_b,
                    use_container_width=True,
                ):
                    try:
                        with SessionLocal() as session:
                            svc.alterar_status_bicicleta(
                                session, ator, bike_foco.id, not bike_foco.ativo
                            )
                        st.rerun()
                    except ErroDominio as exc:
                        st.error(str(exc))


def render_aba_produtos(ator: Usuario) -> None:
    pode_editar = tem_permissao(ator, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)
    pode_ver_custo = tem_permissao(ator, AcaoPermissao.VER_PRECO_CUSTO)

    SessionLocal = get_session_factory()
    svc = CatalogoService()
    with SessionLocal() as session:
        todas_categorias = svc.listar_categorias(session, ator, apenas_ativas=False)
        categorias_ativas = [c for c in todas_categorias if c.ativo]

    with st.container(border=True):
        c_busca, c_cat, c_tipo, c_inat, c_btn_novo, c_btn_cat = st.columns(
            [2.5, 1.8, 1.5, 1.2, 1.5, 1.5], vertical_alignment="center"
        )
        with c_busca:
            busca = st.text_input(
                "Buscar item",
                placeholder="SKU, nome ou localização...",
                key="busca_prod",
                label_visibility="collapsed",
            )
        with c_cat:
            op_cat: dict[str, Optional[uuid.UUID]] = {"Todas as categorias": None}
            for c in todas_categorias:
                op_cat[c.nome] = c.id
            cat_escolhida = st.selectbox(
                "Categoria",
                options=list(op_cat.keys()),
                label_visibility="collapsed",
                key="filtro_cat_prod",
            )
        with c_tipo:
            op_tipo: dict[str, Optional[str]] = {
                "Todos os tipos": None,
                "Revenda / Peça": TipoItem.REVENDA.value,
                "Insumo Oficina": TipoItem.INSUMO_OFICINA.value,
            }
            tipo_escolhido = st.selectbox(
                "Tipo",
                options=list(op_tipo.keys()),
                label_visibility="collapsed",
                key="filtro_tipo_prod",
            )
        with c_inat:
            exibir_inativos = st.checkbox("Inativos", value=False, key="inativos_prod")
        with c_btn_novo:
            if pode_editar:
                if st.button(
                    "Novo item",
                    type="primary",
                    icon=":material/add_box:",
                    use_container_width=True,
                ):
                    modal_produto(ator, categorias_ativas)
        with c_btn_cat:
            if pode_editar:
                if st.button(
                    "Categorias",
                    type="secondary",
                    icon=":material/category:",
                    use_container_width=True,
                ):
                    modal_categorias(ator, todas_categorias)

    chave_pag = "pag_produtos"
    pagina = obter_pagina_atual(
        chave_pag, f"{busca}|{cat_escolhida}|{tipo_escolhido}|{exibir_inativos}"
    )

    with SessionLocal() as session:
        res = svc.listar_produtos_visao_paginado(
            session,
            ator,
            busca=busca,
            categoria_id=op_cat[cat_escolhida],
            tipo_item=op_tipo[tipo_escolhido],
            apenas_ativos=not exibir_inativos,
            pagina=pagina,
            tamanho_pagina=TAMANHO_PAGINA,
        )

    if not res.itens:
        estado_vazio(
            "Nenhum item encontrado no catálogo",
            "Ajuste os filtros selecionados ou cadastre um novo produto/insumo.",
            icone="inventory_2",
        )
        return

    linhas = []
    for p in res.itens:
        item_dict: dict[str, object] = {
            "SKU": p.sku,
            "Item": p.nome,
            "Categoria": p.categoria_nome,
            "Natureza": "Revenda" if p.tipo_item == TipoItem.REVENDA.value else "Insumo Oficina",
            "Unid.": p.unidade,
        }
        if pode_ver_custo:
            item_dict["Custo Médio"] = formatar_moeda_brl(p.custo_medio)
        item_dict["Preço Venda"] = (
            formatar_moeda_brl(p.preco_venda)
            if p.tipo_item == TipoItem.REVENDA.value
            else "Uso interno"
        )
        item_dict["Saldo"] = p.estoque_atual
        item_dict["Mín."] = p.estoque_minimo
        item_dict["Localização"] = p.localizacao or "—"
        item_dict["Status"] = "Ativo" if p.ativo else "Inativo"
        linhas.append(item_dict)

    df_prod = pd.DataFrame(linhas)
    if pode_editar:
        idx_prod = render_tabela_selecionavel(
            df_prod,
            key=f"tbl_produtos_p{res.pagina}",
            instrucao="Selecione um item da tabela para editar ou alterar seu status.",
        )
    else:
        st.dataframe(df_prod, width="stretch", hide_index=True)
        idx_prod = None

    render_controles_paginacao(
        chave_estado=chave_pag,
        pagina_atual=res.pagina,
        total_registros=res.total,
        tamanho_pagina=res.tamanho_pagina,
        inicio=res.inicio_intervalo,
        fim=res.fim_intervalo,
    )

    if pode_editar and idx_prod is not None:
        prod_foco = res.itens[idx_prod]
        rotulo_secao("Ações no item selecionado", icone="inventory_2")
        st.markdown(
            f'<div class="hb-context-bar">'
            f'Item selecionado: <span class="hb-mono"><b>{prod_foco.sku}</b></span> · '
            f"<b>{prod_foco.nome}</b> · Categoria: <b>{prod_foco.categoria_nome}</b>"
            f"</div>",
            unsafe_allow_html=True,
        )
        cp_ed, cp_st, _esp_p = st.columns([2.0, 2.0, 6.0])
        with cp_ed:
            if st.button(
                "Editar item",
                type="primary",
                icon=":material/edit:",
                use_container_width=True,
            ):
                cats_modal = categorias_ativas
                if not any(c.id == prod_foco.categoria_id for c in cats_modal):
                    cats_modal = todas_categorias
                modal_produto(ator, cats_modal, produto_atual=prod_foco)
        with cp_st:
            txt_p = "Inativar" if prod_foco.ativo else "Reativar"
            ico_p = (
                ":material/block:" if prod_foco.ativo else ":material/check_circle:"
            )
            if st.button(
                txt_p,
                type="secondary",
                icon=ico_p,
                use_container_width=True,
                key="btn_st_prod",
            ):
                try:
                    with SessionLocal() as session:
                        svc.alterar_status_produto(
                            session, ator, prod_foco.id, not prod_foco.ativo
                        )
                    st.rerun()
                except ErroDominio as exc:
                    st.error(str(exc))


def render_aba_servicos(ator: Usuario) -> None:
    pode_editar = tem_permissao(ator, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)

    with st.container(border=True):
        c_busca, c_inat, c_btn = st.columns(
            [4.5, 1.5, 1.8], vertical_alignment="center"
        )
        with c_busca:
            busca = st.text_input(
                "Buscar serviço",
                placeholder="Código ou nome do serviço...",
                key="busca_srv",
                label_visibility="collapsed",
            )
        with c_inat:
            exibir_inativos = st.checkbox(
                "Incluir inativos", value=False, key="inativos_srv"
            )
        with c_btn:
            if pode_editar:
                if st.button(
                    "Novo serviço",
                    type="primary",
                    icon=":material/add_circle:",
                    use_container_width=True,
                ):
                    modal_servico(ator)

    chave_pag = "pag_servicos"
    pagina = obter_pagina_atual(chave_pag, f"{busca}|{exibir_inativos}")

    SessionLocal = get_session_factory()
    svc = CatalogoService()
    with SessionLocal() as session:
        res = svc.listar_servicos_paginado(
            session,
            ator,
            busca=busca,
            apenas_ativos=not exibir_inativos,
            pagina=pagina,
            tamanho_pagina=TAMANHO_PAGINA,
        )

    if not res.itens:
        estado_vazio(
            "Nenhum serviço encontrado",
            "Ajuste o termo de busca ou cadastre um novo serviço de mão de obra.",
            icone="handyman",
        )
        return

    df_srv = pd.DataFrame(
        [
            {
                "Código": s.codigo,
                "Serviço": s.nome,
                "Escopo": s.descricao or "—",
                "Tempo Est.": f"{s.tempo_estimado_min} min" if s.tempo_estimado_min else "—",
                "Preço Base": formatar_moeda_brl(s.preco_base),
                "Status": "Ativo" if s.ativo else "Inativo",
            }
            for s in res.itens
        ]
    )

    if pode_editar:
        idx_srv = render_tabela_selecionavel(
            df_srv,
            key=f"tbl_servicos_p{res.pagina}",
            instrucao="Selecione um serviço da tabela para editar ou alterar seu status.",
        )
    else:
        st.dataframe(df_srv, width="stretch", hide_index=True)
        idx_srv = None

    render_controles_paginacao(
        chave_estado=chave_pag,
        pagina_atual=res.pagina,
        total_registros=res.total,
        tamanho_pagina=res.tamanho_pagina,
        inicio=res.inicio_intervalo,
        fim=res.fim_intervalo,
    )

    if pode_editar and idx_srv is not None:
        srv_foco = res.itens[idx_srv]
        rotulo_secao("Ações no serviço selecionado", icone="handyman")
        st.markdown(
            f'<div class="hb-context-bar">'
            f'Serviço selecionado: <span class="hb-mono"><b>{srv_foco.codigo}</b></span> · '
            f"<b>{srv_foco.nome}</b> · Preço base: "
            f'<span class="hb-mono">{formatar_moeda_brl(srv_foco.preco_base)}</span>'
            f"</div>",
            unsafe_allow_html=True,
        )
        cs_ed, cs_st, _esp_s = st.columns([2.0, 2.0, 6.0])
        with cs_ed:
            if st.button(
                "Editar serviço",
                type="primary",
                icon=":material/edit:",
                use_container_width=True,
            ):
                modal_servico(ator, servico_atual=srv_foco)
        with cs_st:
            txt_s = "Inativar" if srv_foco.ativo else "Reativar"
            ico_s = (
                ":material/block:" if srv_foco.ativo else ":material/check_circle:"
            )
            if st.button(
                txt_s,
                type="secondary",
                icon=ico_s,
                use_container_width=True,
                key="btn_st_srv",
            ):
                try:
                    with SessionLocal() as session:
                        svc.alterar_status_servico(
                            session, ator, srv_foco.id, not srv_foco.ativo
                        )
                    st.rerun()
                except ErroDominio as exc:
                    st.error(str(exc))


def render_aba_fornecedores(ator: Usuario) -> None:
    with st.container(border=True):
        c_busca, c_inat, c_btn = st.columns(
            [4.5, 1.5, 1.8], vertical_alignment="center"
        )
        with c_busca:
            busca = st.text_input(
                "Buscar fornecedor",
                placeholder="Razão social, fantasia ou CNPJ/CPF...",
                key="busca_forn",
                label_visibility="collapsed",
            )
        with c_inat:
            exibir_inativos = st.checkbox(
                "Incluir inativos", value=False, key="inativos_forn"
            )
        with c_btn:
            if st.button(
                "Novo fornecedor",
                type="primary",
                icon=":material/domain_add:",
                use_container_width=True,
            ):
                modal_fornecedor(ator)

    chave_pag = "pag_fornecedores"
    pagina = obter_pagina_atual(chave_pag, f"{busca}|{exibir_inativos}")

    SessionLocal = get_session_factory()
    svc = FornecedorService()
    with SessionLocal() as session:
        res = svc.listar_fornecedores_paginado(
            session,
            ator,
            busca=busca,
            apenas_ativos=not exibir_inativos,
            pagina=pagina,
            tamanho_pagina=TAMANHO_PAGINA,
        )

    if not res.itens:
        estado_vazio(
            "Nenhum fornecedor encontrado",
            "Cadastre os fornecedores parceiros para habilitar pedidos de compra.",
            icone="local_shipping",
        )
        return

    df_forn = pd.DataFrame(
        [
            {
                "Razão Social": f.razao_social,
                "Nome Fantasia": f.nome_fantasia or "—",
                "CNPJ / CPF": f.cnpj_cpf,
                "Contato": f.contato_nome or "—",
                "Telefone": f.telefone or "—",
                "E-mail": f.email or "—",
                "Status": "Ativo" if f.ativo else "Inativo",
            }
            for f in res.itens
        ]
    )
    idx_forn = render_tabela_selecionavel(
        df_forn,
        key=f"tbl_fornecedores_p{res.pagina}",
        instrucao="Selecione um fornecedor da tabela para editar ou alterar seu status.",
    )
    render_controles_paginacao(
        chave_estado=chave_pag,
        pagina_atual=res.pagina,
        total_registros=res.total,
        tamanho_pagina=res.tamanho_pagina,
        inicio=res.inicio_intervalo,
        fim=res.fim_intervalo,
    )

    if idx_forn is not None:
        forn_foco = res.itens[idx_forn]
        rotulo_secao("Ações no fornecedor selecionado", icone="local_shipping")
        st.markdown(
            f'<div class="hb-context-bar">'
            f"Fornecedor selecionado: <b>{forn_foco.razao_social}</b> · "
            f'<span class="hb-mono">{forn_foco.cnpj_cpf}</span>'
            f"</div>",
            unsafe_allow_html=True,
        )
        cf_ed, cf_st, _esp_f = st.columns([2.2, 2.0, 5.8])
        with cf_ed:
            if st.button(
                "Editar fornecedor",
                type="primary",
                icon=":material/edit:",
                use_container_width=True,
            ):
                modal_fornecedor(ator, fornecedor_atual=forn_foco)
        with cf_st:
            txt_f = "Inativar" if forn_foco.ativo else "Reativar"
            ico_f = (
                ":material/block:" if forn_foco.ativo else ":material/check_circle:"
            )
            if st.button(
                txt_f,
                type="secondary",
                icon=ico_f,
                use_container_width=True,
                key="btn_st_forn",
            ):
                try:
                    with SessionLocal() as session:
                        svc.alterar_status_fornecedor(
                            session, ator, forn_foco.id, not forn_foco.ativo
                        )
                    st.rerun()
                except ErroDominio as exc:
                    st.error(str(exc))


# =============================================================================
# ENTRYPOINT DA PÁGINA
# =============================================================================


def render() -> None:
    _usuario_real, usuario_efetivo = obter_contexto_sessao()
    if not pode_acessar_modulo(usuario_efetivo, ModuloSistema.CADASTROS):
        st.error("Acesso não autorizado a este módulo.")
        return

    cabecalho_pagina(
        "Cadastros Mestres",
        "Base unificada de clientes, frota de bicicletas, produtos, insumos, serviços e fornecedores.",
        icone="folder_shared",
    )

    pode_fornecedores = tem_permissao(
        usuario_efetivo, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES
    )

    titulos_abas = [
        ":material/groups: Clientes e Bicicletas",
        ":material/inventory_2: Produtos e Insumos",
        ":material/handyman: Serviços da Oficina",
    ]
    if pode_fornecedores:
        titulos_abas.append(":material/local_shipping: Fornecedores")

    abas = st.tabs(titulos_abas)
    with abas[0]:
        render_aba_clientes_bikes(usuario_efetivo)
    with abas[1]:
        render_aba_produtos(usuario_efetivo)
    with abas[2]:
        render_aba_servicos(usuario_efetivo)
    if pode_fornecedores:
        with abas[3]:
            render_aba_fornecedores(usuario_efetivo)


if "_hb_usuario_real_atual" in st.session_state:
    render()
