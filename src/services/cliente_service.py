from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy.orm import Session

from src.config.database import transacao_atomica
from src.models.cadastros import BicicletaCliente, Cliente, Usuario
from src.repositories.cliente_repository import BicicletaRepository, ClienteRepository
from src.schemas.cadastros import BicicletaWriteDTO, ClienteWriteDTO
from src.schemas.comum import ResultadoPaginado
from src.services.exceptions import EntidadeNaoEncontradaError, RegraNegocioError
from src.services.rbac import (
    AcaoPermissao,
    exigir_permissao,
    resolver_ator_autorizado,
)


class ClienteService:
    """Regras de negócio de Clientes e Bicicletas (RN-CAD-01, RN-CAD-02, RN-CAD-03)."""

    def __init__(
        self,
        cliente_repo: Optional[ClienteRepository] = None,
        bike_repo: Optional[BicicletaRepository] = None,
    ) -> None:
        self.cliente_repo = cliente_repo or ClienteRepository()
        self.bike_repo = bike_repo or BicicletaRepository()

    def listar_clientes(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = True,
    ) -> list[Cliente]:
        resolver_ator_autorizado(session, ator)
        return self.cliente_repo.listar(
            session, busca=busca, apenas_ativos=apenas_ativos
        )

    def listar_clientes_paginado(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = True,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[Cliente]:
        resolver_ator_autorizado(session, ator)
        return self.cliente_repo.listar_paginado(
            session,
            busca=busca,
            apenas_ativos=apenas_ativos,
            pagina=pagina,
            tamanho_pagina=tamanho_pagina,
        )

    def buscar_clientes_rapido(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        limite: int = 20,
    ) -> list[Cliente]:
        resolver_ator_autorizado(session, ator)
        return self.cliente_repo.buscar_rapido_ativos(
            session, busca=busca, limite=limite
        )

    def obter_cliente_por_id(
        self, session: Session, ator: Usuario, cliente_id: uuid.UUID
    ) -> Cliente:
        resolver_ator_autorizado(session, ator)
        return self._obter_cliente_obrigatorio(session, cliente_id)

    def criar_cliente(
        self,
        session: Session,
        ator: Usuario,
        dados: ClienteWriteDTO,
    ) -> Cliente:
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CLIENTES_BIKES)

            if dados.cpf_cnpj:
                existente = self.cliente_repo.buscar_por_cpf_cnpj(
                    session, dados.cpf_cnpj
                )
                if existente is not None:
                    raise RegraNegocioError(
                        f"Já existe um cliente cadastrado com o documento '{dados.cpf_cnpj}'."
                    )

            cliente = Cliente(
                nome=dados.nome,
                cpf_cnpj=dados.cpf_cnpj,
                telefone=dados.telefone,
                email=dados.email,
                endereco=dados.endereco,
                observacoes=dados.observacoes,
                ativo=True,
                criado_por_id=ator_db.id,
            )
            return self.cliente_repo.salvar(session, cliente)

    def atualizar_cliente(
        self,
        session: Session,
        ator: Usuario,
        cliente_id: uuid.UUID,
        dados: ClienteWriteDTO,
    ) -> Cliente:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CLIENTES_BIKES)

            cliente = self._obter_cliente_obrigatorio(session, cliente_id)
            if dados.cpf_cnpj and dados.cpf_cnpj != cliente.cpf_cnpj:
                existente = self.cliente_repo.buscar_por_cpf_cnpj(
                    session, dados.cpf_cnpj
                )
                if existente is not None and existente.id != cliente.id:
                    raise RegraNegocioError(
                        f"Já existe outro cliente com o documento '{dados.cpf_cnpj}'."
                    )

            cliente.nome = dados.nome
            cliente.cpf_cnpj = dados.cpf_cnpj
            cliente.telefone = dados.telefone
            cliente.email = dados.email
            cliente.endereco = dados.endereco
            cliente.observacoes = dados.observacoes
            return self.cliente_repo.salvar(session, cliente)

    def alterar_status_cliente(
        self,
        session: Session,
        ator: Usuario,
        cliente_id: uuid.UUID,
        ativo: bool,
    ) -> Cliente:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CLIENTES_BIKES)

            cliente = self._obter_cliente_obrigatorio(session, cliente_id)
            cliente.ativo = ativo
            return self.cliente_repo.salvar(session, cliente)

    def listar_bicicletas_do_cliente(
        self,
        session: Session,
        ator: Usuario,
        cliente_id: uuid.UUID,
        *,
        apenas_ativas: bool = False,
    ) -> list[BicicletaCliente]:
        resolver_ator_autorizado(session, ator)
        self._obter_cliente_obrigatorio(session, cliente_id)
        return self.bike_repo.listar_por_cliente(
            session, cliente_id, apenas_ativas=apenas_ativas
        )

    def criar_bicicleta(
        self,
        session: Session,
        ator: Usuario,
        dados: BicicletaWriteDTO,
    ) -> BicicletaCliente:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.CADASTRAR_BIKE_OFICINA)

            cliente = self._obter_cliente_obrigatorio(session, dados.cliente_id)
            if not cliente.ativo:
                raise RegraNegocioError(
                    "Não é permitido vincular bicicleta a um cliente inativo."
                )

            bike = BicicletaCliente(
                cliente_id=cliente.id,
                marca=dados.marca,
                modelo=dados.modelo,
                aro=dados.aro,
                cor=dados.cor,
                numero_serie=dados.numero_serie,
                observacoes=dados.observacoes,
                ativo=True,
            )
            return self.bike_repo.salvar(session, bike)

    def atualizar_bicicleta(
        self,
        session: Session,
        ator: Usuario,
        bicicleta_id: uuid.UUID,
        dados: BicicletaWriteDTO,
    ) -> BicicletaCliente:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.CADASTRAR_BIKE_OFICINA)

            bike = self._obter_bicicleta_obrigatoria(session, bicicleta_id)
            cliente = self._obter_cliente_obrigatorio(session, dados.cliente_id)
            if not cliente.ativo:
                raise RegraNegocioError(
                    "Não é permitido vincular bicicleta a um cliente inativo."
                )

            bike.cliente_id = cliente.id
            bike.marca = dados.marca
            bike.modelo = dados.modelo
            bike.aro = dados.aro
            bike.cor = dados.cor
            bike.numero_serie = dados.numero_serie
            bike.observacoes = dados.observacoes
            return self.bike_repo.salvar(session, bike)

    def alterar_status_bicicleta(
        self,
        session: Session,
        ator: Usuario,
        bicicleta_id: uuid.UUID,
        ativo: bool,
    ) -> BicicletaCliente:
        """Inativação/reativação de bicicleta restrita ao Balcão e Gestão (vedada ao MECANICO)."""
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CLIENTES_BIKES)

            bike = self._obter_bicicleta_obrigatoria(session, bicicleta_id)
            bike.ativo = ativo
            return self.bike_repo.salvar(session, bike)

    def _obter_cliente_obrigatorio(
        self, session: Session, cliente_id: uuid.UUID
    ) -> Cliente:
        cliente = self.cliente_repo.buscar_por_id(session, cliente_id)
        if cliente is None:
            raise EntidadeNaoEncontradaError("Cliente não encontrado.")
        return cliente

    def _obter_bicicleta_obrigatoria(
        self, session: Session, bicicleta_id: uuid.UUID
    ) -> BicicletaCliente:
        bike = self.bike_repo.buscar_por_id(session, bicicleta_id)
        if bike is None:
            raise EntidadeNaoEncontradaError("Bicicleta não encontrada.")
        return bike
