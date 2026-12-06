from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from streamlit.testing.v1 import AppTest

import src.config.database as db_mod
from src.config.database import PROJECT_ROOT
from src.models import (
    Base,
    FormaPagamento,
    OrigemFinanceiro,
    PerfilUsuario,
    StatusFinanceiro,
    TipoFinanceiro,
    TipoItem,
    Usuario,
)
from src.schemas.cadastros import (
    BicicletaWriteDTO,
    CategoriaProdutoWriteDTO,
    ClienteWriteDTO,
    FornecedorWriteDTO,
    ProdutoWriteDTO,
    ServicoWriteDTO,
)
from src.schemas.compras import (
    CompraWriteDTO,
    ItemCompraWriteDTO,
    RecebimentoCompraDTO,
)
from src.schemas.financeiro import (
    CancelamentoLancamentoManualDTO,
    CategoriaFinanceiraWriteDTO,
    CondicaoPagamentoDTO,
    LancamentoManualWriteDTO,
    LiquidacaoTituloDTO,
)
from src.schemas.oficina import (
    AberturaOSDTO,
    EntregaOSDTO,
    ItemServicoOSWriteDTO,
)
from src.schemas.vendas import (
    ConclusaoVendaDTO,
    ItemVendaWriteDTO,
    VendaOrcamentoWriteDTO,
)
from src.services.catalogo_service import CatalogoService
from src.services.cliente_service import ClienteService
from src.services.compra_service import CompraService
from src.services.exceptions import PermissaoNegadaError, RegraNegocioError
from src.services.financeiro_service import FinanceiroService
from src.services.fornecedor_service import FornecedorService
from src.services.os_service import OrdemServicoService
from src.services.venda_service import VendaService

CNPJ_FORNECEDOR_VALIDO = "11222333000181"
CPF_CLIENTE_VALIDO = "52998224725"


@pytest.fixture()
def ambiente_fase6():
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _fk_pragma(dbapi_connection, _record) -> None:
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    with SessionLocal() as session:
        usuarios = {
            "admin": Usuario(
                nome="Diretor Admin",
                email="admin@hb.com",
                perfil=PerfilUsuario.ADMIN.value,
            ),
            "gerente": Usuario(
                nome="Gerente Financeiro",
                email="gerente@hb.com",
                perfil=PerfilUsuario.GERENTE.value,
            ),
            "atendente": Usuario(
                nome="Atendente Loja",
                email="atendente@hb.com",
                perfil=PerfilUsuario.ATENDENTE.value,
            ),
            "mecanico": Usuario(
                nome="Mecânico Bancada",
                email="mecanico@hb.com",
                perfil=PerfilUsuario.MECANICO.value,
            ),
        }
        session.add_all(usuarios.values())
        session.commit()

        cat_svc = CatalogoService()
        forn_svc = FornecedorService()
        cli_svc = ClienteService()
        fin_svc = FinanceiroService()

        # Semeia plano de contas padrão
        fin_svc.listar_categorias(session, usuarios["gerente"])

        cat_prod = cat_svc.criar_categoria(
            session,
            usuarios["gerente"],
            CategoriaProdutoWriteDTO(nome="Componentes", descricao="Peças gerais"),
        )
        selim = cat_svc.criar_produto(
            session,
            usuarios["gerente"],
            ProdutoWriteDTO(
                categoria_id=cat_prod.id,
                sku="SEL-001",
                nome="Selim Vazado Gel",
                tipo_item=TipoItem.REVENDA,
                unidade="UN",
                preco_venda=Decimal("180.00"),
                estoque_minimo=2,
            ),
        )
        servico = cat_svc.criar_servico(
            session,
            usuarios["gerente"],
            ServicoWriteDTO(
                codigo="SRV-AJU-001",
                nome="Ajuste Completo de Câmbios",
                preco_base=Decimal("90.00"),
                tempo_estimado_min=30,
            ),
        )
        fornecedor = forn_svc.criar_fornecedor(
            session,
            usuarios["gerente"],
            FornecedorWriteDTO(
                razao_social="Distribuidora Nacional Bike Ltda",
                cnpj_cpf=CNPJ_FORNECEDOR_VALIDO,
            ),
        )
        cliente = cli_svc.criar_cliente(
            session,
            usuarios["atendente"],
            ClienteWriteDTO(
                nome="Mariana Albuquerque",
                cpf_cnpj=CPF_CLIENTE_VALIDO,
            ),
        )
        bike = cli_svc.criar_bicicleta(
            session,
            usuarios["atendente"],
            BicicletaWriteDTO(
                cliente_id=cliente.id,
                marca="Specialized",
                modelo="Rockhopper",
                aro="29",
            ),
        )

    yield {
        "SessionLocal": SessionLocal,
        "usuarios": usuarios,
        "selim_id": selim.id,
        "servico_id": servico.id,
        "fornecedor_id": fornecedor.id,
        "cliente_id": cliente.id,
        "bike_id": bike.id,
    }


