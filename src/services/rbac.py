from __future__ import annotations

from copy import copy
from enum import StrEnum
from typing import Iterable

from sqlalchemy.orm import Session

from src.models.base import PerfilUsuario
from src.models.cadastros import Usuario
from src.services.exceptions import (
    EntidadeNaoEncontradaError,
    PermissaoNegadaError,
    UsuarioInativoError,
)


class ModuloSistema(StrEnum):
    VISAO_GERAL = "VISAO_GERAL"
    CADASTROS = "CADASTROS"
    COMPRAS = "COMPRAS"
    ESTOQUE = "ESTOQUE"
    VENDAS = "VENDAS"
    OFICINA = "OFICINA"
    FINANCEIRO = "FINANCEIRO"
    BI = "BI"
    USUARIOS = "USUARIOS"


class AcaoPermissao(StrEnum):
    GERENCIAR_USUARIOS = "GERENCIAR_USUARIOS"
    GERENCIAR_CLIENTES_BIKES = "GERENCIAR_CLIENTES_BIKES"
    CADASTRAR_BIKE_OFICINA = "CADASTRAR_BIKE_OFICINA"
    GERENCIAR_CATALOGO_FORNECEDORES = "GERENCIAR_CATALOGO_FORNECEDORES"
    VER_PRECO_CUSTO = "VER_PRECO_CUSTO"
    OPERAR_COMPRAS = "OPERAR_COMPRAS"
    AJUSTAR_INVENTARIO = "AJUSTAR_INVENTARIO"
    REQUISITAR_INSUMO_OFICINA = "REQUISITAR_INSUMO_OFICINA"
    OPERAR_VENDAS = "OPERAR_VENDAS"
    DESCONTO_ESPECIAL = "DESCONTO_ESPECIAL"
    ESTORNAR_OPERACAO = "ESTORNAR_OPERACAO"
    ABRIR_E_ENTREGAR_OS = "ABRIR_E_ENTREGAR_OS"
    EXECUTAR_OS_BANCADA = "EXECUTAR_OS_BANCADA"
    OPERAR_FINANCEIRO = "OPERAR_FINANCEIRO"
    VISUALIZAR_BI = "VISUALIZAR_BI"


# Matriz oficial de acesso aos módulos de navegação (RN-AUTH-02)
PERFIS_POR_MODULO: dict[ModuloSistema, frozenset[PerfilUsuario]] = {
    ModuloSistema.VISAO_GERAL: frozenset(
        {
            PerfilUsuario.ADMIN,
            PerfilUsuario.GERENTE,
            PerfilUsuario.ATENDENTE,
            PerfilUsuario.MECANICO,
        }
    ),
    ModuloSistema.CADASTROS: frozenset(
        {
            PerfilUsuario.ADMIN,
            PerfilUsuario.GERENTE,
            PerfilUsuario.ATENDENTE,
            PerfilUsuario.MECANICO,
        }
    ),
    ModuloSistema.COMPRAS: frozenset({PerfilUsuario.ADMIN, PerfilUsuario.GERENTE}),
    ModuloSistema.ESTOQUE: frozenset(
        {
            PerfilUsuario.ADMIN,
            PerfilUsuario.GERENTE,
            PerfilUsuario.ATENDENTE,
            PerfilUsuario.MECANICO,
        }
    ),
    ModuloSistema.VENDAS: frozenset(
        {PerfilUsuario.ADMIN, PerfilUsuario.GERENTE, PerfilUsuario.ATENDENTE}
    ),
    ModuloSistema.OFICINA: frozenset(
        {
            PerfilUsuario.ADMIN,
            PerfilUsuario.GERENTE,
            PerfilUsuario.ATENDENTE,
            PerfilUsuario.MECANICO,
        }
    ),
    ModuloSistema.FINANCEIRO: frozenset({PerfilUsuario.ADMIN, PerfilUsuario.GERENTE}),
    ModuloSistema.BI: frozenset({PerfilUsuario.ADMIN, PerfilUsuario.GERENTE}),
    ModuloSistema.USUARIOS: frozenset({PerfilUsuario.ADMIN}),
}


