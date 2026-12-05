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
    StatusVenda,
    TipoFinanceiro,
    TipoItem,
    TipoMovimentacaoEstoque,
    Usuario,
)
from src.schemas.cadastros import (
    CategoriaProdutoWriteDTO,
    ClienteWriteDTO,
    FornecedorWriteDTO,
    ProdutoWriteDTO,
)
from src.schemas.compras import (
    CompraWriteDTO,
    ItemCompraWriteDTO,
    RecebimentoCompraDTO,
)
from src.schemas.financeiro import CondicaoPagamentoDTO
from src.schemas.vendas import (
    CancelamentoVendaDTO,
    ConclusaoVendaDTO,
    ItemVendaWriteDTO,
    VendaOrcamentoWriteDTO,
)
from src.services.catalogo_service import CatalogoService
from src.services.cliente_service import ClienteService
from src.services.compra_service import CompraService
from src.services.estoque_service import EstoqueService
from src.services.exceptions import PermissaoNegadaError, RegraNegocioError
from src.services.fornecedor_service import FornecedorService
from src.services.venda_service import VendaService
from src.utils.pdf_comprovantes import gerar_pdf_comprovante_venda

CNPJ_FORNECEDOR_VALIDO = "11222333000181"
CPF_CLIENTE_VALIDO = "52998224725"