def test_conciliacao_quatro_origens_liquidacao_e_fluxo_caixa(ambiente_fase6) -> None:
    """
    Critério central da Fase 6 (20% da 1ª VA):
    Conciliação exata entre Compra, Venda, OS e Despesa Manual no Fluxo de Caixa Realizado vs. Projetado.
    """
    SessionLocal = ambiente_fase6["SessionLocal"]
    gerente = ambiente_fase6["usuarios"]["gerente"]
    atendente = ambiente_fase6["usuarios"]["atendente"]
    mecanico = ambiente_fase6["usuarios"]["mecanico"]
    hoje = date.today()

    cmp_svc = CompraService()
    ven_svc = VendaService()
    os_svc = OrdemServicoService()
    fin_svc = FinanceiroService()

    with SessionLocal() as session:
        # 1. COMPRA: 5 selins a R$ 100,00 = R$ 500,00 em 2x de R$ 250,00 (1ª vencida ontem, 2ª p/ +20 dias)
        compra = cmp_svc.criar_e_receber_compra(
            session,
            gerente,
            CompraWriteDTO(
                fornecedor_id=ambiente_fase6["fornecedor_id"],
                numero_nota="NF-500",
                data_emissao=hoje - timedelta(days=5),
                itens=[
                    ItemCompraWriteDTO(
                        produto_id=ambiente_fase6["selim_id"],
                        quantidade=5,
                        custo_unitario=Decimal("100.00"),
                    )
                ],
            ),
            RecebimentoCompraDTO(
                condicao_pagamento=CondicaoPagamentoDTO(
                    total_parcelas=2,
                    vencimentos_personalizados=[
                        hoje - timedelta(days=1),
                        hoje + timedelta(days=20),
                    ],
                    forma_pagamento=FormaPagamento.BOLETO,
                )
            ),
        )
        parc_compra = fin_svc.repo.listar_por_compra(session, compra.id)
        assert len(parc_compra) == 2

        # RN-FIN-04: 1ª parcela de R$ 250,00 está dinamicamente VENCIDA antes da baixa
        resumo_pre_baixa = fin_svc.obter_resumo_painel(
            session, gerente, referencia_hoje=hoje
        )
        assert resumo_pre_baixa.a_pagar_vencido == Decimal("250.00")
        assert resumo_pre_baixa.qtd_pagar_vencido == 1

        # RN-FIN-03: Liquida a 1ª parcela com R$ 5,00 de juros (valor_pago = 255.00; valor_original permanece 250.00)
        liq_compra = fin_svc.liquidar_titulo(
            session,
            gerente,
            parc_compra[0].id,
            LiquidacaoTituloDTO(
                valor_pago=Decimal("255.00"),
                data_pagamento=hoje,
                forma_pagamento=FormaPagamento.PIX,
                observacoes="Juros de 1 dia de atraso",
            ),
        )
        assert liq_compra.valor_original == Decimal("250.00")
        assert liq_compra.valor_pago == Decimal("255.00")
        assert liq_compra.baixado_por_id == gerente.id
        det_liq = fin_svc.detalhar_lancamento(session, gerente, liq_compra.id)
        assert det_liq.diferenca_liquidacao == Decimal("5.00")

        # 2. VENDA: 2 selins a R$ 180,00 = R$ 360,00 à vista em PIX (nasce PAGO hoje)
        ven_svc.criar_e_concluir_venda(
            session,
            atendente,
            VendaOrcamentoWriteDTO(
                itens=[
                    ItemVendaWriteDTO(
                        produto_id=ambiente_fase6["selim_id"], quantidade=2
                    )
                ]
            ),
            ConclusaoVendaDTO(
                condicao_pagamento=CondicaoPagamentoDTO(forma_pagamento=FormaPagamento.PIX)
            ),
        )

        # 3. OFICINA (OS): R$ 90,00 faturada a prazo p/ +15 dias (PENDENTE)
        os_obj = os_svc.abrir_os(
            session,
            atendente,
            AberturaOSDTO(
                cliente_id=ambiente_fase6["cliente_id"],
                bicicleta_id=ambiente_fase6["bike_id"],
                mecanico_id=mecanico.id,
                problema_relatado="Câmbio desregulado",
            ),
        )
        os_svc.adicionar_servico(
            session,
            mecanico,
            os_obj.id,
            ItemServicoOSWriteDTO(servico_id=ambiente_fase6["servico_id"], quantidade=1),
        )
        os_svc.enviar_para_aprovacao(session, mecanico, os_obj.id)
        os_svc.aprovar_e_iniciar_manutencao(session, atendente, os_obj.id)
        os_svc.concluir_manutencao(session, mecanico, os_obj.id)
        os_svc.entregar_e_faturar_os(
            session,
            atendente,
            os_obj.id,
            EntregaOSDTO(
                condicao_pagamento=CondicaoPagamentoDTO(
                    total_parcelas=1,
                    primeiro_vencimento=hoje + timedelta(days=15),
                    forma_pagamento=FormaPagamento.CARTAO_CREDITO,
                )
            ),
        )

        # 4. MANUAL: Despesa de Energia Elétrica de R$ 80,00 já paga hoje no PIX
        cats_desp = fin_svc.listar_categorias(
            session, gerente, tipo=TipoFinanceiro.DESPESA.value
        )
        cat_energia = next(c for c in cats_desp if "Energia" in c.nome)
        fin_svc.registrar_lancamento_manual(
            session,
            gerente,
            LancamentoManualWriteDTO(
                categoria_financeira_id=cat_energia.id,
                tipo=TipoFinanceiro.DESPESA,
                descricao="Conta de Energia Elétrica Loja",
                valor_total=Decimal("80.00"),
                data_competencia=hoje,
                condicao_pagamento=CondicaoPagamentoDTO(
                    total_parcelas=1,
                    primeiro_vencimento=hoje,
                    forma_pagamento=FormaPagamento.PIX,
                ),
                liquidar_imediatamente=True,
                data_pagamento=hoje,
            ),
        )

        # CONCILIAÇÃO EXATA DO FLUXO DE CAIXA [hoje - 5d .. hoje + 30d]:
        # Realizado:
        #   Entradas pagas = Venda R$ 360,00
        #   Saídas pagas   = Compra (1ª parc c/ juros) R$ 255,00 + Energia Manual R$ 80,00 = R$ 335,00
        #   Saldo Realizado = +R$ 25,00
        # Projetado (pendente no período):
        #   A Receber = OS R$ 90,00
        #   A Pagar   = Compra (2ª parc) R$ 250,00
        #   Saldo Final Projetado = +25,00 + 90,00 - 250,00 = -R$ 135,00
        fluxo = fin_svc.obter_fluxo_caixa(
            session,
            gerente,
            data_inicial=hoje - timedelta(days=5),
            data_final=hoje + timedelta(days=30),
        )
        assert fluxo.saldo_inicial_realizado == Decimal("0.00")
        assert fluxo.entradas_realizadas_periodo == Decimal("360.00")
        assert fluxo.saidas_realizadas_periodo == Decimal("335.00")
        assert fluxo.resultado_realizado_periodo == Decimal("25.00")
        assert fluxo.saldo_final_realizado == Decimal("25.00")
        assert fluxo.a_receber_periodo == Decimal("90.00")
        assert fluxo.a_pagar_periodo == Decimal("250.00")
        assert fluxo.saldo_final_projetado == Decimal("-135.00")

        mapa_origens = {o.origem: o for o in fluxo.por_origem}
        assert mapa_origens["VENDA"].entradas_realizadas == Decimal("360.00")
        assert mapa_origens["OS"].a_receber_pendente == Decimal("90.00")
        assert mapa_origens["COMPRA"].saidas_realizadas == Decimal("255.00")
        assert mapa_origens["COMPRA"].a_pagar_pendente == Decimal("250.00")
        assert mapa_origens["MANUAL"].saidas_realizadas == Decimal("80.00")


