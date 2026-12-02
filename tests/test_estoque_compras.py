from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from streamlit.testing.v1 import AppTest

import src.config.database as db_mod
from src.config.database import PROJECT_ROOT
from src.models import (
    Base,
    FormaPagamento,
    OrigemFinanceiro,
    PerfilUsuario,
    StatusCompra,
    StatusFinanceiro,
    TipoFinanceiro,
    TipoItem,
    TipoMovimentacaoEstoque,
    Usuario,
)
from src.schemas.cadastros import (
    CategoriaProdutoWriteDTO,
    FornecedorWriteDTO,
    ProdutoWriteDTO,
)
from src.schemas.compras import (
    CancelamentoCompraDTO,
    CompraWriteDTO,
    ItemCompraWriteDTO,
    RecebimentoCompraDTO,
)
from src.schemas.estoque import AjusteInventarioWriteDTO, ConsumoOficinaWriteDTO
from src.schemas.financeiro import CondicaoPagamentoDTO
from src.services.catalogo_service import CatalogoService
from src.services.compra_service import CompraService
from src.services.estoque_service import EstoqueService
from src.services.exceptions import PermissaoNegadaError, RegraNegocioError
from src.services.financeiro_service import calcular_parcelas_exatas
from src.services.fornecedor_service import FornecedorService

CNPJ_FORNECEDOR_VALIDO = "11222333000181"


@pytest.fixture()
def ambiente_fase3():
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
                nome="Gerente Backoffice",
                email="gerente@hb.com",
                perfil=PerfilUsuario.GERENTE.value,
            ),
            "atendente": Usuario(
                nome="Atendente Balcão",
                email="atendente@hb.com",
                perfil=PerfilUsuario.ATENDENTE.value,
            ),
            "mecanico": Usuario(
                nome="Mecânico Chefe",
                email="mecanico@hb.com",
                perfil=PerfilUsuario.MECANICO.value,
            ),
        }
        session.add_all(usuarios.values())
        session.commit()

        cat_svc = CatalogoService()
        forn_svc = FornecedorService()

        cat_pecas = cat_svc.criar_categoria(
            session,
            usuarios["gerente"],
            CategoriaProdutoWriteDTO(nome="Transmissão", descricao="Relação"),
        )
        cat_insumos = cat_svc.criar_categoria(
            session,
            usuarios["gerente"],
            CategoriaProdutoWriteDTO(nome="Insumos de Oficina", descricao="Bancada"),
        )

        prod_corrente = cat_svc.criar_produto(
            session,
            usuarios["gerente"],
            ProdutoWriteDTO(
                categoria_id=cat_pecas.id,
                sku="COR-12V-001",
                nome="Corrente Shimano 12v",
                tipo_item=TipoItem.REVENDA,
                unidade="UN",
                preco_venda=Decimal("249.90"),
                estoque_minimo=5,
                localizacao="A1-01",
            ),
        )
        prod_graxa = cat_svc.criar_produto(
            session,
            usuarios["gerente"],
            ProdutoWriteDTO(
                categoria_id=cat_insumos.id,
                sku="INS-GRX-500",
                nome="Graxa Sintética Pote 500g",
                tipo_item=TipoItem.INSUMO_OFICINA,
                unidade="POTE",
                estoque_minimo=2,
                localizacao="ALM-02",
            ),
        )
        fornecedor = forn_svc.criar_fornecedor(
            session,
            usuarios["gerente"],
            FornecedorWriteDTO(
                razao_social="Distribuidora Pedal Brasil Ltda",
                nome_fantasia="Pedal Brasil",
                cnpj_cpf=CNPJ_FORNECEDOR_VALIDO,
                telefone="87999998888",
            ),
        )

        yield {
            "session": session,
            "SessionLocal": SessionLocal,
            "usuarios": usuarios,
            "fornecedor": fornecedor,
            "corrente": prod_corrente,
            "graxa": prod_graxa,
        }


