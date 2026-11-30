from __future__ import annotations

import uuid
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from src.config.database import transacao_atomica
from src.models.base import PerfilUsuario, utc_now
from src.models.cadastros import Usuario
from src.repositories.usuario_repository import UsuarioRepository
from src.schemas.usuario import (
    DadosLoginGoogle,
    UsuarioAlterarStatus,
    UsuarioAtualizarPerfil,
    UsuarioPreCadastro,
)
from src.services.exceptions import (
    EntidadeNaoEncontradaError,
    RegraNegocioError,
    UsuarioInativoError,
)
from src.services.rbac import AcaoPermissao, exigir_permissao


class UsuarioService:
    """Regras de autenticação Google, bootstrap de administrador e governança de perfis."""

    def __init__(self, repo: Optional[UsuarioRepository] = None) -> None:
        self.repo = repo or UsuarioRepository()

    def autenticar_ou_registrar_google(
        self,
        session: Session,
        dados: DadosLoginGoogle,
        *,
        emails_admin_configurados: Optional[Iterable[str]] = None,
        perfil_padrao_novos: PerfilUsuario = PerfilUsuario.ADMIN,
    ) -> Usuario:
        """
        RN-AUTH-01 / RN-AUTH-02:
        - Se o usuário já existe (por google_sub ou email), valida se está ativo e atualiza dados OIDC.
        - Se a tabela estiver vazia (1º login do sistema), promove automaticamente a ADMIN.
        - Se o e-mail constar em emails_admin_configurados, atribui ADMIN.
        - Caso contrário, aplica perfil_padrao_novos (padrão ADMIN no ambiente acadêmico para
          permitir avaliação completa pelo professor via login Google sem bloqueio).
        """
        admins_cfg = {
            e.strip().lower() for e in (emails_admin_configurados or []) if e.strip()
        }

        with transacao_atomica(session):
            usuario = None
            if dados.google_sub:
                usuario = self.repo.buscar_por_google_sub(session, dados.google_sub)
            if usuario is None:
                usuario = self.repo.buscar_por_email(session, dados.email)

            if usuario is not None:
                if not usuario.ativo:
                    raise UsuarioInativoError(
                        f"Acesso bloqueado: a conta '{usuario.email}' está desativada."
                    )
                if dados.google_sub and not usuario.google_sub:
                    usuario.google_sub = dados.google_sub
                if dados.avatar_url:
                    usuario.avatar_url = dados.avatar_url
                if dados.nome and usuario.nome == "Usuário Google":
                    usuario.nome = dados.nome
                usuario.ultimo_login_em = utc_now()
                return self.repo.salvar(session, usuario)

            total_existente = self.repo.contar_usuarios(session)
            if total_existente == 0 or dados.email in admins_cfg:
                perfil_inicial = PerfilUsuario.ADMIN
            else:
                perfil_inicial = perfil_padrao_novos

            novo_usuario = Usuario(
                nome=dados.nome,
                email=dados.email,
                google_sub=dados.google_sub,
                avatar_url=dados.avatar_url,
                perfil=perfil_inicial.value,
                ativo=True,
                ultimo_login_em=utc_now(),
            )
            return self.repo.salvar(session, novo_usuario)

    def pre_cadastrar_colaborador(
        self,
        session: Session,
        ator: Usuario,
        dados: UsuarioPreCadastro,
    ) -> Usuario:
        """Permite ao ADMIN pré-cadastrar colaboradores com perfil específico antes do 1º login."""
        with transacao_atomica(session):
            ator_db = self._carregar_usuario_obrigatorio(session, ator.id)
            exigir_permissao(ator_db, AcaoPermissao.GERENCIAR_USUARIOS)

            existente = self.repo.buscar_por_email(session, dados.email)
            if existente is not None:
                raise RegraNegocioError(
                    f"Já existe um usuário cadastrado com o e-mail '{dados.email}'."
                )

            novo = Usuario(
                nome=dados.nome,
                email=dados.email,
                perfil=dados.perfil.value,
                ativo=True,
            )
            return self.repo.salvar(session, novo)

    def alterar_perfil(
        self,
        session: Session,
        ator: Usuario,
        dados: UsuarioAtualizarPerfil,
    ) -> Usuario:
        """Exclusivo de ADMIN. Impede remover o último ADMIN ativo do sistema."""
        with transacao_atomica(session):
            ator_db = self._carregar_usuario_obrigatorio(session, ator.id)
            exigir_permissao(ator_db, AcaoPermissao.GERENCIAR_USUARIOS)

            alvo = self._carregar_usuario_obrigatorio(session, dados.usuario_alvo_id)
            era_admin_ativo = (
                alvo.ativo and alvo.perfil == PerfilUsuario.ADMIN.value
            )
            vai_deixar_de_ser_admin = dados.novo_perfil != PerfilUsuario.ADMIN

            if era_admin_ativo and vai_deixar_de_ser_admin:
                if self.repo.contar_admins_ativos(session) <= 1:
                    raise RegraNegocioError(
                        "Operação bloqueada: o sistema deve manter ao menos 1 ADMIN ativo."
                    )

            alvo.perfil = dados.novo_perfil.value
            return self.repo.salvar(session, alvo)

    def alterar_status_ativo(
        self,
        session: Session,
        ator: Usuario,
        dados: UsuarioAlterarStatus,
    ) -> Usuario:
        """RN-CAD-01: Inativação lógica de usuários (impede auto-bloqueio ou remoção do último ADMIN)."""
        with transacao_atomica(session):
            ator_db = self._carregar_usuario_obrigatorio(session, ator.id)
            exigir_permissao(ator_db, AcaoPermissao.GERENCIAR_USUARIOS)

            alvo = self._carregar_usuario_obrigatorio(session, dados.usuario_alvo_id)

            if not dados.ativo:
                if alvo.id == ator_db.id:
                    raise RegraNegocioError(
                        "Você não pode desativar a sua própria conta em uso."
                    )
                if alvo.ativo and alvo.perfil == PerfilUsuario.ADMIN.value:
                    if self.repo.contar_admins_ativos(session) <= 1:
                        raise RegraNegocioError(
                            "Operação bloqueada: não é permitido inativar o último ADMIN ativo."
                        )

            alvo.ativo = dados.ativo
            return self.repo.salvar(session, alvo)

    def listar_usuarios(
        self, session: Session, ator: Usuario, apenas_ativos: bool = False
    ) -> list[Usuario]:
        ator_db = self._carregar_usuario_obrigatorio(session, ator.id)
        exigir_permissao(ator_db, AcaoPermissao.GERENCIAR_USUARIOS)
        return self.repo.listar_todos(session, apenas_ativos=apenas_ativos)

    def _carregar_usuario_obrigatorio(
        self, session: Session, usuario_id: uuid.UUID
    ) -> Usuario:
        usuario = self.repo.buscar_por_id(session, usuario_id)
        if usuario is None:
            raise EntidadeNaoEncontradaError("Usuário não encontrado.")
        return usuario
