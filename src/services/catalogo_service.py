from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from src.config.database import transacao_atomica
from src.models.cadastros import CategoriaProduto, Produto, Servico, Usuario
from src.repositories.catalogo_repository import (
    CategoriaProdutoRepository,
    ProdutoRepository,
    ServicoRepository,
)
from src.schemas.cadastros import (
    CategoriaProdutoWriteDTO,
    ProdutoVisaoDTO,
    ProdutoWriteDTO,
    ServicoWriteDTO,
)
from src.schemas.comum import ResultadoPaginado
from src.services.exceptions import EntidadeNaoEncontradaError, RegraNegocioError
from src.services.rbac import (
    AcaoPermissao,
    exigir_permissao,
    resolver_ator_autorizado,
    tem_permissao,
)


class CatalogoService:
    """
    Regras de Categorias, Produtos/Insumos e Serviços (RN-CAD-01, RN-CAD-02, RN-CAD-04, RN-EST-02).
    Garante sigilo de `custo_medio` para perfis operacionais e bloqueia edição direta de saldo/custo.
    """

    def __init__(
        self,
        cat_repo: Optional[CategoriaProdutoRepository] = None,
        prod_repo: Optional[ProdutoRepository] = None,
        srv_repo: Optional[ServicoRepository] = None,
    ) -> None:
        self.cat_repo = cat_repo or CategoriaProdutoRepository()
        self.prod_repo = prod_repo or ProdutoRepository()
        self.srv_repo = srv_repo or ServicoRepository()

    # -------------------------------------------------------------------------
    # CATEGORIAS DE PRODUTO
    # -------------------------------------------------------------------------

    def listar_categorias(
        self, session: Session, ator: Usuario, *, apenas_ativas: bool = True
    ) -> list[CategoriaProduto]:
        resolver_ator_autorizado(session, ator)
        return self.cat_repo.listar(session, apenas_ativas=apenas_ativas)

    def criar_categoria(
        self,
        session: Session,
        ator: Usuario,
        dados: CategoriaProdutoWriteDTO,
    ) -> CategoriaProduto:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)

            if self.cat_repo.buscar_por_nome(session, dados.nome) is not None:
                raise RegraNegocioError(
                    f"Já existe uma categoria com o nome '{dados.nome}'."
                )

            categoria = CategoriaProduto(
                nome=dados.nome,
                descricao=dados.descricao,
                ativo=True,
            )
            return self.cat_repo.salvar(session, categoria)

    def atualizar_categoria(
        self,
        session: Session,
        ator: Usuario,
        categoria_id: uuid.UUID,
        dados: CategoriaProdutoWriteDTO,
    ) -> CategoriaProduto:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)

            categoria = self._obter_categoria_obrigatoria(session, categoria_id)
            existente = self.cat_repo.buscar_por_nome(session, dados.nome)
            if existente is not None and existente.id != categoria.id:
                raise RegraNegocioError(
                    f"Já existe outra categoria com o nome '{dados.nome}'."
                )

            categoria.nome = dados.nome
            categoria.descricao = dados.descricao
            return self.cat_repo.salvar(session, categoria)

    def alterar_status_categoria(
        self,
        session: Session,
        ator: Usuario,
        categoria_id: uuid.UUID,
        ativo: bool,
    ) -> CategoriaProduto:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)

            categoria = self._obter_categoria_obrigatoria(session, categoria_id)
            categoria.ativo = ativo
            return self.cat_repo.salvar(session, categoria)

    # -------------------------------------------------------------------------
    # PRODUTOS E INSUMOS
    # -------------------------------------------------------------------------

    def listar_produtos_visao(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        categoria_id: Optional[uuid.UUID] = None,
        tipo_item: Optional[str] = None,
        apenas_ativos: bool = True,
    ) -> list[ProdutoVisaoDTO]:
        _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
        pode_ver_custo = tem_permissao(ator_rbac, AcaoPermissao.VER_PRECO_CUSTO)

        produtos = self.prod_repo.listar(
            session,
            busca=busca,
            categoria_id=categoria_id,
            tipo_item=tipo_item,
            apenas_ativos=apenas_ativos,
        )

        return [
            ProdutoVisaoDTO(
                id=p.id,
                categoria_id=p.categoria_id,
                categoria_nome=p.categoria.nome if p.categoria else "—",
                sku=p.sku,
                nome=p.nome,
                descricao=p.descricao,
                tipo_item=p.tipo_item,
                unidade=p.unidade,
                custo_medio=p.custo_medio if pode_ver_custo else None,
                preco_venda=p.preco_venda,
                estoque_atual=p.estoque_atual,
                estoque_minimo=p.estoque_minimo,
                localizacao=p.localizacao,
                ativo=p.ativo,
            )
            for p in produtos
        ]

    def listar_produtos_visao_paginado(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        categoria_id: Optional[uuid.UUID] = None,
        tipo_item: Optional[str] = None,
        apenas_ativos: bool = True,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[ProdutoVisaoDTO]:
        _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
        pode_ver_custo = tem_permissao(ator_rbac, AcaoPermissao.VER_PRECO_CUSTO)

        pag = self.prod_repo.listar_paginado(
            session,
            busca=busca,
            categoria_id=categoria_id,
            tipo_item=tipo_item,
            apenas_ativos=apenas_ativos,
            pagina=pagina,
            tamanho_pagina=tamanho_pagina,
        )
        dtos = [
            ProdutoVisaoDTO(
                id=p.id,
                categoria_id=p.categoria_id,
                categoria_nome=p.categoria.nome if p.categoria else "—",
                sku=p.sku,
                nome=p.nome,
                descricao=p.descricao,
                tipo_item=p.tipo_item,
                unidade=p.unidade,
                custo_medio=p.custo_medio if pode_ver_custo else None,
                preco_venda=p.preco_venda,
                estoque_atual=p.estoque_atual,
                estoque_minimo=p.estoque_minimo,
                localizacao=p.localizacao,
                ativo=p.ativo,
            )
            for p in pag.itens
        ]
        return ResultadoPaginado(
            itens=dtos,
            total=pag.total,
            pagina=pag.pagina,
            tamanho_pagina=pag.tamanho_pagina,
        )

    def buscar_produtos_rapido(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        tipo_item: Optional[str] = None,
        limite: int = 20,
    ) -> list[ProdutoVisaoDTO]:
        """Busca rápida (LIMIT 20) de produtos ativos respeitando sigilo de custo (RN-AUTH-02)."""
        _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
        pode_ver_custo = tem_permissao(ator_rbac, AcaoPermissao.VER_PRECO_CUSTO)
        produtos = self.prod_repo.buscar_rapido_ativos(
            session,
            busca=busca,
            tipo_item=tipo_item,
            limite=limite,
        )
        return [
            ProdutoVisaoDTO(
                id=p.id,
                categoria_id=p.categoria_id,
                categoria_nome=p.categoria.nome if p.categoria else "—",
                sku=p.sku,
                nome=p.nome,
                descricao=p.descricao,
                tipo_item=p.tipo_item,
                unidade=p.unidade,
                custo_medio=p.custo_medio if pode_ver_custo else None,
                preco_venda=p.preco_venda,
                estoque_atual=p.estoque_atual,
                estoque_minimo=p.estoque_minimo,
                localizacao=p.localizacao,
                ativo=p.ativo,
            )
            for p in produtos
        ]

    def criar_produto(
        self,
        session: Session,
        ator: Usuario,
        dados: ProdutoWriteDTO,
    ) -> Produto:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)

            categoria = self._obter_categoria_obrigatoria(session, dados.categoria_id)
            if not categoria.ativo:
                raise RegraNegocioError(
                    "Não é permitido cadastrar produto em uma categoria inativa."
                )

            if self.prod_repo.buscar_por_sku(session, dados.sku) is not None:
                raise RegraNegocioError(
                    f"Já existe um item cadastrado com o SKU '{dados.sku}'."
                )

            produto = Produto(
                categoria_id=categoria.id,
                sku=dados.sku,
                nome=dados.nome,
                descricao=dados.descricao,
                tipo_item=dados.tipo_item.value,
                unidade=dados.unidade,
                custo_medio=Decimal("0.00"),
                preco_venda=dados.preco_venda,
                estoque_atual=0,
                estoque_minimo=dados.estoque_minimo,
                localizacao=dados.localizacao,
                ativo=True,
            )
            return self.prod_repo.salvar(session, produto)

    def atualizar_produto(
        self,
        session: Session,
        ator: Usuario,
        produto_id: uuid.UUID,
        dados: ProdutoWriteDTO,
    ) -> Produto:
        """Atualiza dados cadastrais sem alterar estoque_atual nem custo_medio (RN-EST-02)."""
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)

            produto = self._obter_produto_obrigatorio(session, produto_id)
            categoria = self._obter_categoria_obrigatoria(session, dados.categoria_id)
            if not categoria.ativo and categoria.id != produto.categoria_id:
                raise RegraNegocioError(
                    "Não é permitido mover produto para uma categoria inativa."
                )

            existente = self.prod_repo.buscar_por_sku(session, dados.sku)
            if existente is not None and existente.id != produto.id:
                raise RegraNegocioError(
                    f"Já existe outro item cadastrado com o SKU '{dados.sku}'."
                )

            produto.categoria_id = categoria.id
            produto.sku = dados.sku
            produto.nome = dados.nome
            produto.descricao = dados.descricao
            produto.tipo_item = dados.tipo_item.value
            produto.unidade = dados.unidade
            produto.preco_venda = dados.preco_venda
            produto.estoque_minimo = dados.estoque_minimo
            produto.localizacao = dados.localizacao
            return self.prod_repo.salvar(session, produto)

    def alterar_status_produto(
        self,
        session: Session,
        ator: Usuario,
        produto_id: uuid.UUID,
        ativo: bool,
    ) -> Produto:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)

            produto = self._obter_produto_obrigatorio(session, produto_id)
            produto.ativo = ativo
            return self.prod_repo.salvar(session, produto)

    # -------------------------------------------------------------------------
    # SERVIÇOS DA OFICINA
    # -------------------------------------------------------------------------

    def listar_servicos(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = True,
    ) -> list[Servico]:
        resolver_ator_autorizado(session, ator)
        return self.srv_repo.listar(session, busca=busca, apenas_ativos=apenas_ativos)

    def listar_servicos_paginado(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        apenas_ativos: bool = True,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[Servico]:
        resolver_ator_autorizado(session, ator)
        return self.srv_repo.listar_paginado(
            session,
            busca=busca,
            apenas_ativos=apenas_ativos,
            pagina=pagina,
            tamanho_pagina=tamanho_pagina,
        )

    def buscar_servicos_rapido(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        limite: int = 20,
    ) -> list[Servico]:
        """Busca rápida (LIMIT 20) de serviços ativos para vinculação em Ordens de Serviço."""
        resolver_ator_autorizado(session, ator)
        return self.srv_repo.buscar_rapido_ativos(
            session, busca=busca, limite=limite
        )

    def criar_servico(
        self,
        session: Session,
        ator: Usuario,
        dados: ServicoWriteDTO,
    ) -> Servico:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)

            if self.srv_repo.buscar_por_codigo(session, dados.codigo) is not None:
                raise RegraNegocioError(
                    f"Já existe um serviço cadastrado com o código '{dados.codigo}'."
                )

            servico = Servico(
                codigo=dados.codigo,
                nome=dados.nome,
                descricao=dados.descricao,
                preco_base=dados.preco_base,
                tempo_estimado_min=dados.tempo_estimado_min,
                ativo=True,
            )
            return self.srv_repo.salvar(session, servico)

    def atualizar_servico(
        self,
        session: Session,
        ator: Usuario,
        servico_id: uuid.UUID,
        dados: ServicoWriteDTO,
    ) -> Servico:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)

            servico = self._obter_servico_obrigatorio(session, servico_id)
            existente = self.srv_repo.buscar_por_codigo(session, dados.codigo)
            if existente is not None and existente.id != servico.id:
                raise RegraNegocioError(
                    f"Já existe outro serviço cadastrado com o código '{dados.codigo}'."
                )

            servico.codigo = dados.codigo
            servico.nome = dados.nome
            servico.descricao = dados.descricao
            servico.preco_base = dados.preco_base
            servico.tempo_estimado_min = dados.tempo_estimado_min
            return self.srv_repo.salvar(session, servico)

    def alterar_status_servico(
        self,
        session: Session,
        ator: Usuario,
        servico_id: uuid.UUID,
        ativo: bool,
    ) -> Servico:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.GERENCIAR_CATALOGO_FORNECEDORES)

            servico = self._obter_servico_obrigatorio(session, servico_id)
            servico.ativo = ativo
            return self.srv_repo.salvar(session, servico)

    def _obter_categoria_obrigatoria(
        self, session: Session, categoria_id: uuid.UUID
    ) -> CategoriaProduto:
        cat = self.cat_repo.buscar_por_id(session, categoria_id)
        if cat is None:
            raise EntidadeNaoEncontradaError("Categoria de produto não encontrada.")
        return cat

    def _obter_produto_obrigatorio(
        self, session: Session, produto_id: uuid.UUID
    ) -> Produto:
        prod = self.prod_repo.buscar_por_id(session, produto_id)
        if prod is None:
            raise EntidadeNaoEncontradaError("Produto não encontrado.")
        return prod

    def _obter_servico_obrigatorio(
        self, session: Session, servico_id: uuid.UUID
    ) -> Servico:
        srv = self.srv_repo.buscar_por_id(session, servico_id)
        if srv is None:
            raise EntidadeNaoEncontradaError("Serviço não encontrado.")
        return srv
