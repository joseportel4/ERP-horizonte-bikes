from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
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
    StatusOS,
    TipoFinanceiro,
    TipoItem,
    TipoMovimentacaoEstoque,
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
from src.schemas.financeiro import CondicaoPagamentoDTO
from src.schemas.oficina import (
    AberturaOSDTO,
    AtualizarDiagnosticoOSDTO,
    CancelamentoOSDTO,
    EntregaOSDTO,
    ItemPecaOSWriteDTO,
    ItemServicoOSWriteDTO,
    TransicaoStatusOSDTO,
)
from src.services.catalogo_service import CatalogoService
from src.services.cliente_service import ClienteService
from src.services.compra_service import CompraService
from src.services.estoque_service import EstoqueService
from src.services.exceptions import PermissaoNegadaError, RegraNegocioError
from src.services.fornecedor_service import FornecedorService
from src.services.os_service import OrdemServicoService
from src.utils.pdf_comprovantes import gerar_pdf_comprovante_os

CNPJ_FORNECEDOR_VALIDO = "11222333000181"
CPF_CLIENTE_1 = "52998224725"
CPF_CLIENTE_2 = "11144477735"


@pytest.fixture()
def ambiente_fase5():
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
                nome="Gerente Retaguarda",
                email="gerente@hb.com",
                perfil=PerfilUsuario.GERENTE.value,
            ),
            "atendente": Usuario(
                nome="Clara Recepção",
                email="clara@hb.com",
                perfil=PerfilUsuario.ATENDENTE.value,
            ),
            "mecanico": Usuario(
                nome="Roberto Mecânico",
                email="roberto@hb.com",
                perfil=PerfilUsuario.MECANICO.value,
            ),
        }
        session.add_all(usuarios.values())
        session.commit()

        cat_svc = CatalogoService()
        forn_svc = FornecedorService()
        cli_svc = ClienteService()
        cmp_svc = CompraService()

        cat_freios = cat_svc.criar_categoria(
            session,
            usuarios["gerente"],
            CategoriaProdutoWriteDTO(nome="Freios", descricao="Sistemas de frenagem"),
        )
        cat_insumos = cat_svc.criar_categoria(
            session,
            usuarios["gerente"],
            CategoriaProdutoWriteDTO(nome="Insumos de Oficina", descricao="Bancada"),
        )

        pastilha = cat_svc.criar_produto(
            session,
            usuarios["gerente"],
            ProdutoWriteDTO(
                categoria_id=cat_freios.id,
                sku="PAS-HID-001",
                nome="Pastilha de Freio Resina Shimano",
                tipo_item=TipoItem.REVENDA,
                unidade="PAR",
                preco_venda=Decimal("80.00"),
                estoque_minimo=4,
                localizacao="B2-01",
            ),
        )
        disco = cat_svc.criar_produto(
            session,
            usuarios["gerente"],
            ProdutoWriteDTO(
                categoria_id=cat_freios.id,
                sku="DIS-160-001",
                nome="Disco Rotor 160mm Inox",
                tipo_item=TipoItem.REVENDA,
                unidade="UN",
                preco_venda=Decimal("120.00"),
                estoque_minimo=2,
                localizacao="B2-02",
            ),
        )
        fluido = cat_svc.criar_produto(
            session,
            usuarios["gerente"],
            ProdutoWriteDTO(
                categoria_id=cat_insumos.id,
                sku="INS-OLE-001",
                nome="Óleo Mineral Hidráulico 1L",
                tipo_item=TipoItem.INSUMO_OFICINA,
                unidade="FRASCO",
                preco_venda=None,
                estoque_minimo=1,
                localizacao="BANCADA-02",
            ),
        )

        srv_revisao = cat_svc.criar_servico(
            session,
            usuarios["gerente"],
            ServicoWriteDTO(
                codigo="SRV-REV-002",
                nome="Revisão Geral Completa",
                descricao="Desmontagem, limpeza e regulagem fina",
                preco_base=Decimal("220.00"),
                tempo_estimado_min=180,
            ),
        )
        srv_sangria = cat_svc.criar_servico(
            session,
            usuarios["gerente"],
            ServicoWriteDTO(
                codigo="SRV-FRE-001",
                nome="Sangria de Freio Hidráulico",
                descricao="Troca de fluido e alinhamento",
                preco_base=Decimal("75.00"),
                tempo_estimado_min=40,
            ),
        )

        fornecedor = forn_svc.criar_fornecedor(
            session,
            usuarios["gerente"],
            FornecedorWriteDTO(
                razao_social="Importadora Bike Parts S/A",
                nome_fantasia="Bike Parts",
                cnpj_cpf=CNPJ_FORNECEDOR_VALIDO,
            ),
        )

        cmp_svc.criar_e_receber_compra(
            session,
            usuarios["gerente"],
            CompraWriteDTO(
                fornecedor_id=fornecedor.id,
                numero_nota="NF-2026-99",
                itens=[
                    ItemCompraWriteDTO(
                        produto_id=pastilha.id,
                        quantidade=10,
                        custo_unitario=Decimal("35.00"),
                    ),
                    ItemCompraWriteDTO(
                        produto_id=disco.id,
                        quantidade=5,
                        custo_unitario=Decimal("65.00"),
                    ),
                    ItemCompraWriteDTO(
                        produto_id=fluido.id,
                        quantidade=2,
                        custo_unitario=Decimal("90.00"),
                    ),
                ],
            ),
            RecebimentoCompraDTO(),
        )

        cliente1 = cli_svc.criar_cliente(
            session,
            usuarios["atendente"],
            ClienteWriteDTO(
                nome="Lucas Mendonça",
                cpf_cnpj=CPF_CLIENTE_1,
                telefone="87988887777",
            ),
        )
        bike1 = cli_svc.criar_bicicleta(
            session,
            usuarios["atendente"],
            BicicletaWriteDTO(
                cliente_id=cliente1.id,
                marca="Caloi",
                modelo="Explorer Comp",
                aro="29",
                cor="Grafite",
                numero_serie="CAL299876",
            ),
        )

        cliente2 = cli_svc.criar_cliente(
            session,
            usuarios["atendente"],
            ClienteWriteDTO(
                nome="Fernanda Rocha",
                cpf_cnpj=CPF_CLIENTE_2,
            ),
        )
        bike2 = cli_svc.criar_bicicleta(
            session,
            usuarios["atendente"],
            BicicletaWriteDTO(
                cliente_id=cliente2.id,
                marca="Sense",
                modelo="Impact Pro",
                aro="29",
                cor="Azul",
            ),
        )

    yield {
        "SessionLocal": SessionLocal,
        "usuarios": usuarios,
        "pastilha_id": pastilha.id,
        "disco_id": disco.id,
        "fluido_id": fluido.id,
        "srv_revisao_id": srv_revisao.id,
        "srv_sangria_id": srv_sangria.id,
        "cliente1_id": cliente1.id,
        "bike1_id": bike1.id,
        "cliente2_id": cliente2.id,
        "bike2_id": bike2.id,
    }


