from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from src.models import (
    Base,
    Compra,
    LancamentoFinanceiro,
    MovimentacaoEstoque,
    OrdemServico,
    PerfilUsuario,
    Produto,
    StatusCompra,
    StatusFinanceiro,
    StatusOS,
    StatusVenda,
    TipoMovimentacaoEstoque,
    Usuario,
    Venda,
)
from src.models.base import hoje_referencia, relogio_simulado, utc_now
from src.services.financeiro_service import FinanceiroService
from src.services.seed_historico_service import SeedHistoricoService


@pytest.fixture()
def db_session() -> Session:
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
        yield session


def test_relogio_simulado_fixa_e_restaura_mesmo_com_excecao() -> None:
    alvo = datetime(2026, 7, 15, 13, 30, tzinfo=timezone.utc)
    antes = utc_now()
    assert antes.year >= 2026

    with relogio_simulado(alvo):
        assert utc_now() == alvo
        assert hoje_referencia() == date(2026, 7, 15)

    assert utc_now() != alvo

    with pytest.raises(RuntimeError, match="erro simulado"):
        with relogio_simulado(alvo):
            assert utc_now() == alvo
            raise RuntimeError("erro simulado")

    assert utc_now() != alvo


def test_carga_historica_6_meses_integra_todos_modulos_e_e_idempotente(
    db_session: Session,
) -> None:
    hoje_ref = date.today()
    svc = SeedHistoricoService()

    res1 = svc.executar_carga_completa(
        db_session,
        referencia_hoje=hoje_ref,
        contas_admin=[
            ("Aluno Desenvolvedor", "aluno@ufape.edu.br"),
            ("Prof. Assuero", "prof@ufape.edu.br"),
        ],
    )
    assert res1.ja_populado is False
    assert res1.usuarios_garantidos == 2
    assert res1.clientes >= 20
    assert res1.bicicletas >= 26
    assert res1.fornecedores == 5
    assert res1.produtos == 22
    assert res1.servicos == 8
    assert res1.compras >= 15
    assert res1.vendas >= 40
    assert res1.ordens_servico >= 30
    assert res1.movimentacoes_estoque >= 150
    assert res1.lancamentos_financeiros >= 100

    # 1. Governança de usuários: 4 perfis ativos + conta inativa histórica (RN-CAD-01)
    usuarios = list(db_session.execute(select(Usuario)).scalars().all())
    perfis_ativos = {u.perfil for u in usuarios if u.ativo}
    assert perfis_ativos == {
        PerfilUsuario.ADMIN.value,
        PerfilUsuario.GERENTE.value,
        PerfilUsuario.ATENDENTE.value,
        PerfilUsuario.MECANICO.value,
    }
    assert any(not u.ativo for u in usuarios)
    prof = next(u for u in usuarios if u.email == "prof@ufape.edu.br")
    assert prof.perfil == PerfilUsuario.ADMIN.value and prof.ativo

    # 2. Estoque: saldo sempre >= 0, itens críticos/zerado e todos os tipos no ledger
    produtos = list(db_session.execute(select(Produto)).scalars().all())
    assert all(p.estoque_atual >= 0 for p in produtos)
    assert any(p.estoque_atual == 0 for p in produtos)
    assert any(0 < p.estoque_atual <= p.estoque_minimo for p in produtos)

    tipos_mov = set(
        db_session.execute(select(MovimentacaoEstoque.tipo).distinct()).scalars().all()
    )
    assert {
        TipoMovimentacaoEstoque.ENTRADA_COMPRA.value,
        TipoMovimentacaoEstoque.SAIDA_VENDA.value,
        TipoMovimentacaoEstoque.SAIDA_OS.value,
        TipoMovimentacaoEstoque.CONSUMO_OFICINA.value,
        TipoMovimentacaoEstoque.AJUSTE_ENTRADA.value,
        TipoMovimentacaoEstoque.AJUSTE_SAIDA.value,
        TipoMovimentacaoEstoque.ESTORNO_COMPRA.value,
        TipoMovimentacaoEstoque.ESTORNO_VENDA.value,
        TipoMovimentacaoEstoque.ESTORNO_OS.value,
    }.issubset(tipos_mov)

    # 3. Compras e Vendas: cobertura completa de status + custo congelado > 0
    status_cmp = set(db_session.execute(select(Compra.status).distinct()).scalars().all())
    assert status_cmp == {
        StatusCompra.ABERTA.value,
        StatusCompra.RECEBIDA.value,
        StatusCompra.CANCELADA.value,
    }

    vendas = list(db_session.execute(select(Venda)).scalars().all())
    status_ven = {v.status for v in vendas}
    assert status_ven == {
        StatusVenda.ORCAMENTO.value,
        StatusVenda.CONCLUIDA.value,
        StatusVenda.CANCELADA.value,
    }
    vendas_concluidas = [v for v in vendas if v.status == StatusVenda.CONCLUIDA.value]
    assert any(v.cliente_id is None for v in vendas_concluidas)
    assert any(v.cliente_id is not None for v in vendas_concluidas)
    assert all(
        it.custo_unitario_momento > Decimal("0.00")
        for v in vendas_concluidas
        for it in v.itens
    )

    # 4. Oficina (OS): todos os 6 status presentes e trilha cronológica válida de SLA
    ordens = list(db_session.execute(select(OrdemServico)).scalars().all())
    assert {o.status for o in ordens} == {s.value for s in StatusOS}
    os_entregues = [o for o in ordens if o.status == StatusOS.ENTREGUE.value]
    assert len(os_entregues) >= 25
    for o in os_entregues:
        assert o.aprovada_em is not None
        assert o.iniciada_manutencao_em is not None
        assert o.pronta_em is not None
        assert o.entregue_em is not None
        assert o.criado_em <= o.aprovada_em <= o.iniciada_manutencao_em <= o.pronta_em <= o.entregue_em
        assert len(o.historico_status) >= 5

    # 5. Financeiro: 4 origens conciliadas, série multi-mês, vencidos e variação de baixa (RN-FIN-03/04)
    lancamentos = list(db_session.execute(select(LancamentoFinanceiro)).scalars().all())
    assert any(
        l.status == StatusFinanceiro.PENDENTE.value and l.data_vencimento < hoje_ref
        for l in lancamentos
    )
    assert any(
        l.status == StatusFinanceiro.PENDENTE.value and l.data_vencimento >= hoje_ref
        for l in lancamentos
    )
    assert any(
        l.status == StatusFinanceiro.PAGO.value
        and l.valor_pago is not None
        and l.valor_pago > l.valor_original
        for l in lancamentos
    )
    assert any(
        l.status == StatusFinanceiro.PAGO.value
        and l.valor_pago is not None
        and l.valor_pago < l.valor_original
        for l in lancamentos
    )

    fluxo = FinanceiroService().obter_fluxo_caixa(
        db_session,
        prof,
        data_inicial=hoje_ref - timedelta(days=180),
        data_final=hoje_ref + timedelta(days=60),
        agrupamento="MENSAL",
    )
    assert len(fluxo.serie_temporal) >= 6
    origens_ativas = {
        o.origem
        for o in fluxo.por_origem
        if (
            o.entradas_realizadas
            + o.saidas_realizadas
            + o.a_receber_pendente
            + o.a_pagar_pendente
        )
        > Decimal("0.00")
    }
    assert origens_ativas == {"VENDA", "OS", "COMPRA", "MANUAL"}

    # 6. Idempotência: 2ª execução não duplica nenhum dado transacional
    res2 = svc.executar_carga_completa(
        db_session,
        referencia_hoje=hoje_ref,
        contas_admin=[("Novo Admin Extra", "extra.admin@ufape.edu.br")],
    )
    assert res2.ja_populado is True
    assert res2.compras == res1.compras
    assert res2.vendas == res1.vendas
    assert res2.ordens_servico == res1.ordens_servico
    assert res2.movimentacoes_estoque == res1.movimentacoes_estoque
    assert res2.lancamentos_financeiros == res1.lancamentos_financeiros