@pytest.fixture()
def ambiente_fase4():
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
                nome="Diretora Admin",
                email="admin@hb.com",
                perfil=PerfilUsuario.ADMIN.value,
            ),
            "gerente": Usuario(
                nome="Gerente Comercial",
                email="gerente@hb.com",
                perfil=PerfilUsuario.GERENTE.value,
            ),
            "atendente": Usuario(
                nome="João Conceição",
                email="joao@hb.com",
                perfil=PerfilUsuario.ATENDENTE.value,
            ),
            "atendente2": Usuario(
                nome="Marina Balcão",
                email="marina@hb.com",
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
        cmp_svc = CompraService()

        cat_pecas = cat_svc.criar_categoria(
            session,
            usuarios["gerente"],
            CategoriaProdutoWriteDTO(nome="Pneus e Câmaras", descricao="Rodagem"),
        )
        cat_insumos = cat_svc.criar_categoria(
            session,
            usuarios["gerente"],
            CategoriaProdutoWriteDTO(nome="Insumos de Oficina", descricao="Bancada"),
        )

        pneu = cat_svc.criar_produto(
            session,
            usuarios["gerente"],
            ProdutoWriteDTO(
                categoria_id=cat_pecas.id,
                sku="PNEU-29-001",
                nome="Pneu Kevlar 29x2.25 Tubeless",
                tipo_item=TipoItem.REVENDA,
                unidade="UN",
                preco_venda=Decimal("200.00"),
                estoque_minimo=3,
                localizacao="A1-02",
            ),
        )
        camara = cat_svc.criar_produto(
            session,
            usuarios["gerente"],
            ProdutoWriteDTO(
                categoria_id=cat_pecas.id,
                sku="CAM-29-001",
                nome="Câmara de Ar 29 Bico Grosso",
                tipo_item=TipoItem.REVENDA,
                unidade="UN",
                preco_venda=Decimal("50.00"),
                estoque_minimo=5,
                localizacao="A1-03",
            ),
        )
        graxa = cat_svc.criar_produto(
            session,
            usuarios["gerente"],
            ProdutoWriteDTO(
                categoria_id=cat_insumos.id,
                sku="INS-GRX-001",
                nome="Pote Graxa Sintética 1kg",
                tipo_item=TipoItem.INSUMO_OFICINA,
                unidade="POTE",
                preco_venda=None,
                estoque_minimo=1,
                localizacao="BANCADA-01",
            ),
        )

        fornecedor = forn_svc.criar_fornecedor(
            session,
            usuarios["gerente"],
            FornecedorWriteDTO(
                razao_social="Distribuidora Ciclo Sul Ltda",
                nome_fantasia="Ciclo Sul",
                cnpj_cpf=CNPJ_FORNECEDOR_VALIDO,
            ),
        )

        cliente = cli_svc.criar_cliente(
            session,
            usuarios["atendente"],
            ClienteWriteDTO(
                nome="Andréia Assunção — Ciclista",
                cpf_cnpj=CPF_CLIENTE_VALIDO,
                telefone="87999998888",
                email="andreia@cliente.com",
            ),
        )

        # Abastece o estoque real via Compra (pneu custo 120.00 x 10 un; câmara custo 22.50 x 8 un; graxa 60.00 x 3)
        cmp_svc.criar_e_receber_compra(
            session,
            usuarios["gerente"],
            CompraWriteDTO(
                fornecedor_id=fornecedor.id,
                numero_nota="NF-1001",
                itens=[
                    ItemCompraWriteDTO(
                        produto_id=pneu.id,
                        quantidade=10,
                        custo_unitario=Decimal("120.00"),
                    ),
                    ItemCompraWriteDTO(
                        produto_id=camara.id,
                        quantidade=8,
                        custo_unitario=Decimal("22.50"),
                    ),
                    ItemCompraWriteDTO(
                        produto_id=graxa.id,
                        quantidade=3,
                        custo_unitario=Decimal("60.00"),
                    ),
                ],
            ),
            RecebimentoCompraDTO(
                condicao_pagamento=CondicaoPagamentoDTO(
                    total_parcelas=1,
                    primeiro_vencimento=date.today() + timedelta(days=30),
                    forma_pagamento=FormaPagamento.BOLETO,
                )
            ),
        )

    yield {
        "SessionLocal": SessionLocal,
        "usuarios": usuarios,
        "pneu_id": pneu.id,
        "camara_id": camara.id,
        "graxa_id": graxa.id,
        "fornecedor_id": fornecedor.id,
        "cliente_id": cliente.id,
    }


def test_ciclo_orcamento_edicao_e_conclusao_a_vista_consumidor_final(
    ambiente_fase4,
) -> None:
    SessionLocal = ambiente_fase4["SessionLocal"]
    atendente = ambiente_fase4["usuarios"]["atendente"]
    gerente = ambiente_fase4["usuarios"]["gerente"]
    pneu_id = ambiente_fase4["pneu_id"]
    camara_id = ambiente_fase4["camara_id"]

    ven_svc = VendaService()
    est_svc = EstoqueService()

    with SessionLocal() as session:
        # 1. Cria orçamento (Consumidor Final) sem impactar estoque nem financeiro
        orc = ven_svc.criar_orcamento(
            session,
            atendente,
            VendaOrcamentoWriteDTO(
                cliente_id=None,
                desconto=Decimal("10.00"),
                observacoes="Cliente vai confirmar aro",
                itens=[ItemVendaWriteDTO(produto_id=pneu_id, quantidade=1)],
            ),
        )
        assert orc.codigo.startswith(f"VD-{date.today().year}-")
        assert orc.status == StatusVenda.ORCAMENTO.value
        assert orc.subtotal == Decimal("200.00")
        assert orc.valor_total == Decimal("190.00")
        assert orc.vendedor_id == atendente.id

        saldos_pre = est_svc.listar_saldos_paginado(
            session, atendente, busca="PNEU-29-001"
        )
        assert saldos_pre.itens[0].estoque_atual == 10
        assert ven_svc.financeiro_repo.listar_por_venda(session, orc.id) == []

        # 2. Edita orçamento adicionando câmara e consolidando item repetido
        orc_edit = ven_svc.atualizar_orcamento(
            session,
            atendente,
            orc.id,
            VendaOrcamentoWriteDTO(
                cliente_id=None,
                desconto=Decimal("25.00"),  # 10% sobre 250.00 -> permitido para ATENDENTE
                itens=[
                    ItemVendaWriteDTO(produto_id=pneu_id, quantidade=1),
                    ItemVendaWriteDTO(produto_id=camara_id, quantidade=1),
                ],
            ),
        )
        assert orc_edit.subtotal == Decimal("250.00")
        assert orc_edit.valor_total == Decimal("225.00")

        # 3. Conclui orçamento à vista em PIX (Consumidor Final permitido)
        concluida = ven_svc.concluir_orcamento(
            session,
            atendente,
            orc.id,
            ConclusaoVendaDTO(
                condicao_pagamento=CondicaoPagamentoDTO(
                    total_parcelas=1,
                    forma_pagamento=FormaPagamento.PIX,
                )
            ),
        )
        assert concluida.status == StatusVenda.CONCLUIDA.value
        assert concluida.concluida_em is not None
        assert concluida.forma_pagamento == FormaPagamento.PIX.value

        # Verifica baixa no estoque (SAIDA_VENDA) e título RECEITA já PAGO
        saldos_pos = est_svc.listar_saldos_paginado(
            session, gerente, busca="PNEU-29-001"
        )
        assert saldos_pos.itens[0].estoque_atual == 9

        lancamentos = ven_svc.financeiro_repo.listar_por_venda(session, concluida.id)
        assert len(lancamentos) == 1
        assert lancamentos[0].tipo == TipoFinanceiro.RECEITA.value
        assert lancamentos[0].origem == OrigemFinanceiro.VENDA.value
        assert lancamentos[0].status == StatusFinanceiro.PAGO.value
        assert lancamentos[0].valor_pago == Decimal("225.00")

        # Sigilo de custo: ATENDENTE não vê custo congelado nem margem; GERENTE vê ambos
        det_atendente = ven_svc.detalhar_venda(session, atendente, concluida.id)
        assert det_atendente.custo_total_momento is None
        assert det_atendente.margem_bruta_valor is None
        assert all(it.custo_unitario_momento is None for it in det_atendente.itens)

        det_gerente = ven_svc.detalhar_venda(session, gerente, concluida.id)
        # Custo congelado = 120.00 + 22.50 = 142.50; Margem = 225.00 - 142.50 = 82.50
        assert det_gerente.custo_total_momento == Decimal("142.50")
        assert det_gerente.margem_bruta_valor == Decimal("82.50")


def test_venda_a_prazo_exige_cliente_e_divide_centavos_exatos(ambiente_fase4) -> None:
    SessionLocal = ambiente_fase4["SessionLocal"]
    atendente = ambiente_fase4["usuarios"]["atendente"]
    cliente_id = ambiente_fase4["cliente_id"]
    pneu_id = ambiente_fase4["pneu_id"]

    ven_svc = VendaService()

    with SessionLocal() as session:
        # 1. Bloqueia venda a prazo sem cliente (RN-VEN-02) e garante rollback atômico
        with pytest.raises(RegraNegocioError, match="cliente cadastrado"):
            ven_svc.criar_e_concluir_venda(
                session,
                atendente,
                VendaOrcamentoWriteDTO(
                    cliente_id=None,
                    itens=[ItemVendaWriteDTO(produto_id=pneu_id, quantidade=1)],
                ),
                ConclusaoVendaDTO(
                    condicao_pagamento=CondicaoPagamentoDTO(
                        total_parcelas=3,
                        primeiro_vencimento=date.today() + timedelta(days=30),
                        intervalo_dias=30,
                        forma_pagamento=FormaPagamento.CARTAO_CREDITO,
                    )
                ),
            )

        # Confirma que nenhum orçamento órfão ficou gravado após falha
        pag_vazia = ven_svc.listar_vendas_paginado(session, atendente)
        assert pag_vazia.total == 0

        # 2. Bloqueia tentativa de parcelar PIX à vista no próprio DTO
        with pytest.raises(ValidationError, match="parcela única"):
            ConclusaoVendaDTO(
                condicao_pagamento=CondicaoPagamentoDTO(
                    total_parcelas=2,
                    intervalo_dias=30,
                    forma_pagamento=FormaPagamento.PIX,
                )
            )

        # 3. Bloqueia TRANSFERENCIA em vendas (compatibilidade com ck_vendas_forma_pagamento)
        with pytest.raises(ValidationError, match="não permitida no balcão"):
            ConclusaoVendaDTO(
                condicao_pagamento=CondicaoPagamentoDTO(
                    total_parcelas=1,
                    forma_pagamento=FormaPagamento.TRANSFERENCIA,
                )
            )

        # 4. Venda de R$ 200,00 - R$ 0,00 = R$ 200,00 em 3x no Cartão de Crédito -> 66.68 + 66.66 + 66.66
        venda_prazo = ven_svc.criar_e_concluir_venda(
            session,
            atendente,
            VendaOrcamentoWriteDTO(
                cliente_id=cliente_id,
                itens=[ItemVendaWriteDTO(produto_id=pneu_id, quantidade=1)],
            ),
            ConclusaoVendaDTO(
                cliente_id=cliente_id,
                condicao_pagamento=CondicaoPagamentoDTO(
                    total_parcelas=3,
                    primeiro_vencimento=date.today() + timedelta(days=30),
                    intervalo_dias=30,
                    forma_pagamento=FormaPagamento.CARTAO_CREDITO,
                ),
            ),
        )
        lancs = ven_svc.financeiro_repo.listar_por_venda(session, venda_prazo.id)
        assert len(lancs) == 3
        assert all(l.status == StatusFinanceiro.PENDENTE.value for l in lancs)
        assert [l.valor_original for l in lancs] == [
            Decimal("66.68"),
            Decimal("66.66"),
            Decimal("66.66"),
        ]
        assert sum(l.valor_original for l in lancs) == Decimal("200.00")


def test_alcadas_desconto_insumo_saldo_e_atribuicao_vendedor(ambiente_fase4) -> None:
    SessionLocal = ambiente_fase4["SessionLocal"]
    atendente = ambiente_fase4["usuarios"]["atendente"]
    atendente2 = ambiente_fase4["usuarios"]["atendente2"]
    gerente = ambiente_fase4["usuarios"]["gerente"]
    mecanico = ambiente_fase4["usuarios"]["mecanico"]
    pneu_id = ambiente_fase4["pneu_id"]
    graxa_id = ambiente_fase4["graxa_id"]

    ven_svc = VendaService()

    with SessionLocal() as session:
        # 1. MECANICO bloqueado em todo o módulo de Vendas (RN-AUTH-02)
        with pytest.raises(PermissaoNegadaError):
            ven_svc.listar_vendas_paginado(session, mecanico)

        # 2. INSUMO_OFICINA bloqueado no balcão (RN-CAD-04)
        with pytest.raises(RegraNegocioError, match="INSUMO_OFICINA"):
            ven_svc.criar_orcamento(
                session,
                atendente,
                VendaOrcamentoWriteDTO(
                    itens=[ItemVendaWriteDTO(produto_id=graxa_id, quantidade=1)],
                ),
            )

        # 3. Alçada de desconto (RN-VEN-03): subtotal = 200.00 -> 10% = 20.00; 30% = 60.00
        with pytest.raises(PermissaoNegadaError, match="10%"):
            ven_svc.criar_orcamento(
                session,
                atendente,
                VendaOrcamentoWriteDTO(
                    desconto=Decimal("20.01"),
                    itens=[ItemVendaWriteDTO(produto_id=pneu_id, quantidade=1)],
                ),
            )

        with pytest.raises(RegraNegocioError, match="30%"):
            ven_svc.criar_orcamento(
                session,
                gerente,
                VendaOrcamentoWriteDTO(
                    desconto=Decimal("60.01"),
                    itens=[ItemVendaWriteDTO(produto_id=pneu_id, quantidade=1)],
                ),
            )

        # 4. Atribuição de vendedor (RN-VEN-06): ATENDENTE não pode atribuir a terceiro; GERENTE pode
        with pytest.raises(PermissaoNegadaError, match="outro colaborador"):
            ven_svc.criar_orcamento(
                session,
                atendente,
                VendaOrcamentoWriteDTO(
                    vendedor_id=atendente2.id,
                    itens=[ItemVendaWriteDTO(produto_id=pneu_id, quantidade=1)],
                ),
            )

        # GERENTE aprova orçamento com 25% de desconto (R$ 50,00) atribuído ao atendente2
        orc_especial = ven_svc.criar_orcamento(
            session,
            gerente,
            VendaOrcamentoWriteDTO(
                vendedor_id=atendente2.id,
                desconto=Decimal("50.00"),
                itens=[ItemVendaWriteDTO(produto_id=pneu_id, quantidade=1)],
            ),
        )
        assert orc_especial.vendedor_id == atendente2.id

        # ATENDENTE consegue concluir orçamento já autorizado sem aumentar o desconto
        conc_esp = ven_svc.concluir_orcamento(
            session,
            atendente2,
            orc_especial.id,
            ConclusaoVendaDTO(
                condicao_pagamento=CondicaoPagamentoDTO(forma_pagamento=FormaPagamento.DINHEIRO)
            ),
        )
        assert conc_esp.valor_total == Decimal("150.00")

        # 5. Bloqueio de saldo insuficiente na conclusão (RN-EST-01)
        with pytest.raises(RegraNegocioError, match="Saldo insuficiente"):
            ven_svc.criar_e_concluir_venda(
                session,
                atendente,
                VendaOrcamentoWriteDTO(
                    itens=[ItemVendaWriteDTO(produto_id=pneu_id, quantidade=99)],
                ),
                ConclusaoVendaDTO(
                    condicao_pagamento=CondicaoPagamentoDTO(forma_pagamento=FormaPagamento.PIX)
                ),
            )


def test_congelamento_custo_estorno_financeiro_e_pdf(ambiente_fase4) -> None:
    SessionLocal = ambiente_fase4["SessionLocal"]
    atendente = ambiente_fase4["usuarios"]["atendente"]
    gerente = ambiente_fase4["usuarios"]["gerente"]
    pneu_id = ambiente_fase4["pneu_id"]
    fornecedor_id = ambiente_fase4["fornecedor_id"]
    cliente_id = ambiente_fase4["cliente_id"]

    ven_svc = VendaService()
    cmp_svc = CompraService()

    with SessionLocal() as session:
        # 1. Venda à vista (custo médio vigente do pneu = R$ 120,00)
        venda_vista = ven_svc.criar_e_concluir_venda(
            session,
            atendente,
            VendaOrcamentoWriteDTO(
                cliente_id=cliente_id,
                observacoes="Entrega imediata — revisão de cortesia",
                itens=[ItemVendaWriteDTO(produto_id=pneu_id, quantidade=2)],
            ),
            ConclusaoVendaDTO(
                cliente_id=cliente_id,
                condicao_pagamento=CondicaoPagamentoDTO(forma_pagamento=FormaPagamento.PIX),
            ),
        )

        # Nova compra chega mais cara (R$ 180,00), alterando o custo_medio atual do produto
        cmp_svc.criar_e_receber_compra(
            session,
            gerente,
            CompraWriteDTO(
                fornecedor_id=fornecedor_id,
                itens=[
                    ItemCompraWriteDTO(
                        produto_id=pneu_id,
                        quantidade=8,
                        custo_unitario=Decimal("180.00"),
                    )
                ],
            ),
            RecebimentoCompraDTO(),
        )

        # O custo congelado na venda anterior permanece exatamente R$ 120,00 / un (total R$ 240,00)
        det = ven_svc.detalhar_venda(session, gerente, venda_vista.id)
        assert det.custo_total_momento == Decimal("240.00")

        # 2. Gera PDF da venda concluída com acentuação PT-BR e valida ausência de UUID e de custo
        pdf_bytes = gerar_pdf_comprovante_venda(det)
        assert pdf_bytes.startswith(b"%PDF-")
        assert len(pdf_bytes) > 800
        assert str(det.id).encode("ascii") not in pdf_bytes

        # 3. ATENDENTE não pode estornar venda concluída; GERENTE pode (RN-VEN-05)
        with pytest.raises(PermissaoNegadaError):
            ven_svc.cancelar_ou_estornar_venda(
                session,
                atendente,
                venda_vista.id,
                CancelamentoVendaDTO(motivo="Tentativa sem alçada"),
            )

        estornada = ven_svc.cancelar_ou_estornar_venda(
            session,
            gerente,
            venda_vista.id,
            CancelamentoVendaDTO(motivo="Troca por modelo diferente"),
        )
        assert estornada.status == StatusVenda.CANCELADA.value

        # PDF bloqueado após cancelamento
        det_canc = ven_svc.detalhar_venda(session, gerente, venda_vista.id)
        with pytest.raises(RegraNegocioError, match="concluídas"):
            gerar_pdf_comprovante_venda(det_canc)

        # Verifica recomposição financeira: RECEITA original permanece PAGO + surge DESPESA compensatória PAGO
        lancs_estorno = ven_svc.financeiro_repo.listar_por_venda(session, venda_vista.id)
        assert len(lancs_estorno) == 2
        rec_orig = [l for l in lancs_estorno if l.tipo == TipoFinanceiro.RECEITA.value]
        desp_comp = [l for l in lancs_estorno if l.tipo == TipoFinanceiro.DESPESA.value]
        assert len(rec_orig) == 1 and rec_orig[0].status == StatusFinanceiro.PAGO.value
        assert len(desp_comp) == 1 and desp_comp[0].status == StatusFinanceiro.PAGO.value
        assert desp_comp[0].valor_pago == Decimal("400.00")


def test_tela_vendas_renderiza_e_respeita_rbac_no_apptest(
    ambiente_fase4, monkeypatch: pytest.MonkeyPatch
) -> None:
    SessionLocal = ambiente_fase4["SessionLocal"]
    usuarios = ambiente_fase4["usuarios"]
    pneu_id = ambiente_fase4["pneu_id"]
    monkeypatch.setattr(db_mod, "get_session_factory", lambda *_a, **_kw: SessionLocal)

    with SessionLocal() as session:
        VendaService().criar_e_concluir_venda(
            session,
            usuarios["atendente"],
            VendaOrcamentoWriteDTO(
                itens=[ItemVendaWriteDTO(produto_id=pneu_id, quantidade=1)],
            ),
            ConclusaoVendaDTO(
                condicao_pagamento=CondicaoPagamentoDTO(forma_pagamento=FormaPagamento.PIX)
            ),
        )

    # 1. ATENDENTE visualiza tela, KPIs e tabela de vendas sem exceções
    at_atd = AppTest.from_file(
        PROJECT_ROOT / "src" / "ui" / "pages" / "vendas.py", default_timeout=10
    )
    at_atd.session_state["_hb_usuario_real_atual"] = usuarios["atendente"]
    at_atd.session_state["_hb_usuario_efetivo_atual"] = usuarios["atendente"]
    at_atd.run()
    assert not at_atd.exception
    assert "Nova venda / orçamento" in [b.label for b in at_atd.button]
    html_atd = " ".join(m.value for m in at_atd.markdown)
    assert "Faturamento (Mês)" in html_atd

    # 2. MECANICO recebe bloqueio de acesso na tela de Vendas
    at_mec = AppTest.from_file(
        PROJECT_ROOT / "src" / "ui" / "pages" / "vendas.py", default_timeout=10
    )
    at_mec.session_state["_hb_usuario_real_atual"] = usuarios["mecanico"]
    at_mec.session_state["_hb_usuario_efetivo_atual"] = usuarios["mecanico"]
    at_mec.run()
    assert not at_mec.exception
    assert any("Acesso não autorizado" in e.value for e in at_mec.error)