def test_fluxo_completo_os_estoque_baixado_sla_segregacao_e_pdf(ambiente_fase5) -> None:
    SessionLocal = ambiente_fase5["SessionLocal"]
    atendente = ambiente_fase5["usuarios"]["atendente"]
    mecanico = ambiente_fase5["usuarios"]["mecanico"]
    gerente = ambiente_fase5["usuarios"]["gerente"]

    os_svc = OrdemServicoService()
    est_svc = EstoqueService()

    with SessionLocal() as session:
        # 1. Segregação: MECANICO não pode abrir OS na recepção; ATENDENTE abre
        with pytest.raises(PermissaoNegadaError):
            os_svc.abrir_os(
                session,
                mecanico,
                AberturaOSDTO(
                    cliente_id=ambiente_fase5["cliente1_id"],
                    bicicleta_id=ambiente_fase5["bike1_id"],
                    mecanico_id=mecanico.id,
                    problema_relatado="Freio traseiro sem pressão e relação ruidosa",
                ),
            )

        # Valida vínculo bicicleta-cliente obrigatório (RN-OFI-02)
        with pytest.raises(RegraNegocioError, match="não pertence ao cliente"):
            os_svc.abrir_os(
                session,
                atendente,
                AberturaOSDTO(
                    cliente_id=ambiente_fase5["cliente1_id"],
                    bicicleta_id=ambiente_fase5["bike2_id"],
                    mecanico_id=mecanico.id,
                    problema_relatado="Revisão completa",
                ),
            )

        os_criada = os_svc.abrir_os(
            session,
            atendente,
            AberturaOSDTO(
                cliente_id=ambiente_fase5["cliente1_id"],
                bicicleta_id=ambiente_fase5["bike1_id"],
                mecanico_id=mecanico.id,
                problema_relatado="Freio traseiro borrachudo e revisão geral",
            ),
        )
        assert os_criada.codigo.startswith(f"OS-{date.today().year}-")
        assert os_criada.status == StatusOS.ABERTA.value

        # 2. MECANICO faz diagnóstico, orça 1 peça (pastilha) e envia p/ aprovação (sem baixar estoque!)
        os_svc.atualizar_dados_tecnicos(
            session,
            mecanico,
            os_criada.id,
            AtualizarDiagnosticoOSDTO(
                diagnostico_tecnico="Pastilha contaminada e necessidade de revisão geral + sangria",
            ),
        )
        os_svc.adicionar_peca(
            session,
            mecanico,
            os_criada.id,
            ItemPecaOSWriteDTO(produto_id=ambiente_fase5["pastilha_id"], quantidade=1),
        )
        os_svc.enviar_para_aprovacao(
            session,
            mecanico,
            os_criada.id,
            TransicaoStatusOSDTO(observacao="Orçamento enviado no WhatsApp"),
        )

        # Estoque permanece intacto (10 pares) e estoque_baixado == False
        saldo_orc = est_svc.listar_saldos_paginado(
            session, mecanico, busca="PAS-HID-001"
        )
        assert saldo_orc.itens[0].estoque_atual == 10
        det_orc = os_svc.detalhar_os(session, mecanico, os_criada.id)
        assert det_orc.pecas[0].estoque_baixado is False

        # 3. ATENDENTE registra aprovação do cliente -> entra em EM_MANUTENCAO e baixa pastilha na hora!
        os_manut = os_svc.aprovar_e_iniciar_manutencao(
            session,
            atendente,
            os_criada.id,
            TransicaoStatusOSDTO(observacao="Cliente aprovou orçamento"),
        )
        assert os_manut.status == StatusOS.EM_MANUTENCAO.value
        assert os_manut.aprovada_em is not None
        assert os_manut.iniciada_manutencao_em is not None

        saldo_manut = est_svc.listar_saldos_paginado(
            session, mecanico, busca="PAS-HID-001"
        )
        assert saldo_manut.itens[0].estoque_atual == 9

        # 4. RN-OFI-04: Tentar concluir manutenção (PRONTA) sem serviço de mão de obra falha!
        with pytest.raises(RegraNegocioError, match="ao menos 1 serviço"):
            os_svc.concluir_manutencao(session, mecanico, os_criada.id)

        # 5. Durante EM_MANUTENCAO: adicionar peça extra (disco) já baixa imediatamente;
        #    remover essa peça extra devolve ao estoque via ESTORNO_OS!
        os_com_disco = os_svc.adicionar_peca(
            session,
            mecanico,
            os_criada.id,
            ItemPecaOSWriteDTO(produto_id=ambiente_fase5["disco_id"], quantidade=1),
        )
        assert (
            est_svc.listar_saldos_paginado(session, mecanico, busca="DIS-160-001")
            .itens[0]
            .estoque_atual
            == 4
        )
        peca_disco = next(
            p for p in os_com_disco.pecas if p.produto_id == ambiente_fase5["disco_id"]
        )
        os_svc.remover_peca(session, mecanico, os_criada.id, peca_disco.id)
        assert (
            est_svc.listar_saldos_paginado(session, mecanico, busca="DIS-160-001")
            .itens[0]
            .estoque_atual
            == 5
        )
        movs_disco = est_svc.listar_movimentacoes_paginado(
            session, gerente, produto_id=ambiente_fase5["disco_id"]
        )
        tipos_mov_disco = [m.tipo for m in movs_disco.itens]
        assert TipoMovimentacaoEstoque.SAIDA_OS.value in tipos_mov_disco
        assert TipoMovimentacaoEstoque.ESTORNO_OS.value in tipos_mov_disco

        # 6. MECANICO adiciona serviço (Revisão R$ 220,00) e avança para PRONTA
        os_svc.adicionar_servico(
            session,
            mecanico,
            os_criada.id,
            ItemServicoOSWriteDTO(
                servico_id=ambiente_fase5["srv_revisao_id"], quantidade=1
            ),
        )
        # ATENDENTE não pode concluir bancada
        with pytest.raises(PermissaoNegadaError):
            os_svc.concluir_manutencao(session, atendente, os_criada.id)

        os_pronta = os_svc.concluir_manutencao(session, mecanico, os_criada.id)
        assert os_pronta.status == StatusOS.PRONTA.value
        assert os_pronta.pronta_em is not None
        assert os_pronta.valor_servicos == Decimal("220.00")
        assert os_pronta.valor_pecas == Decimal("80.00")
        assert os_pronta.valor_total == Decimal("300.00")

        # 7. RN-OFI-05: MECANICO estritamente bloqueado de realizar a entrega financeira (ENTREGUE)!
        with pytest.raises(PermissaoNegadaError):
            os_svc.entregar_e_faturar_os(
                session,
                mecanico,
                os_criada.id,
                EntregaOSDTO(
                    condicao_pagamento=CondicaoPagamentoDTO(forma_pagamento=FormaPagamento.PIX)
                ),
            )

        # PDF bloqueado antes de ENTREGUE
        det_pronta = os_svc.detalhar_os(session, atendente, os_criada.id)
        with pytest.raises(RegraNegocioError, match="entregues"):
            gerar_pdf_comprovante_os(det_pronta)

        # ATENDENTE realiza a entrega com R$ 20,00 de desconto (<10% sobre 300.00) em 2x no Cartão de Crédito
        os_entregue = os_svc.entregar_e_faturar_os(
            session,
            atendente,
            os_criada.id,
            EntregaOSDTO(
                desconto=Decimal("20.00"),
                condicao_pagamento=CondicaoPagamentoDTO(
                    total_parcelas=2,
                    primeiro_vencimento=date.today() + timedelta(days=30),
                    intervalo_dias=30,
                    forma_pagamento=FormaPagamento.CARTAO_CREDITO,
                ),
            ),
        )
        assert os_entregue.status == StatusOS.ENTREGUE.value
        assert os_entregue.valor_total == Decimal("280.00")
        assert os_entregue.entregue_por_id == atendente.id

        # Verifica Contas a Receber (origem OS, 2x de R$ 140,00 PENDENTE)
        lancs = os_svc.financeiro_repo.listar_por_os(session, os_criada.id)
        assert len(lancs) == 2
        assert all(
            l.origem == OrigemFinanceiro.OS.value
            and l.tipo == TipoFinanceiro.RECEITA.value
            and l.status == StatusFinanceiro.PENDENTE.value
            and l.valor_original == Decimal("140.00")
            for l in lancs
        )

        # Verifica sigilo de custo (ATENDENTE e MECANICO = None; GERENTE vê custo R$ 35,00 e margem R$ 245,00)
        assert os_svc.detalhar_os(session, atendente, os_criada.id).custo_pecas_congelado is None
        assert os_svc.detalhar_os(session, mecanico, os_criada.id).custo_pecas_congelado is None

        det_ger = os_svc.detalhar_os(session, gerente, os_criada.id)
        assert det_ger.custo_pecas_congelado == Decimal("35.00")
        assert det_ger.margem_bruta_os == Decimal("245.00")
        assert det_ger.tempo_estimado_total_min == 180

        # Verifica trilha completa de SLA em os_historico_status (5 eventos cronológicos)
        sequencia_status = [(h.status_anterior, h.status_novo) for h in det_ger.historico]
        assert sequencia_status == [
            (None, StatusOS.ABERTA.value),
            (StatusOS.ABERTA.value, StatusOS.AGUARDANDO_APROVACAO.value),
            (StatusOS.AGUARDANDO_APROVACAO.value, StatusOS.EM_MANUTENCAO.value),
            (StatusOS.EM_MANUTENCAO.value, StatusOS.PRONTA.value),
            (StatusOS.PRONTA.value, StatusOS.ENTREGUE.value),
        ]

        # Valida geração do PDF da OS entregue sem vazamento de UUID
        pdf_bytes = gerar_pdf_comprovante_os(det_ger)
        assert pdf_bytes.startswith(b"%PDF-")
        assert len(pdf_bytes) > 900
        assert str(det_ger.id).encode("ascii") not in pdf_bytes


