from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy.orm import Session

from src.config.database import transacao_atomica
from src.models.base import StatusCompra, utc_now
from src.models.cadastros import Fornecedor, Produto, Usuario
from src.models.compras import Compra, ItemCompra
from src.repositories.catalogo_repository import ProdutoRepository
from src.repositories.compra_repository import CompraRepository
from src.repositories.estoque_repository import EstoqueRepository
from src.repositories.financeiro_repository import FinanceiroRepository
from src.repositories.fornecedor_repository import FornecedorRepository
from src.schemas.compras import (
    CancelamentoCompraDTO,
    CompraDetalheDTO,
    CompraVisaoDTO,
    CompraWriteDTO,
    ItemCompraVisaoDTO,
    RecebimentoCompraDTO,
    ResumoComprasDTO,
)
from src.schemas.comum import ResultadoPaginado
from src.services.estoque_service import EstoqueService
from src.services.exceptions import (
    EntidadeNaoEncontradaError,
    PermissaoNegadaError,
    RegraNegocioError,
)
from src.services.financeiro_service import (
    FinanceiroService,
    projetar_lancamento_visao,
)
from src.services.rbac import (
    AcaoPermissao,
    ModuloSistema,
    exigir_permissao,
    pode_acessar_modulo,
    resolver_ator_autorizado,
)