def test_protecao_rn_fin_05_lancamentos_manuais_estorno_e_rbac(ambiente_fase6) -> None:
    SessionLocal = ambiente_fase6["SessionLocal"]
    gerente = ambiente_fase6["usuarios"]["gerente"]
    atendente = ambiente_fase6["usuarios"]["atendente"]
    mecanico = ambiente_fase6["usuarios"]["mecanico"]
    hoje = date.today()

    cmp_svc = CompraService()
    fin_svc = FinanceiroService()

    with SessionLocal() as session:
        # 1. Segregação RBAC: ATENDENTE e MECANICO bloqueados no Módulo Financeiro
        with pytest.raises(PermissaoNegadaError):
            fin_svc.obter_resumo_painel(session, atendente)
        with pytest.raises(PermissaoNegadaError):
            fin_svc.listar_lancamentos_paginado(session, mecanico)

        # 2. Bloqueia data de liquidação futura no DTO
        with pytest.raises(ValidationError, match="data de hoje"):
            LiquidacaoTituloDTO(
                valor_pago=Decimal("50.00"),
                data_pagamento=hoje + timedelta(days=1),
                forma_pagamento=FormaPagamento.PIX,
            )

        # 3. RN-FIN-05: Título gerado por COMPRA não pode ser cancelado diretamente na tela financeira
        compra = cmp_svc.criar_e_receber_compra(
            session,
            gerente,
            CompraWriteDTO(
                fornecedor_id=ambiente_fase6["fornecedor_id"],
                itens=[
                    ItemCompraWriteDTO(
                        produto_id=ambiente_fase6["selim_id"],
                        quantidade=2,
                        custo_unitario=Decimal("100.00"),
                    )
                ],
            ),
            RecebimentoCompraDTO(),
        )
        titulo_compra = fin_svc.repo.listar_por_compra(session, compra.id)[0]
        with pytest.raises(RegraNegocioError, match="RN-FIN-05"):
            fin_svc.cancelar_ou_estornar_lancamento_manual(
                session,
                gerente,
                titulo_compra.id,
                CancelamentoLancamentoManualDTO(motivo="Tentativa direta pelo financeiro"),
            )

        # 4. Valida compatibilidade entre categoria e tipo no lançamento manual
        cat_receita = fin_svc.listar_categorias(
            session, gerente, tipo=TipoFinanceiro.RECEITA.value
        )[0]
        with pytest.raises(RegraNegocioError, match="Incompatibilidade"):
            fin_svc.registrar_lancamento_manual(
                session,
                gerente,
                LancamentoManualWriteDTO(
                    categoria_financeira_id=cat_receita.id,
                    tipo=TipoFinanceiro.DESPESA,
                    descricao="Aluguel em categoria errada",
                    valor_total=Decimal("1000.00"),
                ),
            )

        # 5. Categoria customizada + proteção de categorias padrão do sistema
        nova_cat = fin_svc.criar_categoria(
            session,
            gerente,
            CategoriaFinanceiraWriteDTO(
                nome="Marketing e Patrocínios", tipo=TipoFinanceiro.DESPESA
            ),
        )
        assert nova_cat.ativo is True

        cat_padrao_compra = next(
            c
            for c in fin_svc.listar_categorias(
                session, gerente, tipo=TipoFinanceiro.DESPESA.value
            )
            if c.nome == "Compra de Mercadorias e Insumos"
        )
        with pytest.raises(RegraNegocioError, match="não pode ser inativada"):
            fin_svc.alterar_status_categoria(
                session, gerente, cat_padrao_compra.id, False
            )

        # 6. Estorno de lançamento MANUAL já PAGO preserva histórico e zera impacto no caixa
        man_pago = fin_svc.registrar_lancamento_manual(
            session,
            gerente,
            LancamentoManualWriteDTO(
                categoria_financeira_id=nova_cat.id,
                tipo=TipoFinanceiro.DESPESA,
                descricao="Anúncio patrocinado pago em duplicidade",
                valor_total=Decimal("150.00"),
                condicao_pagamento=CondicaoPagamentoDTO(forma_pagamento=FormaPagamento.PIX),
                liquidar_imediatamente=True,
                data_pagamento=hoje,
            ),
        )[0]
        assert fin_svc.obter_resumo_painel(session, gerente).saldo_atual_caixa == Decimal(
            "-150.00"
        )

        comp = fin_svc.cancelar_ou_estornar_lancamento_manual(
            session,
            gerente,
            man_pago.id,
            CancelamentoLancamentoManualDTO(motivo="Estorno de lançamento duplicado"),
        )
        assert comp.tipo == TipoFinanceiro.RECEITA.value
        assert comp.origem == OrigemFinanceiro.MANUAL.value
        assert comp.status == StatusFinanceiro.PAGO.value
        assert comp.valor_pago == Decimal("150.00")
        assert fin_svc.obter_resumo_painel(session, gerente).saldo_atual_caixa == Decimal(
            "0.00"
        )

        # Bloqueia duplo estorno do mesmo lançamento manual
        with pytest.raises(RegraNegocioError, match="já foi estornado"):
            fin_svc.cancelar_ou_estornar_lancamento_manual(
                session,
                gerente,
                man_pago.id,
                CancelamentoLancamentoManualDTO(motivo="Tentativa repetida"),
            )


