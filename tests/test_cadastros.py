from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from streamlit.testing.v1 import AppTest

import src.config.database as db_mod
from src.config.database import PROJECT_ROOT
from src.models import Base, PerfilUsuario, TipoItem, Usuario
from src.schemas.cadastros import (
    BicicletaWriteDTO,
    CategoriaProdutoWriteDTO,
    ClienteWriteDTO,
    FornecedorWriteDTO,
    ProdutoWriteDTO,
    ServicoWriteDTO,
)
from src.services.catalogo_service import CatalogoService
from src.services.cliente_service import ClienteService
from src.services.exceptions import PermissaoNegadaError, RegraNegocioError
from src.services.fornecedor_service import FornecedorService
from src.utils.formatadores import validar_cnpj, validar_cpf, validar_cpf_ou_cnpj

# Documentos matematicamente válidos (módulo 11) para os testes
CPF_VALIDO_1 = "52998224725"
CPF_VALIDO_1_FMT = "529.982.247-25"
CPF_VALIDO_2 = "11144477735"
CNPJ_VALIDO_1 = "11222333000181"
CNPJ_VALIDO_1_FMT = "11.222.333/0001-81"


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


@pytest.fixture()
def perfis(db_session: Session) -> dict[str, Usuario]:
    usuarios = {
        "admin": Usuario(nome="Admin", email="adm@hb.com", perfil=PerfilUsuario.ADMIN.value),
        "gerente": Usuario(
            nome="Gerente", email="ger@hb.com", perfil=PerfilUsuario.GERENTE.value
        ),
        "atendente": Usuario(
            nome="Atendente", email="ate@hb.com", perfil=PerfilUsuario.ATENDENTE.value
        ),
        "mecanico": Usuario(
            nome="Mecânico", email="mec@hb.com", perfil=PerfilUsuario.MECANICO.value
        ),
    }
    db_session.add_all(usuarios.values())
    db_session.commit()
    return usuarios


def test_calculo_real_cpf_e_cnpj_modulo_11() -> None:
    assert validar_cpf(CPF_VALIDO_1) == CPF_VALIDO_1_FMT
    assert validar_cpf(CPF_VALIDO_1_FMT) == CPF_VALIDO_1_FMT
    assert validar_cnpj(CNPJ_VALIDO_1) == CNPJ_VALIDO_1_FMT
    assert validar_cpf_ou_cnpj(CPF_VALIDO_2) == "111.444.777-35"

    # Rejeita sequências repetidas, dígitos verificadores falsos e letras
    for invalido in ["111.111.111-11", "123.456.789-00", "11.222.333/0001-99", "5299822472A"]:
        with pytest.raises(ValueError):
            validar_cpf_ou_cnpj(invalido)