class CompraService:
    """
    Ciclo completo de Compras e Recebimento Integrado (RN-CMP-01 a RN-CMP-04, RN-GER-02).
    Coordena atomicamente Compras -> Estoque (ENTRADA_COMPRA / custo_medio) -> Financeiro (Contas a Pagar).
    """

    def __init__(
        self,
        compra_repo: Optional[CompraRepository] = None,
        fornecedor_repo: Optional[FornecedorRepository] = None,
        produto_repo: Optional[ProdutoRepository] = None,
        estoque_repo: Optional[EstoqueRepository] = None,
        financeiro_repo: Optional[FinanceiroRepository] = None,
        estoque_service: Optional[EstoqueService] = None,
        financeiro_service: Optional[FinanceiroService] = None,
    ) -> None:
        self.compra_repo = compra_repo or CompraRepository()
        self.fornecedor_repo = fornecedor_repo or FornecedorRepository()
        self.produto_repo = produto_repo or ProdutoRepository()
        self.estoque_repo = estoque_repo or EstoqueRepository()
        self.financeiro_repo = financeiro_repo or FinanceiroRepository()
        self.estoque_service = estoque_service or EstoqueService(repo=self.estoque_repo)
        self.financeiro_service = financeiro_service or FinanceiroService(
            repo=self.financeiro_repo
        )

    # -------------------------------------------------------------------------
    # CONSULTAS E DETALHAMENTO
    # -------------------------------------------------------------------------

    def obter_resumo(
        self,
        session: Session,
        ator: Usuario,
        *,
        referencia_hoje: Optional[date] = None,
    ) -> ResumoComprasDTO:
        self._autorizar_acesso_compras(session, ator)
        abertos, recebidas_mes, valor_mes = self.compra_repo.obter_resumo_compras(
            session, referencia_hoje=referencia_hoje
        )
        _ativos, criticos, _zerados, _valor_est = self.estoque_repo.obter_resumo_estoque(
            session
        )
        return ResumoComprasDTO(
            pedidos_abertos=abertos,
            recebidas_mes_atual=recebidas_mes,
            valor_recebido_mes_atual=valor_mes,
            itens_estoque_critico=criticos,
        )

    def listar_compras_paginado(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        status: Optional[str] = None,
        fornecedor_id: Optional[uuid.UUID] = None,
        data_inicial: Optional[date] = None,
        data_final: Optional[date] = None,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[CompraVisaoDTO]:
        self._autorizar_acesso_compras(session, ator)

        if data_inicial and data_final and data_inicial > data_final:
            raise RegraNegocioError(
                "A data inicial do filtro não pode ser posterior à data final."
            )

        pag = self.compra_repo.listar_paginado(
            session,
            busca=busca,
            status=status,
            fornecedor_id=fornecedor_id,
            data_inicial=data_inicial,
            data_final=data_final,
            pagina=pagina,
            tamanho_pagina=tamanho_pagina,
        )
        dtos = [self._projetar_compra_resumo(c) for c in pag.itens]
        return ResultadoPaginado(
            itens=dtos,
            total=pag.total,
            pagina=pag.pagina,
            tamanho_pagina=pag.tamanho_pagina,
        )

    def detalhar_compra(
        self, session: Session, ator: Usuario, compra_id: uuid.UUID
    ) -> CompraDetalheDTO:
        self._autorizar_acesso_compras(session, ator)
        compra = self.compra_repo.buscar_por_id(session, compra_id)
        if compra is None:
            raise EntidadeNaoEncontradaError("Pedido de compra não encontrado.")

        lancamentos = self.financeiro_repo.listar_por_compra(session, compra.id)
        return self._projetar_compra_detalhe(compra, lancamentos)

    # -------------------------------------------------------------------------
    # CRIAÇÃO, EDIÇÃO, RECEBIMENTO E ESTORNO ATÔMICO
    # -------------------------------------------------------------------------

    def criar_pedido_compra(
        self, session: Session, ator: Usuario, dados: CompraWriteDTO
    ) -> Compra:
        """RN-CMP-01 / RN-CMP-02: Registra pedido em status ABERTA (sem impacto em estoque/financeiro)."""
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_COMPRAS)

            compra = self._criar_compra_aberta_na_sessao(session, ator_db, dados)
            return self._recarregar_compra(session, compra.id)

    def criar_e_receber_compra(
        self,
        session: Session,
        ator: Usuario,
        dados_compra: CompraWriteDTO,
        dados_recebimento: RecebimentoCompraDTO,
    ) -> Compra:
        """
        Atalho operacional atômico ('Salvar e já confirmar recebimento'):
        cria o pedido e já executa a entrada física no estoque + Contas a Pagar em uma única transação.
        Se qualquer validação falhar, nenhum pedido órfão fica gravado.
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_COMPRAS)

            compra = self._criar_compra_aberta_na_sessao(session, ator_db, dados_compra)
            self._confirmar_recebimento_na_sessao(
                session,
                ator_db=ator_db,
                compra=compra,
                dados=dados_recebimento,
            )
            return self._recarregar_compra(session, compra.id)

    def atualizar_pedido_aberto(
        self,
        session: Session,
        ator: Usuario,
        compra_id: uuid.UUID,
        dados: CompraWriteDTO,
    ) -> Compra:
        """Atualiza cabeçalho e itens apenas enquanto a compra estiver em status ABERTA (RN-CMP-04)."""
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_COMPRAS)

            compra = self.compra_repo.buscar_por_id(
                session, compra_id, para_atualizacao=True
            )
            if compra is None:
                raise EntidadeNaoEncontradaError("Pedido de compra não encontrado.")
            if compra.status != StatusCompra.ABERTA.value:
                raise RegraNegocioError(
                    f"Compras com status '{compra.status}' não podem ser editadas (RN-CMP-04)."
                )

            fornecedor = self._validar_fornecedor_ativo(session, dados.fornecedor_id)
            self._validar_produtos_ativos(session, dados)

            novos_itens: list[ItemCompra] = []
            valor_total = Decimal("0.00")
            existentes_por_prod = {it.produto_id: it for it in compra.itens}

            for item_dto in dados.itens:
                subtotal = item_dto.subtotal
                valor_total += subtotal
                atual = existentes_por_prod.get(item_dto.produto_id)
                if atual is not None:
                    atual.quantidade = item_dto.quantidade
                    atual.custo_unitario = item_dto.custo_unitario
                    atual.subtotal = subtotal
                    novos_itens.append(atual)
                else:
                    novos_itens.append(
                        ItemCompra(
                            produto_id=item_dto.produto_id,
                            quantidade=item_dto.quantidade,
                            custo_unitario=item_dto.custo_unitario,
                            subtotal=subtotal,
                        )
                    )

            compra.fornecedor_id = fornecedor.id
            compra.numero_nota = dados.numero_nota
            compra.data_emissao = dados.data_emissao
            compra.observacoes = dados.observacoes
            compra.valor_total = valor_total.quantize(Decimal("0.01"))
            compra.itens = novos_itens

            self.compra_repo.salvar(session, compra)
            return self._recarregar_compra(session, compra.id)

    def receber_compra(
        self,
        session: Session,
        ator: Usuario,
        compra_id: uuid.UUID,
        dados: RecebimentoCompraDTO,
    ) -> Compra:
        """RN-CMP-03: Transição atômica ABERTA -> RECEBIDA (Estoque + Custo Médio + Contas a Pagar)."""
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_COMPRAS)

            compra = self.compra_repo.buscar_por_id(
                session, compra_id, para_atualizacao=True
            )
            if compra is None:
                raise EntidadeNaoEncontradaError("Pedido de compra não encontrado.")

            self._confirmar_recebimento_na_sessao(
                session,
                ator_db=ator_db,
                compra=compra,
                dados=dados,
            )
            return self._recarregar_compra(session, compra.id)

    def cancelar_ou_estornar_compra(
        self,
        session: Session,
        ator: Usuario,
        compra_id: uuid.UUID,
        dados: CancelamentoCompraDTO,
    ) -> Compra:
        """
        - Se ABERTA: cancela o pedido sem impacto em estoque ou financeiro (OPERAR_COMPRAS).
        - Se RECEBIDA: executa estorno atômico completo de estoque (ESTORNO_COMPRA) e financeiro
          (cancelamento de pendentes + recomposição de parcelas pagas) (RN-CMP-04 / ESTORNAR_OPERACAO).
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)

            compra = self.compra_repo.buscar_por_id(
                session, compra_id, para_atualizacao=True
            )
            if compra is None:
                raise EntidadeNaoEncontradaError("Pedido de compra não encontrado.")

            if compra.status == StatusCompra.CANCELADA.value:
                raise RegraNegocioError("Esta compra já está cancelada.")

            if compra.status == StatusCompra.ABERTA.value:
                exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_COMPRAS)
                compra.status = StatusCompra.CANCELADA.value
                compra.cancelada_em = utc_now()
                compra.motivo_cancelamento = dados.motivo
                self.compra_repo.salvar(session, compra)
                return self._recarregar_compra(session, compra.id)

            # Status RECEBIDA -> Estorno Integrado
            exigir_permissao(ator_rbac, AcaoPermissao.ESTORNAR_OPERACAO)

            itens_tuplas = [
                (it.produto_id, it.quantidade, it.custo_unitario) for it in compra.itens
            ]
            self.estoque_service.estornar_entrada_compra_na_sessao(
                session,
                usuario_id=ator_db.id,
                compra_id=compra.id,
                codigo_compra=compra.codigo,
                motivo=dados.motivo,
                itens=itens_tuplas,
            )
            self.financeiro_service.estornar_lancamentos_compra_na_sessao(
                session,
                usuario_id=ator_db.id,
                compra_id=compra.id,
                codigo_compra=compra.codigo,
                motivo=dados.motivo,
            )

            compra.status = StatusCompra.CANCELADA.value
            compra.cancelada_em = utc_now()
            compra.motivo_cancelamento = dados.motivo
            self.compra_repo.salvar(session, compra)
            return self._recarregar_compra(session, compra.id)

    # -------------------------------------------------------------------------
    # ROTINAS INTERNAS E VALIDAÇÕES
    # -------------------------------------------------------------------------

    def _criar_compra_aberta_na_sessao(
        self, session: Session, ator_db: Usuario, dados: CompraWriteDTO
    ) -> Compra:
        fornecedor = self._validar_fornecedor_ativo(session, dados.fornecedor_id)
        self._validar_produtos_ativos(session, dados)

        codigo = self.compra_repo.gerar_proximo_codigo(session, dados.data_emissao.year)
        itens_orm: list[ItemCompra] = []
        valor_total = Decimal("0.00")

        for item_dto in dados.itens:
            subtotal = item_dto.subtotal
            valor_total += subtotal
            itens_orm.append(
                ItemCompra(
                    produto_id=item_dto.produto_id,
                    quantidade=item_dto.quantidade,
                    custo_unitario=item_dto.custo_unitario,
                    subtotal=subtotal,
                )
            )

        compra = Compra(
            codigo=codigo,
            fornecedor_id=fornecedor.id,
            usuario_id=ator_db.id,
            numero_nota=dados.numero_nota,
            status=StatusCompra.ABERTA.value,
            valor_total=valor_total.quantize(Decimal("0.01")),
            data_emissao=dados.data_emissao,
            observacoes=dados.observacoes,
            itens=itens_orm,
        )
        compra.fornecedor = fornecedor
        return self.compra_repo.salvar(session, compra)

    def _confirmar_recebimento_na_sessao(
        self,
        session: Session,
        *,
        ator_db: Usuario,
        compra: Compra,
        dados: RecebimentoCompraDTO,
    ) -> None:
        if compra.status != StatusCompra.ABERTA.value:
            raise RegraNegocioError(
                f"Apenas pedidos em status 'ABERTA' podem ser recebidos (status atual: '{compra.status}')."
            )
        if not compra.itens:
            raise RegraNegocioError("O pedido de compra não possui itens para recebimento.")

        fornecedor = self._validar_fornecedor_ativo(session, compra.fornecedor_id)

        if dados.numero_nota is not None:
            compra.numero_nota = dados.numero_nota
        compra.status = StatusCompra.RECEBIDA.value
        compra.recebida_em = utc_now()
        compra.recebido_por_id = ator_db.id
        self.compra_repo.salvar(session, compra)

        itens_tuplas = [
            (it.produto_id, it.quantidade, it.custo_unitario) for it in compra.itens
        ]
        self.estoque_service.aplicar_entrada_compra_na_sessao(
            session,
            usuario_id=ator_db.id,
            compra_id=compra.id,
            codigo_compra=compra.codigo,
            itens=itens_tuplas,
        )

        nome_forn = fornecedor.nome_fantasia or fornecedor.razao_social
        self.financeiro_service.gerar_contas_pagar_compra_na_sessao(
            session,
            usuario_id=ator_db.id,
            compra_id=compra.id,
            codigo_compra=compra.codigo,
            fornecedor_nome=nome_forn,
            valor_total=compra.valor_total,
            data_competencia=compra.data_emissao,
            condicao=dados.condicao_pagamento,
            observacoes=dados.observacoes_financeiras,
        )

    def _autorizar_acesso_compras(
        self, session: Session, ator: Usuario
    ) -> tuple[Usuario, Usuario]:
        ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
        if not pode_acessar_modulo(ator_rbac, ModuloSistema.COMPRAS):
            raise PermissaoNegadaError("Sem permissão para acessar o módulo de Compras.")
        return ator_db, ator_rbac

    def _validar_fornecedor_ativo(
        self, session: Session, fornecedor_id: uuid.UUID
    ) -> Fornecedor:
        fornecedor = self.fornecedor_repo.buscar_por_id(session, fornecedor_id)
        if fornecedor is None:
            raise EntidadeNaoEncontradaError("Fornecedor não encontrado.")
        if not fornecedor.ativo:
            raise RegraNegocioError(
                f"O fornecedor '{fornecedor.razao_social}' está inativo e não pode receber novos pedidos."
            )
        return fornecedor

    def _validar_produtos_ativos(
        self, session: Session, dados: CompraWriteDTO
    ) -> dict[uuid.UUID, Produto]:
        mapa: dict[uuid.UUID, Produto] = {}
        for item in dados.itens:
            prod = self.produto_repo.buscar_por_id(session, item.produto_id)
            if prod is None:
                raise EntidadeNaoEncontradaError("Produto informado no pedido não existe.")
            if not prod.ativo:
                raise RegraNegocioError(
                    f"O item '{prod.sku} — {prod.nome}' está inativo e não pode ser incluído em compras."
                )
            mapa[prod.id] = prod
        return mapa

    def _recarregar_compra(self, session: Session, compra_id: uuid.UUID) -> Compra:
        recarregada = self.compra_repo.buscar_por_id(session, compra_id)
        if recarregada is None:
            raise EntidadeNaoEncontradaError("Pedido de compra não encontrado.")
        return recarregada

    @staticmethod
    def _projetar_compra_resumo(compra: Compra) -> CompraVisaoDTO:
        nome_forn = "—"
        doc_forn = "—"
        if compra.fornecedor is not None:
            nome_forn = compra.fornecedor.nome_fantasia or compra.fornecedor.razao_social
            doc_forn = compra.fornecedor.cnpj_cpf

        qtd_unidades = sum(it.quantidade for it in compra.itens)
        return CompraVisaoDTO(
            id=compra.id,
            codigo=compra.codigo,
            fornecedor_id=compra.fornecedor_id,
            fornecedor_nome=nome_forn,
            fornecedor_documento=doc_forn,
            numero_nota=compra.numero_nota,
            status=compra.status,
            valor_total=compra.valor_total,
            qtd_itens_distintos=len(compra.itens),
            qtd_unidades_total=qtd_unidades,
            data_emissao=compra.data_emissao,
            criado_em=compra.criado_em,
            recebida_em=compra.recebida_em,
            cancelada_em=compra.cancelada_em,
            usuario_nome=compra.usuario.nome if compra.usuario else "—",
            recebido_por_nome=(
                compra.recebido_por.nome if compra.recebido_por is not None else None
            ),
            motivo_cancelamento=compra.motivo_cancelamento,
            observacoes=compra.observacoes,
        )

    def _projetar_compra_detalhe(
        self, compra: Compra, lancamentos: list
    ) -> CompraDetalheDTO:
        resumo = self._projetar_compra_resumo(compra)
        itens_dto = [
            ItemCompraVisaoDTO(
                id=it.id,
                produto_id=it.produto_id,
                produto_sku=it.produto.sku if it.produto else "—",
                produto_nome=it.produto.nome if it.produto else "—",
                produto_tipo=it.produto.tipo_item if it.produto else "—",
                produto_unidade=it.produto.unidade if it.produto else "UN",
                estoque_atual_produto=it.produto.estoque_atual if it.produto else 0,
                custo_medio_atual_produto=(
                    it.produto.custo_medio if it.produto else Decimal("0.00")
                ),
                quantidade=it.quantidade,
                custo_unitario=it.custo_unitario,
                subtotal=it.subtotal,
            )
            for it in compra.itens
        ]
        parcelas_dto = [projetar_lancamento_visao(l) for l in lancamentos]
        return CompraDetalheDTO(
            **resumo.model_dump(),
            itens=itens_dto,
            parcelas=parcelas_dto,
        )
