from __future__ import annotations

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from src.config.auth import extrair_dados_google_st_user
from src.models import Base, PerfilUsuario
from src.schemas.usuario import (
    DadosLoginGoogle,
    UsuarioAlterarStatus,
    UsuarioAtualizarPerfil,
    UsuarioPreCadastro,
)
from src.services.exceptions import (
    PermissaoNegadaError,
    RegraNegocioError,
    UsuarioInativoError,
)
from src.services.rbac import (
    AcaoPermissao,
    ModuloSistema,
    exigir_permissao,
    modulos_visiveis,
    tem_permissao,
)
from src.services.usuario_service import UsuarioService


@pytest.fixture()
def db_session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:", future=True)

    @event.listens_for(engine, "connect")
    def _fk_pragma(dbapi_connection, _record) -> None:
        cur = dbapi_connection.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    with SessionLocal() as session:
        yield session


def test_bootstrap_primeiro_usuario_sempre_nasce_admin(db_session: Session) -> None:
    svc = UsuarioService()
    primeiro = svc.autenticar_ou_registrar_google(
        db_session,
        DadosLoginGoogle(
            nome="Dono Horizonte",
            email="dono@horizontebikes.com",
            google_sub="sub-001",
        ),
        perfil_padrao_novos=PerfilUsuario.ATENDENTE,
    )
    assert primeiro.perfil == PerfilUsuario.ADMIN.value
    assert primeiro.ativo is True
    assert primeiro.ultimo_login_em is not None


def test_pre_cadastro_colaborador_vincula_sub_no_primeiro_login(
    db_session: Session,
) -> None:
    svc = UsuarioService()
    admin = svc.autenticar_ou_registrar_google(
        db_session,
        DadosLoginGoogle(nome="Admin", email="admin@hb.com", google_sub="sub-adm"),
    )

    mecanico_pre = svc.pre_cadastrar_colaborador(
        db_session,
        ator=admin,
        dados=UsuarioPreCadastro(
            nome="Pedro Oficina",
            email="pedro.mec@gmail.com",
            perfil=PerfilUsuario.MECANICO,
        ),
    )
    assert mecanico_pre.google_sub is None
    assert mecanico_pre.perfil == PerfilUsuario.MECANICO.value

    logado = svc.autenticar_ou_registrar_google(
        db_session,
        DadosLoginGoogle(
            nome="Pedro Silva",
            email="PEDRO.MEC@gmail.com",
            google_sub="google-sub-pedro",
            avatar_url="https://lh3.googleusercontent.com/avatar",
        ),
        perfil_padrao_novos=PerfilUsuario.ADMIN,
    )
    assert logado.id == mecanico_pre.id
    assert logado.perfil == PerfilUsuario.MECANICO.value
    assert logado.google_sub == "google-sub-pedro"


def test_protecao_ultimo_admin_e_bloqueio_de_inativo(db_session: Session) -> None:
    svc = UsuarioService()
    admin = svc.autenticar_ou_registrar_google(
        db_session,
        DadosLoginGoogle(nome="Admin Único", email="admin@hb.com"),
    )
    atendente = svc.pre_cadastrar_colaborador(
        db_session,
        ator=admin,
        dados=UsuarioPreCadastro(
            nome="Júlia Balcão",
            email="julia@hb.com",
            perfil=PerfilUsuario.ATENDENTE,
        ),
    )

    # Não pode rebaixar o único ADMIN ativo
    with pytest.raises(RegraNegocioError):
        svc.alterar_perfil(
            db_session,
            ator=admin,
            dados=UsuarioAtualizarPerfil(
                usuario_alvo_id=admin.id, novo_perfil=PerfilUsuario.GERENTE
            ),
        )

    # Não pode desativar a própria conta
    with pytest.raises(RegraNegocioError):
        svc.alterar_status_ativo(
            db_session,
            ator=admin,
            dados=UsuarioAlterarStatus(usuario_alvo_id=admin.id, ativo=False),
        )

    # Gerente não pode gerenciar usuários
    gerente = svc.pre_cadastrar_colaborador(
        db_session,
        ator=admin,
        dados=UsuarioPreCadastro(
            nome="Marcos Gerente",
            email="marcos@hb.com",
            perfil=PerfilUsuario.GERENTE,
        ),
    )
    with pytest.raises(PermissaoNegadaError):
        svc.alterar_perfil(
            db_session,
            ator=gerente,
            dados=UsuarioAtualizarPerfil(
                usuario_alvo_id=atendente.id, novo_perfil=PerfilUsuario.MECANICO
            ),
        )

    # Inativar atendente bloqueia login futuro
    svc.alterar_status_ativo(
        db_session,
        ator=admin,
        dados=UsuarioAlterarStatus(usuario_alvo_id=atendente.id, ativo=False),
    )
    with pytest.raises(UsuarioInativoError):
        svc.autenticar_ou_registrar_google(
            db_session,
            DadosLoginGoogle(nome="Júlia Balcão", email="julia@hb.com"),
        )


