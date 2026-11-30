from __future__ import annotations

from streamlit.testing.v1 import AppTest

from src.config.database import PROJECT_ROOT
from src.models.base import PerfilUsuario
from src.models.cadastros import Usuario
from src.ui.session import CHAVE_PERFIL_SIMULADO, obter_usuario_efetivo


def test_app_renderiza_tela_de_login_sem_excecoes() -> None:
    at = AppTest.from_file(PROJECT_ROOT / "app.py", default_timeout=10)
    at.run()
    assert not at.exception
    assert len(at.button) == 1
    assert at.button[0].label == "Entrar com conta Google"


def test_simulacao_de_perfil_restrita_apenas_ao_admin() -> None:
    at = AppTest.from_function(lambda: None)
    at.run()

    admin = Usuario(nome="Admin", email="adm@hb.com", perfil=PerfilUsuario.ADMIN.value)
    mecanico = Usuario(
        nome="Mecânico", email="mec@hb.com", perfil=PerfilUsuario.MECANICO.value
    )

    # Usuário não-admin nunca consegue simular outro perfil
    efetivo_mec = obter_usuario_efetivo(mecanico)
    assert efetivo_mec.perfil == PerfilUsuario.MECANICO.value

    # Admin sem simulação mantém ADMIN
    efetivo_adm = obter_usuario_efetivo(admin)
    assert efetivo_adm.perfil == PerfilUsuario.ADMIN.value
    assert CHAVE_PERFIL_SIMULADO == "_hb_perfil_simulado"
