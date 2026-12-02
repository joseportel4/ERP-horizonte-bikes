from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy.orm import Session

from src.config.database import transacao_atomica
from src.models.cadastros import Fornecedor, Usuario
from src.repositories.fornecedor_repository import FornecedorRepository
from src.schemas.cadastros import FornecedorWriteDTO
from src.schemas.comum import ResultadoPaginado
from src.services.exceptions import EntidadeNaoEncontradaError, RegraNegocioError
from src.services.rbac import (
    AcaoPermissao,
    exigir_permissao,
    resolver_ator_autorizado,
)


class FornecedorService:
    """Regras de negócio de Fornecedores — acesso restrito a ADMIN e GERENTE."""

    def __init__(self, repo: Optional[FornecedorRepository] = None) -> None:
        self.repo = repo or FornecedorRepository()

    def listar_fornecedores(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = True,
    ) -> list[Fornecedor]:
        _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
        exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)
        return self.repo.listar(session, busca=busca, apenas_ativos=apenas_ativos)

    def listar_fornecedores_paginado(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = True,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[Fornecedor]:
        _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
        exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)
        return self.repo.listar_paginado(
            session,
            busca=busca,
            apenas_ativos=apenas_ativos,
            pagina=pagina,
            tamanho_pagina=tamanho_pagina,
        )

    def buscar_fornecedores_rapido(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        incluir_id: Optional[uuid.UUID] = None,
        limite: int = 20,
    ) -> list[Fornecedor]:
        """Busca filtrada com LIMIT para modais de vínculo (ex.: Compras)."""
        _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
        exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_COMPRAS)
        lista = self.repo.buscar_rapido_ativos(session, busca=busca, limite=limite)
        if incluir_id is not None and all(f.id != incluir_id for f in lista):
            fixo = self.repo.buscar_por_id(session, incluir_id)
            if fixo is not None:
                lista.insert(0, fixo)
        return lista

    def criar_fornecedor(
        self,
        session: Session,
        ator: Usuario,
        dados: FornecedorWriteDTO,
    ) -> Fornecedor:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)

            existente = self.repo.buscar_por_cnpj_cpf(session, dados.cnpj_cpf)
            if existente is not None:
                raise RegraNegocioError(
                    f"Já existe um fornecedor cadastrado com o documento '{dados.cnpj_cpf}'."
                )

            fornecedor = Fornecedor(
                razao_social=dados.razao_social,
                nome_fantasia=dados.nome_fantasia,
                cnpj_cpf=dados.cnpj_cpf,
                contato_nome=dados.contato_nome,
                telefone=dados.telefone,
                email=dados.email,
                observacoes=dados.observacoes,
                ativo=True,
            )
            return self.repo.salvar(session, fornecedor)

    def atualizar_fornecedor(
        self,
        session: Session,
        ator: Usuario,
        fornecedor_id: uuid.UUID,
        dados: FornecedorWriteDTO,
    ) -> Fornecedor:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)

            fornecedor = self._obter_obrigatorio(session, fornecedor_id)
            if dados.cnpj_cpf != fornecedor.cnpj_cpf:
                existente = self.repo.buscar_por_cnpj_cpf(session, dados.cnpj_cpf)
                if existente is not None and existente.id != fornecedor.id:
                    raise RegraNegocioError(
                        f"Já existe outro fornecedor com o documento '{dados.cnpj_cpf}'."
                    )

            fornecedor.razao_social = dados.razao_social
            fornecedor.nome_fantasia = dados.nome_fantasia
            fornecedor.cnpj_cpf = dados.cnpj_cpf
            fornecedor.contato_nome = dados.contato_nome
            fornecedor.telefone = dados.telefone
            fornecedor.email = dados.email
            fornecedor.observacoes = dados.observacoes
            return self.repo.salvar(session, fornecedor)

    def alterar_status_fornecedor(
        self,
        session: Session,
        ator: Usuario,
        fornecedor_id: uuid.UUID,
        ativo: bool,
    ) -> Fornecedor:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)

            fornecedor = self._obter_obrigatorio(session, fornecedor_id)
            fornecedor.ativo = ativo
            return self.repo.salvar(session, fornecedor)

    def _obter_obrigatorio(
        self, session: Session, fornecedor_id: uuid.UUID
    ) -> Fornecedor:
        fornecedor = self.repo.buscar_por_id(session, fornecedor_id)
        if fornecedor is None:
            raise EntidadeNaoEncontradaError("Fornecedor não encontrado.")
        return fornecedor