def test_divisao_exata_de_parcelas_sem_perda_de_centavos() -> None:
    venc1 = date(2026, 12, 10)
    condicao = CondicaoPagamentoDTO(
        total_parcelas=3,
        primeiro_vencimento=venc1,
        intervalo_dias=30,
        forma_pagamento=FormaPagamento.BOLETO,
    )
    parcelas = calcular_parcelas_exatas(Decimal("100.00"), condicao)

    assert len(parcelas) == 3
    assert [p.valor_original for p in parcelas] == [
        Decimal("33.34"),
        Decimal("33.33"),
        Decimal("33.33"),
    ]
    assert sum(p.valor_original for p in parcelas) == Decimal("100.00")
    assert [p.data_vencimento for p in parcelas] == [
        venc1,
        venc1 + timedelta(days=30),
        venc1 + timedelta(days=60),
    ]

    with pytest.raises(RegraNegocioError, match="insuficiente"):
        calcular_parcelas_exatas(
            Decimal("0.02"),
            CondicaoPagamentoDTO(
                total_parcelas=3,
                primeiro_vencimento=venc1,
                intervalo_dias=30,
            ),
        )


def test_fluxo_compra_custo_medio_ponderado_atalho_imediato_e_contas_pagar(
    ambiente_fase3,
) -> None:
    session: Session = ambiente_fase3["session"]
    gerente = ambiente_fase3["usuarios"]["gerente"]
    fornecedor = ambiente_fase3["fornecedor"]
    corrente = ambiente_fase3["corrente"]
    graxa = ambiente_fase3["graxa"]

    cmp_svc = CompraService()
    est_svc = EstoqueService()

    # 1. Cria pedido em aberto (não deve alterar estoque nem gerar financeiro)
    compra1 = cmp_svc.criar_pedido_compra(
        session,
        gerente,
        CompraWriteDTO(
            fornecedor_id=fornecedor.id,
            data_emissao=date(2026, 12, 1),
            itens=[
                ItemCompraWriteDTO(
                    produto_id=corrente.id,
                    quantidade=10,
                    custo_unitario=Decimal("40.00"),
                )
            ],
        ),
    )
    assert compra1.codigo == "CP-2026-0001"
    assert compra1.status == StatusCompra.ABERTA.value
    assert compra1.valor_total == Decimal("400.00")

    det_aberta = cmp_svc.detalhar_compra(session, gerente, compra1.id)
    assert len(det_aberta.parcelas) == 0
    session.refresh(corrente)
    assert corrente.estoque_atual == 0
    assert corrente.custo_medio == Decimal("0.00")

    # 2. Recebe a compra 1 em 2 parcelas -> entra estoque + custo médio = 40.00 + 2 títulos PENDENTE
    compra1_rec = cmp_svc.receber_compra(
        session,
        gerente,
        compra1.id,
        RecebimentoCompraDTO(
            numero_nota="NF-1001",
            condicao_pagamento=CondicaoPagamentoDTO(
                total_parcelas=2,
                primeiro_vencimento=date(2026, 12, 31),
                intervalo_dias=30,
                forma_pagamento=FormaPagamento.BOLETO,
            ),
        ),
    )
    assert compra1_rec.status == StatusCompra.RECEBIDA.value
    assert compra1_rec.numero_nota == "NF-1001"

    session.refresh(corrente)
    assert corrente.estoque_atual == 10
    assert corrente.custo_medio == Decimal("40.00")

    det_rec1 = cmp_svc.detalhar_compra(session, gerente, compra1.id)
    assert len(det_rec1.parcelas) == 2
    assert all(p.status == StatusFinanceiro.PENDENTE.value for p in det_rec1.parcelas)
    assert sum(p.valor_original for p in det_rec1.parcelas) == Decimal("400.00")

    # RN-CMP-04: bloqueia edição após recebimento
    with pytest.raises(RegraNegocioError, match="não podem ser editadas"):
        cmp_svc.atualizar_pedido_aberto(
            session,
            gerente,
            compra1.id,
            CompraWriteDTO(
                fornecedor_id=fornecedor.id,
                itens=[
                    ItemCompraWriteDTO(
                        produto_id=corrente.id,
                        quantidade=5,
                        custo_unitario=Decimal("40.00"),
                    )
                ],
            ),
        )

    # 3. Compra 2 via atalho "Salvar e já confirmar recebimento" (10 correntes @ 60.00 + 4 graxas @ 35.00 = 740.00 em 3x)
    compra2 = cmp_svc.criar_e_receber_compra(
        session,
        gerente,
        CompraWriteDTO(
            fornecedor_id=fornecedor.id,
            numero_nota="NF-1002",
            data_emissao=date(2026, 12, 2),
            itens=[
                ItemCompraWriteDTO(
                    produto_id=corrente.id,
                    quantidade=10,
                    custo_unitario=Decimal("60.00"),
                ),
                ItemCompraWriteDTO(
                    produto_id=graxa.id,
                    quantidade=4,
                    custo_unitario=Decimal("35.00"),
                ),
            ],
        ),
        RecebimentoCompraDTO(
            condicao_pagamento=CondicaoPagamentoDTO(
                total_parcelas=3,
                primeiro_vencimento=date(2026, 12, 15),
                intervalo_dias=30,
            )
        ),
    )
    assert compra2.codigo == "CP-2026-0002"
    assert compra2.status == StatusCompra.RECEBIDA.value
    assert compra2.valor_total == Decimal("740.00")

    session.refresh(corrente)
    session.refresh(graxa)
    # Custo médio ponderado: (10*40 + 10*60) / 20 = 50.00
    assert corrente.estoque_atual == 20
    assert corrente.custo_medio == Decimal("50.00")
    assert graxa.estoque_atual == 4
    assert graxa.custo_medio == Decimal("35.00")

    det_rec2 = cmp_svc.detalhar_compra(session, gerente, compra2.id)
    assert [p.valor_original for p in det_rec2.parcelas] == [
        Decimal("246.68"),
        Decimal("246.66"),
        Decimal("246.66"),
    ]

    movs = est_svc.listar_movimentacoes_paginado(session, gerente)
    assert movs.total == 3
    assert all(m.origem_rotulo.startswith("Compra CP-2026-") for m in movs.itens)