def test_fluxo_clientes_e_bicicletas_com_alcada_do_mecanico(
    db_session: Session, perfis: dict[str, Usuario]
) -> None:
    svc = ClienteService()
    atendente = perfis["atendente"]
    mecanico = perfis["mecanico"]

    # Mecânico NÃO pode criar cliente
    with pytest.raises(PermissaoNegadaError):
        svc.criar_cliente(
            db_session,
            mecanico,
            ClienteWriteDTO(nome="Cliente Teste", cpf_cnpj=CPF_VALIDO_1),
        )

    # Atendente cria cliente com CPF válido e formatação canônica
    cli = svc.criar_cliente(
        db_session,
        atendente,
        ClienteWriteDTO(
            nome="Mariana Costa",
            cpf_cnpj=CPF_VALIDO_1,
            telefone="87999887766",
            email="Mariana@Gmail.com",
        ),
    )
    assert cli.cpf_cnpj == CPF_VALIDO_1_FMT
    assert cli.telefone == "(87) 99988-7766"
    assert cli.email == "mariana@gmail.com"

    # Unicidade de CPF (mesmo enviando já pontuado)
    with pytest.raises(RegraNegocioError):
        svc.criar_cliente(
            db_session,
            atendente,
            ClienteWriteDTO(nome="Duplicado", cpf_cnpj=CPF_VALIDO_1_FMT),
        )

    # Mecânico PODE cadastrar e editar dados técnicos da bicicleta
    bike = svc.criar_bicicleta(
        db_session,
        mecanico,
        BicicletaWriteDTO(
            cliente_id=cli.id,
            marca="Sense",
            modelo="Impact Pro",
            aro="29",
            cor="Cinza",
        ),
    )
    bike_editada = svc.atualizar_bicicleta(
        db_session,
        mecanico,
        bike.id,
        BicicletaWriteDTO(
            cliente_id=cli.id,
            marca="Sense",
            modelo="Impact Pro",
            aro="29",
            cor="Cinza Grafite",
            numero_serie="SN-998877",
        ),
    )
    assert bike_editada.numero_serie == "SN-998877"

    # Porém Mecânico NÃO pode inativar bicicleta (restrito ao Balcão/Gestão)
    with pytest.raises(PermissaoNegadaError):
        svc.alterar_status_bicicleta(db_session, mecanico, bike.id, False)

    # Atendente inativa bicicleta e cliente (exclusão lógica)
    svc.alterar_status_bicicleta(db_session, atendente, bike.id, False)
    svc.alterar_status_cliente(db_session, atendente, cli.id, False)
    assert svc.listar_clientes(db_session, atendente, apenas_ativos=True) == []
    assert len(svc.listar_clientes(db_session, atendente, apenas_ativos=False)) == 1

    # Bloqueia vincular nova bicicleta a cliente inativo
    with pytest.raises(RegraNegocioError):
        svc.criar_bicicleta(
            db_session,
            mecanico,
            BicicletaWriteDTO(cliente_id=cli.id, marca="Caloi", modelo="Explorer"),
        )


def test_fornecedores_restrito_a_gestao_e_unicidade_cnpj(
    db_session: Session, perfis: dict[str, Usuario]
) -> None:
    svc = FornecedorService()

    for perfil_sem_acesso in (perfis["atendente"], perfis["mecanico"]):
        with pytest.raises(PermissaoNegadaError):
            svc.listar_fornecedores(db_session, perfil_sem_acesso)

    forn = svc.criar_fornecedor(
        db_session,
        perfis["gerente"],
        FornecedorWriteDTO(
            razao_social="Distribuidora Pedal Sul Ltda",
            nome_fantasia="Pedal Sul",
            cnpj_cpf=CNPJ_VALIDO_1,
            telefone="1133445566",
        ),
    )
    assert forn.cnpj_cpf == CNPJ_VALIDO_1_FMT
    assert forn.telefone == "(11) 3344-5566"

    with pytest.raises(RegraNegocioError):
        svc.criar_fornecedor(
            db_session,
            perfis["admin"],
            FornecedorWriteDTO(
                razao_social="Outra Razão",
                cnpj_cpf=CNPJ_VALIDO_1_FMT,
            ),
        )