def test_tela_financeiro_renderiza_para_gerente_e_bloqueia_atendente_no_apptest(
    ambiente_fase6, monkeypatch: pytest.MonkeyPatch
) -> None:
    SessionLocal = ambiente_fase6["SessionLocal"]
    usuarios = ambiente_fase6["usuarios"]
    monkeypatch.setattr(db_mod, "get_session_factory", lambda *_a, **_kw: SessionLocal)

    # 1. GERENTE visualiza indicadores, botões e abas do Financeiro sem exceções
    at_ger = AppTest.from_file(
        PROJECT_ROOT / "src" / "ui" / "pages" / "financeiro.py", default_timeout=10
    )
    at_ger.session_state["_hb_usuario_real_atual"] = usuarios["gerente"]
    at_ger.session_state["_hb_usuario_efetivo_atual"] = usuarios["gerente"]
    at_ger.run()
    assert not at_ger.exception
    botoes = [b.label for b in at_ger.button]
    assert "Novo lançamento avulso" in botoes
    assert "Plano de contas" in botoes
    html_ger = " ".join(m.value for m in at_ger.markdown)
    assert "Saldo Atual em Caixa" in html_ger

    # 2. ATENDENTE é bloqueado na tela do Módulo Financeiro (RN-AUTH-02)
    at_atd = AppTest.from_file(
        PROJECT_ROOT / "src" / "ui" / "pages" / "financeiro.py", default_timeout=10
    )
    at_atd.session_state["_hb_usuario_real_atual"] = usuarios["atendente"]
    at_atd.session_state["_hb_usuario_efetivo_atual"] = usuarios["atendente"]
    at_atd.run()
    assert not at_atd.exception
    assert any("Acesso não autorizado" in e.value for e in at_atd.error)
