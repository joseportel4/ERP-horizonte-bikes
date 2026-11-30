from __future__ import annotations

import re
import uuid
from datetime import date, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from src.config.database import PROJECT_ROOT, normalizar_database_url
from src.models import (
    Base,
    BicicletaCliente,
    CategoriaFinanceira,
    CategoriaProduto,
    Cliente,
    Compra,
    FormaPagamento,
    Fornecedor,
    ItemCompra,
    ItemVenda,
    LancamentoFinanceiro,
    MovimentacaoEstoque,
    OrdemServico,
    OrigemFinanceiro,
    OSHistoricoStatus,
    OSPeca,
    OSServico,
    PerfilUsuario,
    Produto,
    Servico,
    StatusCompra,
    StatusFinanceiro,
    StatusOS,
    StatusVenda,
    TipoFinanceiro,
    TipoItem,
    TipoMovimentacaoEstoque,
    Usuario,
    Venda,
)

TABELAS_ESPERADAS = {
    "usuarios",
    "clientes",
    "bicicletas_clientes",
    "fornecedores",
    "categorias_produto",
    "produtos",
    "servicos",
    "compras",
    "itens_compra",
    "vendas",
    "itens_venda",
    "ordens_servico",
    "os_servicos",
    "os_pecas",
    "os_historico_status",
    "movimentacoes_estoque",
    "categorias_financeiras",
    "lancamentos_financeiros",
}


