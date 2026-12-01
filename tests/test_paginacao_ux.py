from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from streamlit.testing.v1 import AppTest

import src.config.database as db_mod
from src.config.database import PROJECT_ROOT
from src.models import Base, PerfilUsuario, TipoItem, Usuario
from src.schemas.cadastros import (
    CategoriaProdutoWriteDTO,
    ClienteWriteDTO,
    ProdutoWriteDTO,
)
from src.schemas.usuario import UsuarioPreCadastro
from src.services.catalogo_service import CatalogoService
from src.services.cliente_service import ClienteService
from src.services.usuario_service import UsuarioService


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
def admin_user(db_session: Session) -> Usuario:
    adm = Usuario(nome="Admin Geral", email="admin@hb.com", perfil=PerfilUsuario.ADMIN.value)
    db_session.add(adm)
    db_session.commit()
    return adm


def test_paginacao_sql_e_busca_limitada_em_larga_escala(
    db_session: Session, admin_user: Usuario
) -> None:
    cli_svc = ClienteService()
    cat_svc = CatalogoService()

    # Cria 26 clientes para validar LIMIT / OFFSET e intervalos
    for i in range(1, 27):
        cli_svc.criar_cliente(
            db_session,
            admin_user,
            ClienteWriteDTO(nome=f"Cliente {i:02d}", telefone=f"8799900{i:04d}"),
        )

    pag1 = cli_svc.listar_clientes_paginado(
        db_session, admin_user, pagina=1, tamanho_pagina=20
    )
    assert pag1.total == 26
    assert pag1.total_paginas == 2
    assert pag1.inicio_intervalo == 1
    assert pag1.fim_intervalo == 20
    assert len(pag1.itens) == 20

    pag2 = cli_svc.listar_clientes_paginado(
        db_session, admin_user, pagina=2, tamanho_pagina=20
    )
    assert pag2.pagina == 2
    assert pag2.inicio_intervalo == 21
    assert pag2.fim_intervalo == 26
    assert len(pag2.itens) == 6

    # Pedir página acima do limite ajusta automaticamente para a última página válida
    pag_overflow = cli_svc.listar_clientes_paginado(
        db_session, admin_user, pagina=99, tamanho_pagina=20
    )
    assert pag_overflow.pagina == 2
    assert len(pag_overflow.itens) == 6

    # Busca rápida de vínculo respeita estritamente o limite (ex.: top 10)
    rapidos = cli_svc.buscar_clientes_rapido(db_session, admin_user, limite=10)
    assert len(rapidos) == 10

    # Paginação de produtos mantendo sigilo de custo para ATENDENTE
    atendente = UsuarioService().pre_cadastrar_colaborador(
        db_session,
        admin_user,
        UsuarioPreCadastro(
            nome="Atendente", email="atendente@hb.com", perfil=PerfilUsuario.ATENDENTE
        ),
    )
    cat = cat_svc.criar_categoria(
        db_session, admin_user, CategoriaProdutoWriteDTO(nome="Acessórios")
    )
    for i in range(1, 15):
        cat_svc.criar_produto(
            db_session,
            admin_user,
            ProdutoWriteDTO(
                categoria_id=cat.id,
                sku=f"ACC-{i:03d}",
                nome=f"Capacete Modelo {i:02d}",
                tipo_item=TipoItem.REVENDA,
                preco_venda=Decimal("199.90"),
            ),
        )

    pag_prod_ate = cat_svc.listar_produtos_visao_paginado(
        db_session, atendente, pagina=1, tamanho_pagina=5
    )
    assert pag_prod_ate.total == 14
    assert pag_prod_ate.total_paginas == 3
    assert len(pag_prod_ate.itens) == 5
    assert all(item.custo_medio is None for item in pag_prod_ate.itens)


def test_navegacao_paginada_na_ui_sem_selectbox_redundante(
    db_session: Session, admin_user: Usuario, monkeypatch: pytest.MonkeyPatch
) -> None:
    cli_svc = ClienteService()
    for i in range(1, 24):
        cli_svc.criar_cliente(
            db_session, admin_user, ClienteWriteDTO(nome=f"Ciclista {i:02d}")
        )

    SessionTest = sessionmaker(
        bind=db_session.get_bind(), autoflush=False, expire_on_commit=False
    )
    monkeypatch.setattr(db_mod, "get_session_factory", lambda *_a, **_kw: SessionTest)

    # 1. Página de Cadastros com 23 clientes (2 páginas)
    caminho_cad = PROJECT_ROOT / "src" / "ui" / "pages" / "cadastros.py"
    at = AppTest.from_file(caminho_cad, default_timeout=10)
    at.session_state["_hb_usuario_real_atual"] = admin_user
    at.session_state["_hb_usuario_efetivo_atual"] = admin_user
    at.run()

    assert not at.exception
    textos_pag1 = " ".join(m.value for m in at.markdown)
    assert "Exibindo 1–20 de 23 registros · Página 1 de 2" in textos_pag1

    # Nenhum selectbox de "Cliente selecionado" ou "Selecionar item" abaixo das tabelas
    labels_select = [s.label for s in at.selectbox]
    assert "Cliente selecionado" not in labels_select
    assert "Selecionar item" not in labels_select

    # Avança para a página 2 clicando no botão Próxima de clientes
    btn_prox = next(b for b in at.button if b.key == "pag_clientes_btn_prox")
    btn_prox.click().run()

    assert not at.exception
    textos_pag2 = " ".join(m.value for m in at.markdown)
    assert "Exibindo 21–23 de 23 registros · Página 2 de 2" in textos_pag2

    # 2. Página de Usuários renderizando com tabela selecionável paginada
    caminho_usr = PROJECT_ROOT / "src" / "ui" / "pages" / "usuarios.py"
    at_usr = AppTest.from_file(caminho_usr, default_timeout=10)
    at_usr.session_state["_hb_usuario_real_atual"] = admin_user
    at_usr.session_state["_hb_usuario_efetivo_atual"] = admin_user
    at_usr.run()
    assert not at_usr.exception
    assert "Exibindo 1–1 de 1 registros · Página 1 de 1" in " ".join(
        m.value for m in at_usr.markdown
    )
