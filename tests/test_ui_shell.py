from __future__ import annotations

import pytest
from streamlit.testing.v1 import AppTest

import src.ui.session as ui_session
from src.config.database import PROJECT_ROOT
from src.models.base import PerfilUsuario
from src.models.cadastros import Usuario
from src.services.exceptions import UsuarioNaoCadastradoError
from src.ui.session import CHAVE_PERFIL_SIMULADO, obter_usuario_efetivo


def test_app_renderiza_tela_de_login_sem_excecoes() -> None:
    at = AppTest.from_file(PROJECT_ROOT / "app.py", default_timeout=10)
    at.run()
    assert not at.exception
    assert len(at.button) == 1
    assert at.button[0].label == "Entrar com conta Google"


def test_app_exibe_tela_bloqueio_para_conta_nao_vinculada(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _mock_nao_cadastrado():
        raise UsuarioNaoCadastradoError("Conta não vinculada.")

    monkeypatch.setattr(ui_session, "sincronizar_usuario_logado", _mock_nao_cadastrado)

    at = AppTest.from_file(PROJECT_ROOT / "app.py", default_timeout=10)
    at.user["is_logged_in"] = True
    at.user["email"] = "visitante@gmail.com"
    at.run()

    assert not at.exception
    assert len(at.button) == 1
    assert at.button[0].label == "Sair e usar outra conta"
    textos_md = " ".join(m.value for m in at.markdown)
    assert "Acesso não autorizado" in textos_md
    assert "visitante@gmail.com" in textos_md
    assert "Solicite a liberação de acesso à gestão" in textos_md


def test_simulacao_de_perfil_restrita_apenas_ao_admin() -> None:
    at = AppTest.from_function(lambda: None)
    at.run()

    admin = Usuario(nome="Admin", email="adm@hb.com", perfil=PerfilUsuario.ADMIN.value)
    mecanico = Usuario(
        nome="Mecânico", email="mec@hb.com", perfil=PerfilUsuario.MECANICO.value
    )

    efetivo_mec = obter_usuario_efetivo(mecanico)
    assert efetivo_mec.perfil == PerfilUsuario.MECANICO.value

    efetivo_adm = obter_usuario_efetivo(admin)
    assert efetivo_adm.perfil == PerfilUsuario.ADMIN.value
    assert CHAVE_PERFIL_SIMULADO == "_hb_perfil_simulado"