# Matriz oficial de ações granulares e segregação de funções (RN-AUTH-02)
PERFIS_POR_ACAO: dict[AcaoPermissao, frozenset[PerfilUsuario]] = {
    AcaoPermissao.GERENCIAR_USUARIOS: frozenset({PerfilUsuario.ADMIN}),
    AcaoPermissao.GERENCIAR_CLIENTES_BIKES: frozenset(
        {PerfilUsuario.ADMIN, PerfilUsuario.GERENTE, PerfilUsuario.ATENDENTE}
    ),
    AcaoPermissao.CADASTRAR_BIKE_OFICINA: frozenset(
        {
            PerfilUsuario.ADMIN,
            PerfilUsuario.GERENTE,
            PerfilUsuario.ATENDENTE,
            PerfilUsuario.MECANICO,
        }
    ),
    AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES: frozenset(
        {PerfilUsuario.ADMIN, PerfilUsuario.GERENTE}
    ),
    AcaoPermissao.VER_PRECO_CUSTO: frozenset(
        {PerfilUsuario.ADMIN, PerfilUsuario.GERENTE}
    ),
    AcaoPermissao.OPERAR_COMPRAS: frozenset(
        {PerfilUsuario.ADMIN, PerfilUsuario.GERENTE}
    ),
    AcaoPermissao.AJUSTAR_INVENTARIO: frozenset(
        {PerfilUsuario.ADMIN, PerfilUsuario.GERENTE}
    ),
    AcaoPermissao.REQUISITAR_INSUMO_OFICINA: frozenset(
        {PerfilUsuario.ADMIN, PerfilUsuario.GERENTE, PerfilUsuario.MECANICO}
    ),
    AcaoPermissao.OPERAR_VENDAS: frozenset(
        {PerfilUsuario.ADMIN, PerfilUsuario.GERENTE, PerfilUsuario.ATENDENTE}
    ),
    AcaoPermissao.DESCONTO_ESPECIAL: frozenset(
        {PerfilUsuario.ADMIN, PerfilUsuario.GERENTE}
    ),
    AcaoPermissao.ESTORNAR_OPERACAO: frozenset(
        {PerfilUsuario.ADMIN, PerfilUsuario.GERENTE}
    ),
    AcaoPermissao.ABRIR_E_ENTREGAR_OS: frozenset(
        {PerfilUsuario.ADMIN, PerfilUsuario.GERENTE, PerfilUsuario.ATENDENTE}
    ),
    AcaoPermissao.EXECUTAR_OS_BANCADA: frozenset(
        {PerfilUsuario.ADMIN, PerfilUsuario.GERENTE, PerfilUsuario.MECANICO}
    ),
    AcaoPermissao.OPERAR_FINANCEIRO: frozenset(
        {PerfilUsuario.ADMIN, PerfilUsuario.GERENTE}
    ),
    AcaoPermissao.VISUALIZAR_BI: frozenset(
        {PerfilUsuario.ADMIN, PerfilUsuario.GERENTE}
    ),
}


def validar_usuario_ativo(usuario: Usuario) -> PerfilUsuario:
    if not usuario.ativo:
        raise UsuarioInativoError(
            f"O usuário '{usuario.email}' está inativo. Contate o administrador."
        )
    return PerfilUsuario(usuario.perfil)


def pode_acessar_modulo(usuario: Usuario, modulo: ModuloSistema) -> bool:
    if not usuario.ativo:
        return False
    perfil = PerfilUsuario(usuario.perfil)
    return perfil in PERFIS_POR_MODULO[modulo]


def modulos_visiveis(usuario: Usuario) -> list[ModuloSistema]:
    if not usuario.ativo:
        return []
    perfil = PerfilUsuario(usuario.perfil)
    return [mod for mod, perfis in PERFIS_POR_MODULO.items() if perfil in perfis]


def tem_permissao(usuario: Usuario, acao: AcaoPermissao) -> bool:
    if not usuario.ativo:
        return False
    perfil = PerfilUsuario(usuario.perfil)
    return perfil in PERFIS_POR_ACAO[acao]


def exigir_permissao(usuario: Usuario, acao: AcaoPermissao) -> None:
    perfil = validar_usuario_ativo(usuario)
    if perfil not in PERFIS_POR_ACAO[acao]:
        raise PermissaoNegadaError(
            f"Perfil '{perfil.value}' não possui permissão para '{acao.value}'."
        )


def exigir_perfis(usuario: Usuario, perfis_permitidos: Iterable[PerfilUsuario]) -> None:
    perfil = validar_usuario_ativo(usuario)
    permitidos = set(perfis_permitidos)
    if perfil not in permitidos:
        nomes = ", ".join(sorted(p.value for p in permitidos))
        raise PermissaoNegadaError(
            f"Ação restrita aos perfis [{nomes}]. Perfil atual: '{perfil.value}'."
        )


def resolver_ator_autorizado(session: Session, ator: Usuario) -> tuple[Usuario, Usuario]:
    """
    Recarrega o usuário real no banco para garantir existência e status ativo.
    Retorna (ator_real_db, ator_efetivo_para_rbac):
    - Nunca permite escalação de privilégio: não-ADMIN usa sempre o perfil gravado no banco.
    - Se o usuário real no banco é ADMIN e está simulando um perfil menor na sessão,
      preserva o perfil simulado para respeitar as travas durante testes/demonstração.
    """
    ator_db = session.get(Usuario, ator.id)
    if ator_db is None:
        raise EntidadeNaoEncontradaError("Usuário autenticado não encontrado no banco.")
    validar_usuario_ativo(ator_db)

    if (
        ator_db.perfil == PerfilUsuario.ADMIN.value
        and ator.perfil != PerfilUsuario.ADMIN.value
    ):
        efetivo = copy(ator_db)
        efetivo.perfil = ator.perfil
        return ator_db, efetivo

    return ator_db, ator_db
