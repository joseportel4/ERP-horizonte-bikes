from __future__ import annotations


class ErroDominio(Exception):
    """Exceção base para todas as falhas de regra de negócio e controle de acesso."""


class PermissaoNegadaError(ErroDominio):
    """Lançada quando o perfil do usuário não possui autorização para a operação."""


class UsuarioNaoCadastradoError(ErroDominio):
    """Lançada quando uma conta Google autenticada não possui vínculo cadastrado no sistema."""


class UsuarioInativoError(ErroDominio):
    """Lançada quando uma conta desativada tenta autenticar ou executar ações."""


class EntidadeNaoEncontradaError(ErroDominio):
    """Lançada quando um registro solicitado não existe no banco de dados."""


class RegraNegocioError(ErroDominio):
    """Lançada quando uma validação ou invariante de negócio (RN-*) é violada."""