@pytest.fixture()
def db_session() -> Session:
    """Cria um banco em memória com FKs e CHECK constraints ativas para validar o ORM."""
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)

    @event.listens_for(engine, "connect")
    def _ativar_foreign_keys(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with SessionLocal() as session:
        yield session


def test_normalizacao_database_url() -> None:
    assert (
        normalizar_database_url("postgres://user:pass@host:6543/postgres")
        == "postgresql+psycopg://user:pass@host:6543/postgres"
    )
    assert (
        normalizar_database_url("postgresql://user:pass@host:5432/postgres")
        == "postgresql+psycopg://user:pass@host:5432/postgres"
    )
    assert (
        normalizar_database_url("postgresql+psycopg://user:pass@host:6543/postgres")
        == "postgresql+psycopg://user:pass@host:6543/postgres"
    )


def test_paridade_18_tabelas_entre_orm_e_sql() -> None:
    tabelas_orm = set(Base.metadata.tables.keys())
    assert len(tabelas_orm) == 18
    assert tabelas_orm == TABELAS_ESPERADAS

    sql_schema = (PROJECT_ROOT / "sql" / "001_schema.sql").read_text(encoding="utf-8")
    tabelas_sql = set(
        re.findall(r"CREATE TABLE IF NOT EXISTS\s+([a-z_]+)\s*\(", sql_schema)
    )
    assert tabelas_sql == TABELAS_ESPERADAS


def test_fluxo_relacional_uuid_decimal_e_atraso_dinamico(db_session: Session) -> None:
    with db_session.begin():
        admin = Usuario(
            nome="Admin Horizonte",
            email="admin@horizontebikes.com",
            perfil=PerfilUsuario.ADMIN.value,
        )
        mecanico = Usuario(
            nome="Carlos Mecânico",
            email="carlos@horizontebikes.com",
            perfil=PerfilUsuario.MECANICO.value,
        )
        cat_prod = CategoriaProduto(nome="Pneus e Câmaras")
        cat_insumo = CategoriaProduto(nome="Insumos de Oficina")
        cat_fin_rec = CategoriaFinanceira(
            nome="Receita de Oficina", tipo=TipoFinanceiro.RECEITA.value
        )
        db_session.add_all([admin, mecanico, cat_prod, cat_insumo, cat_fin_rec])
        db_session.flush()

        pneu = Produto(
            categoria_id=cat_prod.id,
            sku="PNEU-29-001",
            nome="Pneu MTB 29x2.20",
            tipo_item=TipoItem.REVENDA.value,
            custo_medio=Decimal("85.50"),
            preco_venda=Decimal("149.90"),
            estoque_atual=10,
            estoque_minimo=3,
        )
        graxa = Produto(
            categoria_id=cat_insumo.id,
            sku="INS-GRX-001",
            nome="Pote Graxa Teflon 1kg",
            tipo_item=TipoItem.INSUMO_OFICINA.value,
            unidade="POTE",
            custo_medio=Decimal("62.00"),
            preco_venda=None,
            estoque_atual=4,
            estoque_minimo=1,
        )
        servico = Servico(
            codigo="SRV-REV-001",
            nome="Revisão Geral",
            preco_base=Decimal("220.00"),
            tempo_estimado_min=180,
        )
        cliente = Cliente(
            nome="Mariana Silva",
            cpf_cnpj="123.456.789-00",
            criado_por_id=admin.id,
        )
        db_session.add_all([pneu, graxa, servico, cliente])
        db_session.flush()

        bike = BicicletaCliente(
            cliente_id=cliente.id,
            marca="Sense",
            modelo="Impact Pro",
            aro="29",
        )
        db_session.add(bike)
        db_session.flush()

        os_obj = OrdemServico(
            codigo="OS-2026-0001",
            cliente_id=cliente.id,
            bicicleta_id=bike.id,
            mecanico_id=mecanico.id,
            aberto_por_id=admin.id,
            entregue_por_id=admin.id,
            status=StatusOS.ENTREGUE.value,
            problema_relatado="Freio baixo e pneu gasto",
            valor_servicos=Decimal("220.00"),
            valor_pecas=Decimal("149.90"),
            desconto=Decimal("0.00"),
            valor_total=Decimal("369.90"),
            forma_pagamento=FormaPagamento.BOLETO.value,
            numero_parcelas=1,
        )
        db_session.add(os_obj)
        db_session.flush()

        db_session.add_all(
            [
                OSServico(
                    ordem_servico_id=os_obj.id,
                    servico_id=servico.id,
                    quantidade=1,
                    preco_unitario=Decimal("220.00"),
                    subtotal=Decimal("220.00"),
                ),
                OSPeca(
                    ordem_servico_id=os_obj.id,
                    produto_id=pneu.id,
                    quantidade=1,
                    preco_unitario=Decimal("149.90"),
                    custo_unitario_momento=Decimal("85.50"),
                    subtotal=Decimal("149.90"),
                    estoque_baixado=True,
                ),
                OSHistoricoStatus(
                    ordem_servico_id=os_obj.id,
                    status_anterior=None,
                    status_novo=StatusOS.ABERTA.value,
                    usuario_id=admin.id,
                ),
                MovimentacaoEstoque(
                    produto_id=graxa.id,
                    usuario_id=mecanico.id,
                    tipo=TipoMovimentacaoEstoque.CONSUMO_OFICINA.value,
                    quantidade=1,
                    saldo_anterior=4,
                    saldo_posterior=3,
                    custo_unitario=Decimal("62.00"),
                    motivo="Abertura de pote novo na bancada 1",
                ),
                LancamentoFinanceiro(
                    categoria_financeira_id=cat_fin_rec.id,
                    tipo=TipoFinanceiro.RECEITA.value,
                    origem=OrigemFinanceiro.OS.value,
                    descricao="Recebimento OS-2026-0001",
                    valor_original=Decimal("369.90"),
                    data_competencia=date.today() - timedelta(days=10),
                    data_vencimento=date.today() - timedelta(days=2),
                    status=StatusFinanceiro.PENDENTE.value,
                    ordem_servico_id=os_obj.id,
                    usuario_id=admin.id,
                ),
            ]
        )

    lancamento = db_session.scalar(select(LancamentoFinanceiro))
    assert lancamento is not None
    assert isinstance(lancamento.id, uuid.UUID)
    assert lancamento.valor_original == Decimal("369.90")
    assert lancamento.esta_atrasado is True


def test_constraints_bloqueiam_estoque_negativo_insumo_com_preco_e_delete_fisico(
    db_session: Session,
) -> None:
    cat = CategoriaProduto(nome="Freios")
    user = Usuario(nome="Gerente", email="gerente@hb.com", perfil="GERENTE")
    cliente = Cliente(nome="João", cpf_cnpj="111.222.333-44")
    db_session.add_all([cat, user, cliente])
    db_session.commit()

    bike = BicicletaCliente(cliente_id=cliente.id, marca="Caloi", modelo="Elite")
    db_session.add(bike)
    db_session.commit()

    # 1. RN-EST-01: Estoque negativo deve falhar na CHECK constraint
    with pytest.raises(IntegrityError):
        db_session.add(
            Produto(
                categoria_id=cat.id,
                sku="PAST-01",
                nome="Pastilha Shimano",
                tipo_item="REVENDA",
                preco_venda=Decimal("59.90"),
                estoque_atual=-1,
            )
        )
        db_session.flush()
    db_session.rollback()

    # 2. RN-CAD-04: INSUMO_OFICINA com preco_venda preenchido deve falhar
    with pytest.raises(IntegrityError):
        db_session.add(
            Produto(
                categoria_id=cat.id,
                sku="OLEO-01",
                nome="Óleo Mineral 1L",
                tipo_item="INSUMO_OFICINA",
                preco_venda=Decimal("90.00"),
            )
        )
        db_session.flush()
    db_session.rollback()

    # 3. RN-VEN-02: Venda concluída parcelada sem cliente_id deve falhar
    with pytest.raises(IntegrityError):
        db_session.add(
            Venda(
                codigo="VD-2026-0001",
                cliente_id=None,
                vendedor_id=user.id,
                status=StatusVenda.CONCLUIDA.value,
                subtotal=Decimal("500.00"),
                desconto=Decimal("0.00"),
                valor_total=Decimal("500.00"),
                forma_pagamento=FormaPagamento.CARTAO_CREDITO.value,
                numero_parcelas=3,
            )
        )
        db_session.flush()
    db_session.rollback()

    # 4. RN-GER-01: ON DELETE RESTRICT deve barrar exclusão física de cliente com bicicleta
    with pytest.raises(IntegrityError):
        cliente_db = db_session.get(Cliente, cliente.id)
        db_session.delete(cliente_db)
        db_session.flush()
    db_session.rollback()