def test_consumo_oficina_ajustes_trava_saldo_negativo_e_sigilo_custo(
    ambiente_fase3,
) -> None:
    session: Session = ambiente_fase3["session"]
    gerente = ambiente_fase3["usuarios"]["gerente"]
    atendente = ambiente_fase3["usuarios"]["atendente"]
    mecanico = ambiente_fase3["usuarios"]["mecanico"]
    corrente = ambiente_fase3["corrente"]
    graxa = ambiente_fase3["graxa"]

    est_svc = EstoqueService()

    # Ajuste inicial sem custo em item nunca comprado deve ser recusado
    with pytest.raises(RegraNegocioError, match="custo médio histórico"):
        est_svc.registrar_ajuste_inventario(
            session,
            gerente,
            AjusteInventarioWriteDTO(
                produto_id=graxa.id,
                tipo="AJUSTE_ENTRADA",
                quantidade=3,
                motivo="Carga inicial do almoxarifado",
            ),
        )

    # Ajuste de entrada com custo informado funciona para GERENTE
    est_svc.registrar_ajuste_inventario(
        session,
        gerente,
        AjusteInventarioWriteDTO(
            produto_id=graxa.id,
            tipo="AJUSTE_ENTRADA",
            quantidade=3,
            motivo="Carga inicial do almoxarifado",
            custo_unitario=Decimal("32.00"),
        ),
    )
    est_svc.registrar_ajuste_inventario(
        session,
        gerente,
        AjusteInventarioWriteDTO(
            produto_id=corrente.id,
            tipo="AJUSTE_ENTRADA",
            quantidade=2,
            motivo="Sobra de inventário inicial",
            custo_unitario=Decimal("45.00"),
        ),
    )

    # ATENDENTE e MECANICO não podem ajustar inventário (RN-EST-03)
    for perfil_sem_alcada in (atendente, mecanico):
        with pytest.raises(PermissaoNegadaError):
            est_svc.registrar_ajuste_inventario(
                session,
                perfil_sem_alcada,
                AjusteInventarioWriteDTO(
                    produto_id=corrente.id,
                    tipo="AJUSTE_SAIDA",
                    quantidade=1,
                    motivo="Tentativa não autorizada",
                ),
            )

    # ATENDENTE não pode requisitar insumo de oficina
    with pytest.raises(PermissaoNegadaError):
        est_svc.requisitar_insumo_oficina(
            session,
            atendente,
            ConsumoOficinaWriteDTO(
                produto_id=graxa.id,
                quantidade=1,
                motivo="Bancada 01",
            ),
        )

    # MECANICO não pode requisitar peça de REVENDA como consumo de bancada (RN-EST-05)
    with pytest.raises(RegraNegocioError, match="REVENDA"):
        est_svc.requisitar_insumo_oficina(
            session,
            mecanico,
            ConsumoOficinaWriteDTO(
                produto_id=corrente.id,
                quantidade=1,
                motivo="Bancada 01",
            ),
        )

    # MECANICO requisita 1 pote de graxa válido -> baixa saldo e registra custo médio no ledger
    mov_insumo = est_svc.requisitar_insumo_oficina(
        session,
        mecanico,
        ConsumoOficinaWriteDTO(
            produto_id=graxa.id,
            quantidade=1,
            motivo="Abertura de pote na Bancada 01",
        ),
    )
    assert mov_insumo.tipo == TipoMovimentacaoEstoque.CONSUMO_OFICINA.value
    assert mov_insumo.saldo_anterior == 3
    assert mov_insumo.saldo_posterior == 2
    assert mov_insumo.custo_unitario == Decimal("32.00")

    # RN-EST-01: bloqueio de saldo negativo
    with pytest.raises(RegraNegocioError, match="Saldo insuficiente"):
        est_svc.requisitar_insumo_oficina(
            session,
            mecanico,
            ConsumoOficinaWriteDTO(
                produto_id=graxa.id,
                quantidade=5,
                motivo="Tentativa acima do disponível",
            ),
        )

    # RN-AUTH-02: Sigilo de custo para ATENDENTE e MECANICO vs visibilidade para GERENTE
    resumo_ger = est_svc.obter_resumo(session, gerente)
    resumo_atd = est_svc.obter_resumo(session, atendente)
    assert resumo_ger.valor_total_estoque == Decimal("154.00")  # (2*32) + (2*45)
    assert resumo_atd.valor_total_estoque is None

    saldos_mec = est_svc.listar_saldos_paginado(session, mecanico)
    assert all(s.custo_medio is None and s.valor_total_item is None for s in saldos_mec.itens)

    movs_atd = est_svc.listar_movimentacoes_paginado(session, atendente)
    assert all(m.custo_unitario is None for m in movs_atd.itens)