def test_bloqueio_insumo_e_estornos_os_em_manutencao_e_entregue(ambiente_fase5) -> None:
    SessionLocal = ambiente_fase5["SessionLocal"]
    atendente = ambiente_fase5["usuarios"]["atendente"]
    mecanico = ambiente_fase5["usuarios"]["mecanico"]
    gerente = ambiente_fase5["usuarios"]["gerente"]

    os_svc = OrdemServicoService()
    est_svc = EstoqueService()

    with SessionLocal() as session:
        os1 = os_svc.abrir_os(
            session,
            atendente,
            AberturaOSDTO(
                cliente_id=ambiente_fase5["cliente1_id"],
                bicicleta_id=ambiente_fase5["bike1_id"],
                mecanico_id=mecanico.id,
                problema_relatado="Sangria de freio e troca de pastilhas",
            ),
        )

        # 1. Bloqueia inclusão de INSUMO_OFICINA em os_pecas (RN-CAD-04)
        with pytest.raises(RegraNegocioError, match="INSUMO_OFICINA"):
            os_svc.adicionar_peca(
                session,
                mecanico,
                os1.id,
                ItemPecaOSWriteDTO(produto_id=ambiente_fase5["fluido_id"], quantidade=1),
            )

        os_svc.adicionar_servico(
            session,
            mecanico,
            os1.id,
            ItemServicoOSWriteDTO(
                servico_id=ambiente_fase5["srv_sangria_id"], quantidade=2
            ),
        )
        os_svc.adicionar_peca(
            session,
            mecanico,
            os1.id,
            ItemPecaOSWriteDTO(produto_id=ambiente_fase5["pastilha_id"], quantidade=2),
        )
        os_svc.enviar_para_aprovacao(session, mecanico, os1.id)
        os_svc.aprovar_e_iniciar_manutencao(session, mecanico, os1.id)
        os_svc.concluir_manutencao(session, mecanico, os1.id)

        # Entrega à vista em PIX (gera título RECEITA PAGO de 150 + 160 = R$ 310,00)
        os_svc.entregar_e_faturar_os(
            session,
            atendente,
            os1.id,
            EntregaOSDTO(
                condicao_pagamento=CondicaoPagamentoDTO(forma_pagamento=FormaPagamento.PIX)
            ),
        )
        assert (
            est_svc.listar_saldos_paginado(session, gerente, busca="PAS-HID-001")
            .itens[0]
            .estoque_atual
            == 8
        )

        # ATENDENTE e MECANICO não podem estornar OS já em manutenção/entregue
        with pytest.raises(PermissaoNegadaError):
            os_svc.cancelar_ou_estornar_os(
                session,
                atendente,
                os1.id,
                CancelamentoOSDTO(motivo="Sem permissão de estorno"),
            )

        # GERENTE estorna a OS entregue: devolve 2 pastilhas ao estoque e cria DESPESA compensatória PAGO
        estornada = os_svc.cancelar_ou_estornar_os(
            session,
            gerente,
            os1.id,
            CancelamentoOSDTO(motivo="Cancelamento administrativo acordado"),
        )
        assert estornada.status == StatusOS.CANCELADA.value
        assert (
            est_svc.listar_saldos_paginado(session, gerente, busca="PAS-HID-001")
            .itens[0]
            .estoque_atual
            == 10
        )

        lancs = os_svc.financeiro_repo.listar_por_os(session, os1.id)
        assert len(lancs) == 2
        assert any(
            l.tipo == TipoFinanceiro.RECEITA.value and l.status == StatusFinanceiro.PAGO.value
            for l in lancs
        )
        assert any(
            l.tipo == TipoFinanceiro.DESPESA.value
            and l.origem == OrigemFinanceiro.OS.value
            and l.status == StatusFinanceiro.PAGO.value
            and l.valor_pago == Decimal("310.00")
            for l in lancs
        )