def test_catalogo_produtos_insumos_sigilo_de_custo_e_servicos(
    db_session: Session, perfis: dict[str, Usuario]
) -> None:
    svc = CatalogoService()
    gerente = perfis["gerente"]
    atendente = perfis["atendente"]
    mecanico = perfis["mecanico"]

    cat_pecas = svc.criar_categoria(
        db_session, gerente, CategoriaProdutoWriteDTO(nome="Transmissão")
    )
    cat_insumos = svc.criar_categoria(
        db_session, gerente, CategoriaProdutoWriteDTO(nome="Insumos Oficina")
    )

    # Produto REVENDA sem preço deve falhar no DTO
    with pytest.raises(ValidationError):
        ProdutoWriteDTO(
            categoria_id=cat_pecas.id,
            sku="COR-12V",
            nome="Corrente 12v",
            tipo_item=TipoItem.REVENDA,
            preco_venda=None,
        )

    prod_revenda = svc.criar_produto(
        db_session,
        gerente,
        ProdutoWriteDTO(
            categoria_id=cat_pecas.id,
            sku="cor-12v",
            nome="Corrente Shimano 12v",
            tipo_item=TipoItem.REVENDA,
            preco_venda=Decimal("249.90"),
            estoque_minimo=2,
            localizacao="Prateleira B1",
        ),
    )
    assert prod_revenda.sku == "COR-12V"
    assert prod_revenda.estoque_atual == 0
    assert prod_revenda.custo_medio == Decimal("0.00")

    # Simula que uma compra alterou custo_medio e estoque_atual no banco
    prod_revenda.custo_medio = Decimal("140.00")
    prod_revenda.estoque_atual = 5
    db_session.commit()

    # Editar o cadastro do produto NÃO deve zerar nem alterar saldo/custo
    svc.atualizar_produto(
        db_session,
        gerente,
        prod_revenda.id,
        ProdutoWriteDTO(
            categoria_id=cat_pecas.id,
            sku="COR-12V",
            nome="Corrente Shimano Deore 12v",
            tipo_item=TipoItem.REVENDA,
            preco_venda=Decimal("259.90"),
            estoque_minimo=3,
        ),
    )
    assert prod_revenda.custo_medio == Decimal("140.00")
    assert prod_revenda.estoque_atual == 5

    # Insumo de oficina limpa automaticamente qualquer preço de venda enviado
    insumo = svc.criar_produto(
        db_session,
        gerente,
        ProdutoWriteDTO(
            categoria_id=cat_insumos.id,
            sku="ins-oleo-1l",
            nome="Óleo Mineral Freio 1L",
            tipo_item=TipoItem.INSUMO_OFICINA,
            unidade="FRASCO",
            preco_venda=Decimal("99.00"),
            estoque_minimo=1,
        ),
    )
    assert insumo.preco_venda is None

    # Sigilo de custo: Gerente vê custo_medio; Atendente e Mecânico recebem None
    visao_gerente = svc.listar_produtos_visao(db_session, gerente, busca="COR-12V")
    visao_atendente = svc.listar_produtos_visao(db_session, atendente, busca="COR-12V")
    visao_mecanico = svc.listar_produtos_visao(db_session, mecanico, busca="COR-12V")

    assert visao_gerente[0].custo_medio == Decimal("140.00")
    assert visao_atendente[0].custo_medio is None
    assert visao_mecanico[0].custo_medio is None

    # Serviços: criação por gerente e bloqueio de edição por atendente
    srv = svc.criar_servico(
        db_session,
        gerente,
        ServicoWriteDTO(
            codigo="srv-rev-10",
            nome="Revisão Suspensão Dianteira",
            preco_base=Decimal("185.00"),
            tempo_estimado_min=90,
        ),
    )
    assert srv.codigo == "SRV-REV-10"

    with pytest.raises(PermissaoNegadaError):
        svc.criar_servico(
            db_session,
            atendente,
            ServicoWriteDTO(codigo="SRV-X", nome="Teste", preco_base=Decimal("50.00")),
        )


def test_pagina_cadastros_renderiza_respeitando_abas_por_perfil(
    db_session: Session, perfis: dict[str, Usuario], monkeypatch: pytest.MonkeyPatch
) -> None:
    SessionTest = sessionmaker(
        bind=db_session.get_bind(), autoflush=False, expire_on_commit=False
    )
    monkeypatch.setattr(db_mod, "get_session_factory", lambda *_a, **_kw: SessionTest)

    caminho_pagina = PROJECT_ROOT / "src" / "ui" / "pages" / "cadastros.py"

    # 1. Visão ADMIN: renderiza as 4 abas (incluindo Fornecedores)
    at_admin = AppTest.from_file(caminho_pagina, default_timeout=10)
    at_admin.session_state["_hb_usuario_real_atual"] = perfis["admin"]
    at_admin.session_state["_hb_usuario_efetivo_atual"] = perfis["admin"]
    at_admin.run()
    assert not at_admin.exception
    assert len(at_admin.tabs) == 4

    # 2. Visão MECANICO: renderiza apenas 3 abas (oculta Fornecedores e Novo cliente)
    at_mec = AppTest.from_file(caminho_pagina, default_timeout=10)
    at_mec.session_state["_hb_usuario_real_atual"] = perfis["mecanico"]
    at_mec.session_state["_hb_usuario_efetivo_atual"] = perfis["mecanico"]
    at_mec.run()
    assert not at_mec.exception
    assert len(at_mec.tabs) == 3
    labels_botoes_mec = [b.label for b in at_mec.button]
    assert "Novo cliente" not in labels_botoes_mec
    assert "Nova bicicleta" in labels_botoes_mec