def test_estorno_compra_valida_saldo_e_aplica_compensacao_financeira_opcao_a(
    ambiente_fase3,
) -> None:
    session: Session = ambiente_fase3["session"]
    gerente = ambiente_fase3["usuarios"]["gerente"]
    atendente = ambiente_fase3["usuarios"]["atendente"]
    fornecedor = ambiente_fase3["fornecedor"]
    corrente = ambiente_fase3["corrente"]

    cmp_svc = CompraService()
    est_svc = EstoqueService()

    # Compra inicial: 10 un @ 40.00
    cmp_svc.criar_e_receber_compra(
        session,
        gerente,
        CompraWriteDTO(
            fornecedor_id=fornecedor.id,
            itens=[
                ItemCompraWriteDTO(
                    produto_id=corrente.id,
                    quantidade=10,
                    custo_unitario=Decimal("40.00"),
                )
            ],
        ),
        RecebimentoCompraDTO(
            condicao_pagamento=CondicaoPagamentoDTO(total_parcelas=1)
        ),
    )

    # Segunda compra: 10 un @ 60.00 em 3 parcelas de R$ 200,00 (total R$ 600,00)
    compra_alvo = cmp_svc.criar_e_receber_compra(
        session,
        gerente,
        CompraWriteDTO(
            fornecedor_id=fornecedor.id,
            itens=[
                ItemCompraWriteDTO(
                    produto_id=corrente.id,
                    quantidade=10,
                    custo_unitario=Decimal("60.00"),
                )
            ],
        ),
        RecebimentoCompraDTO(
            condicao_pagamento=CondicaoPagamentoDTO(
                total_parcelas=3,
                primeiro_vencimento=date.today(),
                intervalo_dias=30,
                forma_pagamento=FormaPagamento.PIX,
            )
        ),
    )
    session.refresh(corrente)
    assert corrente.estoque_atual == 20
    assert corrente.custo_medio == Decimal("50.00")

    # Simula que a 1ª parcela (R$ 200,00) já foi paga no Financeiro
    lancamentos = cmp_svc.financeiro_repo.listar_por_compra(session, compra_alvo.id)
    assert len(lancamentos) == 3
    lancamentos[0].status = StatusFinanceiro.PAGO.value
    lancamentos[0].valor_pago = Decimal("200.00")
    lancamentos[0].data_pagamento = date.today()
    lancamentos[0].forma_pagamento = FormaPagamento.PIX.value
    lancamentos[0].baixado_por_id = gerente.id
    session.commit()

    # ATENDENTE não tem permissão para estornar
    with pytest.raises(PermissaoNegadaError):
        cmp_svc.cancelar_ou_estornar_compra(
            session,
            atendente,
            compra_alvo.id,
            CancelamentoCompraDTO(motivo="Sem alçada"),
        )

    # Se o estoque cair abaixo de 10 un, o estorno deve ser bloqueado atomicamente (RN-CMP-04)
    est_svc.registrar_ajuste_inventario(
        session,
        gerente,
        AjusteInventarioWriteDTO(
            produto_id=corrente.id,
            tipo="AJUSTE_SAIDA",
            quantidade=15,
            motivo="Baixa para simular falta de saldo no estorno",
        ),
    )
    with pytest.raises(RegraNegocioError, match="Estorno bloqueado"):
        cmp_svc.cancelar_ou_estornar_compra(
            session,
            gerente,
            compra_alvo.id,
            CancelamentoCompraDTO(motivo="Devolução sem saldo"),
        )

    # Recompõe 5 unidades para ter exatamente 10 disponíveis e executa o estorno (Opção A)
    est_svc.registrar_ajuste_inventario(
        session,
        gerente,
        AjusteInventarioWriteDTO(
            produto_id=corrente.id,
            tipo="AJUSTE_ENTRADA",
            quantidade=5,
            motivo="Recomposição para devolução ao fornecedor",
            custo_unitario=Decimal("50.00"),
        ),
    )

    estornada = cmp_svc.cancelar_ou_estornar_compra(
        session,
        gerente,
        compra_alvo.id,
        CancelamentoCompraDTO(motivo="Mercadoria devolvida ao fornecedor"),
    )
    assert estornada.status == StatusCompra.CANCELADA.value

    session.refresh(corrente)
    assert corrente.estoque_atual == 0

    lanc_pos = cmp_svc.financeiro_repo.listar_por_compra(session, compra_alvo.id)
    assert len(lanc_pos) == 4
    # Parcela 1 continua PAGO (RN-GER-01), parcelas 2 e 3 viram CANCELADO, e surge 1 RECEITA compensatória PAGO de R$ 200,00
    despesas_pagas = [
        l
        for l in lanc_pos
        if l.tipo == TipoFinanceiro.DESPESA.value
        and l.status == StatusFinanceiro.PAGO.value
    ]
    despesas_canceladas = [
        l
        for l in lanc_pos
        if l.tipo == TipoFinanceiro.DESPESA.value
        and l.status == StatusFinanceiro.CANCELADO.value
    ]
    receitas_compensatorias = [
        l
        for l in lanc_pos
        if l.tipo == TipoFinanceiro.RECEITA.value
        and l.origem == OrigemFinanceiro.COMPRA.value
        and l.status == StatusFinanceiro.PAGO.value
    ]

    assert len(despesas_pagas) == 1
    assert len(despesas_canceladas) == 2
    assert len(receitas_compensatorias) == 1
    assert receitas_compensatorias[0].valor_pago == Decimal("200.00")