def test_tela_oficina_renderiza_para_recepcao_e_bancada_no_apptest(
    ambiente_fase5, monkeypatch: pytest.MonkeyPatch
) -> None:
    SessionLocal = ambiente_fase5["SessionLocal"]
    usuarios = ambiente_fase5["usuarios"]
    monkeypatch.setattr(db_mod, "get_session_factory", lambda *_a, **_kw: SessionLocal)

    with SessionLocal() as session:
        OrdemServicoService().abrir_os(
            session,
            usuarios["atendente"],
            AberturaOSDTO(
                cliente_id=ambiente_fase5["cliente1_id"],
                bicicleta_id=ambiente_fase5["bike1_id"],
                mecanico_id=usuarios["mecanico"].id,
                problema_relatado="Regulagem completa de marchas",
            ),
        )

    # 1. ATENDENTE visualiza botão "Nova Ordem de Serviço" e receita do mês na faixa
    at_atd = AppTest.from_file(
        PROJECT_ROOT / "src" / "ui" / "pages" / "oficina.py", default_timeout=10
    )
    at_atd.session_state["_hb_usuario_real_atual"] = usuarios["atendente"]
    at_atd.session_state["_hb_usuario_efetivo_atual"] = usuarios["atendente"]
    at_atd.run()
    assert not at_atd.exception
    assert "Nova Ordem de Serviço" in [b.label for b in at_atd.button]

    # 2. MECANICO visualiza fila da oficina, mas NÃO vê o botão de abertura comercial "Nova Ordem de Serviço"
    at_mec = AppTest.from_file(
        PROJECT_ROOT / "src" / "ui" / "pages" / "oficina.py", default_timeout=10
    )
    at_mec.session_state["_hb_usuario_real_atual"] = usuarios["mecanico"]
    at_mec.session_state["_hb_usuario_efetivo_atual"] = usuarios["mecanico"]
    at_mec.run()
    assert not at_mec.exception
    assert "Nova Ordem de Serviço" not in [b.label for b in at_mec.button]