def test_matriz_rbac_segregacao_de_funcoes(db_session: Session) -> None:
    svc = UsuarioService()
    admin = svc.autenticar_ou_registrar_google(
        db_session, DadosLoginGoogle(nome="Admin", email="adm@hb.com")
    )
    gerente = svc.pre_cadastrar_colaborador(
        db_session,
        admin,
        UsuarioPreCadastro(nome="Ger", email="ger@hb.com", perfil=PerfilUsuario.GERENTE),
    )
    atendente = svc.pre_cadastrar_colaborador(
        db_session,
        admin,
        UsuarioPreCadastro(
            nome="Ate", email="ate@hb.com", perfil=PerfilUsuario.ATENDENTE
        ),
    )
    mecanico = svc.pre_cadastrar_colaborador(
        db_session,
        admin,
        UsuarioPreCadastro(
            nome="Mec", email="mec@hb.com", perfil=PerfilUsuario.MECANICO
        ),
    )

    # Gerente acessa Compras, Financeiro e BI, mas NÃO acessa Gestão de Usuários
    mods_gerente = set(modulos_visiveis(gerente))
    assert {
        ModuloSistema.COMPRAS,
        ModuloSistema.FINANCEIRO,
        ModuloSistema.BI,
    }.issubset(mods_gerente)
    assert ModuloSistema.USUARIOS not in mods_gerente

    # Atendente vende e entrega OS, mas NÃO vê custo, Compras, Financeiro nem BI
    mods_atendente = set(modulos_visiveis(atendente))
    assert ModuloSistema.VENDAS in mods_atendente
    assert ModuloSistema.COMPRAS not in mods_atendente
    assert ModuloSistema.FINANCEIRO not in mods_atendente
    assert ModuloSistema.BI not in mods_atendente
    assert tem_permissao(atendente, AcaoPermissao.ABRIR_E_ENTREGAR_OS) is True
    assert tem_permissao(atendente, AcaoPermissao.VER_PRECO_CUSTO) is False

    # Mecânico executa OS na bancada e requisita insumo, mas NÃO entrega OS nem vende
    assert tem_permissao(mecanico, AcaoPermissao.EXECUTAR_OS_BANCADA) is True
    assert tem_permissao(mecanico, AcaoPermissao.REQUISITAR_INSUMO_OFICINA) is True
    assert tem_permissao(mecanico, AcaoPermissao.ABRIR_E_ENTREGAR_OS) is False
    with pytest.raises(PermissaoNegadaError):
        exigir_permissao(mecanico, AcaoPermissao.OPERAR_VENDAS)


def test_extracao_st_user_oidc() -> None:
    assert extrair_dados_google_st_user({"is_logged_in": False}) is None
    dto = extrair_dados_google_st_user(
        {
            "is_logged_in": True,
            "email": "Prof@ufape.edu.br",
            "name": "Prof. Avaliador",
            "sub": "123456",
        }
    )
    assert dto is not None
    assert dto.email == "prof@ufape.edu.br"
    assert dto.google_sub == "123456"