def test_telas_estoque_e_compras_respeitam_rbac_no_apptest(
    ambiente_fase3, monkeypatch: pytest.MonkeyPatch
) -> None:
    SessionLocal = ambiente_fase3["SessionLocal"]
    usuarios = ambiente_fase3["usuarios"]
    monkeypatch.setattr(db_mod, "get_session_factory", lambda *_a, **_kw: SessionLocal)

    # 1. Estoque para GERENTE exibe indicador "Valor em Estoque"
    at_est_ger = AppTest.from_file(
        PROJECT_ROOT / "src" / "ui" / "pages" / "estoque.py", default_timeout=10
    )
    at_est_ger.session_state["_hb_usuario_real_atual"] = usuarios["gerente"]
    at_est_ger.session_state["_hb_usuario_efetivo_atual"] = usuarios["gerente"]
    at_est_ger.run()
    assert not at_est_ger.exception
    html_ger = " ".join(m.value for m in at_est_ger.markdown)
    assert "Valor em Estoque" in html_ger

    # 2. Estoque para MECANICO oculta "Valor em Estoque" e exibe botão de requisição de insumo
    at_est_mec = AppTest.from_file(
        PROJECT_ROOT / "src" / "ui" / "pages" / "estoque.py", default_timeout=10
    )
    at_est_mec.session_state["_hb_usuario_real_atual"] = usuarios["mecanico"]
    at_est_mec.session_state["_hb_usuario_efetivo_atual"] = usuarios["mecanico"]
    at_est_mec.run()
    assert not at_est_mec.exception
    html_mec = " ".join(m.value for m in at_est_mec.markdown)
    assert "Valor em Estoque" not in html_mec
    botoes_mec = [b.label for b in at_est_mec.button]
    assert "Requisitar insumo p/ bancada" in botoes_mec
    assert "Ajuste de inventário" not in botoes_mec

    # 3. Compras para GERENTE renderiza normalmente; para ATENDENTE bloqueia acesso
    at_cmp_ger = AppTest.from_file(
        PROJECT_ROOT / "src" / "ui" / "pages" / "compras.py", default_timeout=10
    )
    at_cmp_ger.session_state["_hb_usuario_real_atual"] = usuarios["gerente"]
    at_cmp_ger.session_state["_hb_usuario_efetivo_atual"] = usuarios["gerente"]
    at_cmp_ger.run()
    assert not at_cmp_ger.exception
    assert "Novo pedido de compra" in [b.label for b in at_cmp_ger.button]

    at_cmp_atd = AppTest.from_file(
        PROJECT_ROOT / "src" / "ui" / "pages" / "compras.py", default_timeout=10
    )
    at_cmp_atd.session_state["_hb_usuario_real_atual"] = usuarios["atendente"]
    at_cmp_atd.session_state["_hb_usuario_efetivo_atual"] = usuarios["atendente"]
    at_cmp_atd.run()
    assert not at_cmp_atd.exception
    assert any("Acesso não autorizado" in e.value for e in at_cmp_atd.error)
