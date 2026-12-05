from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy.orm import Session

from src.config.database import transacao_atomica
from src.models.base import PerfilUsuario, StatusVenda, TipoItem, utc_now
from src.models.cadastros import Cliente, Produto, Usuario
from src.models.vendas import ItemVenda, Venda
from src.repositories.catalogo_repository import ProdutoRepository
from src.repositories.cliente_repository import ClienteRepository
from src.repositories.estoque_repository import EstoqueRepository
from src.repositories.financeiro_repository import FinanceiroRepository
from src.repositories.usuario_repository import UsuarioRepository
from src.repositories.venda_repository import VendaRepository
from src.schemas.comum import ResultadoPaginado
from src.schemas.vendas import (
    CancelamentoVendaDTO,
    ConclusaoVendaDTO,
    FORMAS_PAGAMENTO_VENDA_VALIDAS,
    ItemVendaVisaoDTO,
    ResumoVendasDTO,
    VendaDetalheDTO,
    VendaOrcamentoWriteDTO,
    VendaVisaoDTO,
    eh_pagamento_a_vista,
)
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
    tem_permissao,
)

LIMITE_DESCONTO_ATENDENTE = Decimal("0.10")
LIMITE_DESCONTO_GESTAO = Decimal("0.30")

PERFIS_VENDEDORES_VALIDOS = frozenset(
    {
        PerfilUsuario.ATENDENTE.value,
        PerfilUsuario.GERENTE.value,
        PerfilUsuario.ADMIN.value,
    }
)


class VendaService:
    """
    Ciclo comercial completo de Vendas de Balcão e Orçamentos (RN-VEN-01 a RN-VEN-06, RN-GER-02).
    Coordena atomicamente Vendas -> Estoque (SAIDA_VENDA / custo congelado) -> Financeiro (Contas a Receber).
    """

    def __init__(
        self,
        venda_repo: Optional[VendaRepository] = None,
        cliente_repo: Optional[ClienteRepository] = None,
        produto_repo: Optional[ProdutoRepository] = None,
        usuario_repo: Optional[UsuarioRepository] = None,
        estoque_repo: Optional[EstoqueRepository] = None,
        financeiro_repo: Optional[FinanceiroRepository] = None,
        estoque_service: Optional[EstoqueService] = None,
        financeiro_service: Optional[FinanceiroService] = None,
    ) -> None:
        self.venda_repo = venda_repo or VendaRepository()
        self.cliente_repo = cliente_repo or ClienteRepository()
        self.produto_repo = produto_repo or ProdutoRepository()
        self.usuario_repo = usuario_repo or UsuarioRepository()
        self.estoque_repo = estoque_repo or EstoqueRepository()
        self.financeiro_repo = financeiro_repo or FinanceiroRepository()
        self.estoque_service = estoque_service or EstoqueService(repo=self.estoque_repo)
        self.financeiro_service = financeiro_service or FinanceiroService(
            repo=self.financeiro_repo
        )

    # -------------------------------------------------------------------------
    # CONSULTAS E DETALHAMENTO COM SIGILO DE CUSTO (RN-AUTH-02)
    # -------------------------------------------------------------------------

    def obter_resumo(
        self,
        session: Session,
        ator: Usuario,
        *,
        referencia_hoje: Optional[date] = None,
    ) -> ResumoVendasDTO:
        self._autorizar_acesso_vendas(session, ator)
        orcamentos, concluidas_mes, fat_mes, ticket_mes = (
            self.venda_repo.obter_resumo_vendas(session, referencia_hoje=referencia_hoje)
        )
        return ResumoVendasDTO(
            orcamentos_abertos=orcamentos,
            vendas_concluidas_mes=concluidas_mes,
            faturamento_mes=fat_mes,
            ticket_medio_mes=ticket_mes,
        )

    def listar_vendedores_elegiveis(
        self, session: Session, ator: Usuario
    ) -> list[Usuario]:
        """
        RN-VEN-06: GERENTE/ADMIN visualizam todos os vendedores ativos para atribuição;
        ATENDENTE opera exclusivamente em próprio nome.
        """
        ator_db, ator_rbac = self._autorizar_acesso_vendas(session, ator)
        if ator_rbac.perfil in (
            PerfilUsuario.ADMIN.value,
            PerfilUsuario.GERENTE.value,
        ):
            return self.usuario_repo.listar_vendedores_ativos(session)
        return [ator_db]

    def listar_vendas_paginado(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        status: Optional[str] = None,
        vendedor_id: Optional[uuid.UUID] = None,
        cliente_id: Optional[uuid.UUID] = None,
        data_inicial: Optional[date] = None,
        data_final: Optional[date] = None,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[VendaVisaoDTO]:
        _ator_db, ator_rbac = self._autorizar_acesso_vendas(session, ator)
        pode_ver_custo = tem_permissao(ator_rbac, AcaoPermissao.VER_PRECO_CUSTO)

        if data_inicial and data_final and data_inicial > data_final:
            raise RegraNegocioError(
                "A data inicial do filtro não pode ser posterior à data final."
            )

        pag = self.venda_repo.listar_paginado(
            session,
            busca=busca,
            status=status,
            vendedor_id=vendedor_id,
            cliente_id=cliente_id,
            data_inicial=data_inicial,
            data_final=data_final,
            pagina=pagina,
            tamanho_pagina=tamanho_pagina,
        )
        dtos = [self._projetar_venda_resumo(v, pode_ver_custo) for v in pag.itens]
        return ResultadoPaginado(
            itens=dtos,
            total=pag.total,
            pagina=pag.pagina,
            tamanho_pagina=pag.tamanho_pagina,
        )

    def detalhar_venda(
        self, session: Session, ator: Usuario, venda_id: uuid.UUID
    ) -> VendaDetalheDTO:
        _ator_db, ator_rbac = self._autorizar_acesso_vendas(session, ator)
        pode_ver_custo = tem_permissao(ator_rbac, AcaoPermissao.VER_PRECO_CUSTO)

        venda = self.venda_repo.buscar_por_id(session, venda_id)
        if venda is None:
            raise EntidadeNaoEncontradaError("Venda ou orçamento não encontrado.")

        lancamentos = self.financeiro_repo.listar_por_venda(session, venda.id)
        return self._projetar_venda_detalhe(venda, lancamentos, pode_ver_custo)

    # -------------------------------------------------------------------------
    # ORÇAMENTO, EDIÇÃO, FATURAMENTO E ESTORNO ATÔMICO
    # -------------------------------------------------------------------------

    def criar_orcamento(
        self, session: Session, ator: Usuario, dados: VendaOrcamentoWriteDTO
    ) -> Venda:
        """RN-VEN-01: Cria orçamento sem baixa/reserva de estoque nem impacto financeiro."""
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_VENDAS)

            venda = self._criar_orcamento_na_sessao(
                session, ator_db=ator_db, ator_rbac=ator_rbac, dados=dados
            )
            return self._recarregar_venda(session, venda.id)

    def criar_e_concluir_venda(
        self,
        session: Session,
        ator: Usuario,
        dados_venda: VendaOrcamentoWriteDTO,
        dados_conclusao: ConclusaoVendaDTO,
    ) -> Venda:
        """
        Atalho atômico de PDV ('Concluir e faturar agora'):
        cria a venda e já executa baixa de estoque + Contas a Receber na mesma transação.
        Se qualquer trava falhar (ex.: saldo insuficiente), nenhum orçamento órfão persiste.
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_VENDAS)

            venda = self._criar_orcamento_na_sessao(
                session, ator_db=ator_db, ator_rbac=ator_rbac, dados=dados_venda
            )
            self._confirmar_conclusao_na_sessao(
                session,
                ator_db=ator_db,
                ator_rbac=ator_rbac,
                venda=venda,
                dados=dados_conclusao,
                desconto_ja_autorizado=venda.desconto,
            )
            return self._recarregar_venda(session, venda.id)

    def atualizar_orcamento(
        self,
        session: Session,
        ator: Usuario,
        venda_id: uuid.UUID,
        dados: VendaOrcamentoWriteDTO,
    ) -> Venda:
        """Atualiza cabeçalho, itens e desconto apenas enquanto o status for ORCAMENTO."""
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_VENDAS)

            venda = self.venda_repo.buscar_por_id(
                session, venda_id, para_atualizacao=True
            )
            if venda is None:
                raise EntidadeNaoEncontradaError("Orçamento não encontrado.")
            if venda.status != StatusVenda.ORCAMENTO.value:
                raise RegraNegocioError(
                    f"Registros com status '{venda.status}' não podem ser editados."
                )

            cliente = self._validar_cliente_ativo_opcional(session, dados.cliente_id)
            vendedor = self._resolver_vendedor_responsavel(
                session,
                ator_db=ator_db,
                ator_rbac=ator_rbac,
                vendedor_id_informado=dados.vendedor_id,
            )
            mapa_produtos = self._validar_produtos_revenda_ativos(session, dados)

            novos_itens: list[ItemVenda] = []
            subtotal = Decimal("0.00")
            existentes_por_prod = {it.produto_id: it for it in venda.itens}

            for item_dto in dados.itens:
                prod = mapa_produtos[item_dto.produto_id]
                preco_unit = prod.preco_venda.quantize(Decimal("0.01"))
                sub_item = (Decimal(item_dto.quantidade) * preco_unit).quantize(
                    Decimal("0.01")
                )
                subtotal += sub_item

                atual = existentes_por_prod.get(prod.id)
                if atual is not None:
                    atual.quantidade = item_dto.quantidade
                    atual.preco_unitario = preco_unit
                    atual.subtotal = sub_item
                    novos_itens.append(atual)
                else:
                    novos_itens.append(
                        ItemVenda(
                            produto_id=prod.id,
                            quantidade=item_dto.quantidade,
                            preco_unitario=preco_unit,
                            custo_unitario_momento=Decimal("0.00"),
                            subtotal=sub_item,
                        )
                    )

            subtotal = subtotal.quantize(Decimal("0.01"))
            desconto = dados.desconto.quantize(Decimal("0.01"))
            valor_total = self._validar_desconto_e_totais(
                subtotal=subtotal,
                desconto=desconto,
                ator_rbac=ator_rbac,
            )

            venda.cliente_id = cliente.id if cliente is not None else None
            venda.vendedor_id = vendedor.id
            venda.observacoes = dados.observacoes
            venda.subtotal = subtotal
            venda.desconto = desconto
            venda.valor_total = valor_total
            venda.itens = novos_itens

            self.venda_repo.salvar(session, venda)
            return self._recarregar_venda(session, venda.id)

    def concluir_orcamento(
        self,
        session: Session,
        ator: Usuario,
        venda_id: uuid.UUID,
        dados: ConclusaoVendaDTO,
    ) -> Venda:
        """
        RN-VEN-04: Converte ORCAMENTO -> CONCLUIDA com baixa atômica de estoque,
        congelamento de custo_unitario_momento e geração de Contas a Receber.
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_VENDAS)

            venda = self.venda_repo.buscar_por_id(
                session, venda_id, para_atualizacao=True
            )
            if venda is None:
                raise EntidadeNaoEncontradaError("Orçamento não encontrado.")

            self._confirmar_conclusao_na_sessao(
                session,
                ator_db=ator_db,
                ator_rbac=ator_rbac,
                venda=venda,
                dados=dados,
                desconto_ja_autorizado=venda.desconto,
            )
            return self._recarregar_venda(session, venda.id)

    def cancelar_ou_estornar_venda(
        self,
        session: Session,
        ator: Usuario,
        venda_id: uuid.UUID,
        dados: CancelamentoVendaDTO,
    ) -> Venda:
        """
        - Se ORCAMENTO: cancela sem impacto em estoque ou financeiro (OPERAR_VENDAS).
        - Se CONCLUIDA: exige ESTORNAR_OPERACAO (GERENTE/ADMIN), devolve itens ao estoque
          (ESTORNO_VENDA) e cancela/estorna títulos financeiros (RN-VEN-05).
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)

            venda = self.venda_repo.buscar_por_id(
                session, venda_id, para_atualizacao=True
            )
            if venda is None:
                raise EntidadeNaoEncontradaError("Venda ou orçamento não encontrado.")

            if venda.status == StatusVenda.CANCELADA.value:
                raise RegraNegocioError("Esta venda/orçamento já está cancelada.")

            if venda.status == StatusVenda.ORCAMENTO.value:
                exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_VENDAS)
                venda.status = StatusVenda.CANCELADA.value
                venda.cancelada_em = utc_now()
                venda.motivo_cancelamento = dados.motivo
                self.venda_repo.salvar(session, venda)
                return self._recarregar_venda(session, venda.id)

            # Status CONCLUIDA -> Estorno Integrado restrito a GERENTE / ADMIN
            exigir_permissao(ator_rbac, AcaoPermissao.ESTORNAR_OPERACAO)

            itens_estorno = [
                (it.produto_id, it.quantidade, it.custo_unitario_momento)
                for it in venda.itens
            ]
            self.estoque_service.estornar_saida_venda_na_sessao(
                session,
                usuario_id=ator_db.id,
                venda_id=venda.id,
                codigo_venda=venda.codigo,
                motivo=dados.motivo,
                itens=itens_estorno,
            )
            self.financeiro_service.estornar_lancamentos_venda_na_sessao(
                session,
                usuario_id=ator_db.id,
                venda_id=venda.id,
                codigo_venda=venda.codigo,
                motivo=dados.motivo,
            )

            venda.status = StatusVenda.CANCELADA.value
            venda.cancelada_em = utc_now()
            venda.motivo_cancelamento = dados.motivo
            self.venda_repo.salvar(session, venda)
            return self._recarregar_venda(session, venda.id)

    # -------------------------------------------------------------------------
    # ROTINAS INTERNAS E VALIDAÇÕES DE DOMÍNIO
    # -------------------------------------------------------------------------

    def _criar_orcamento_na_sessao(
        self,
        session: Session,
        *,
        ator_db: Usuario,
        ator_rbac: Usuario,
        dados: VendaOrcamentoWriteDTO,
    ) -> Venda:
        cliente = self._validar_cliente_ativo_opcional(session, dados.cliente_id)
        vendedor = self._resolver_vendedor_responsavel(
            session,
            ator_db=ator_db,
            ator_rbac=ator_rbac,
            vendedor_id_informado=dados.vendedor_id,
        )
        mapa_produtos = self._validar_produtos_revenda_ativos(session, dados)

        agora = utc_now()
        codigo = self.venda_repo.gerar_proximo_codigo(session, agora.year)

        itens_orm: list[ItemVenda] = []
        subtotal = Decimal("0.00")
        for item_dto in dados.itens:
            prod = mapa_produtos[item_dto.produto_id]
            preco_unit = prod.preco_venda.quantize(Decimal("0.01"))
            sub_item = (Decimal(item_dto.quantidade) * preco_unit).quantize(
                Decimal("0.01")
            )
            subtotal += sub_item
            itens_orm.append(
                ItemVenda(
                    produto_id=prod.id,
                    quantidade=item_dto.quantidade,
                    preco_unitario=preco_unit,
                    custo_unitario_momento=Decimal("0.00"),
                    subtotal=sub_item,
                )
            )

        subtotal = subtotal.quantize(Decimal("0.01"))
        desconto = dados.desconto.quantize(Decimal("0.01"))
        valor_total = self._validar_desconto_e_totais(
            subtotal=subtotal,
            desconto=desconto,
            ator_rbac=ator_rbac,
        )

        venda = Venda(
            codigo=codigo,
            cliente_id=cliente.id if cliente is not None else None,
            vendedor_id=vendedor.id,
            status=StatusVenda.ORCAMENTO.value,
            subtotal=subtotal,
            desconto=desconto,
            valor_total=valor_total,
            numero_parcelas=1,
            observacoes=dados.observacoes,
            itens=itens_orm,
        )
        venda.cliente = cliente
        venda.vendedor = vendedor
        return self.venda_repo.salvar(session, venda)

    def _confirmar_conclusao_na_sessao(
        self,
        session: Session,
        *,
        ator_db: Usuario,
        ator_rbac: Usuario,
        venda: Venda,
        dados: ConclusaoVendaDTO,
        desconto_ja_autorizado: Optional[Decimal] = None,
    ) -> None:
        if venda.status != StatusVenda.ORCAMENTO.value:
            raise RegraNegocioError(
                f"Apenas orçamentos em aberto podem ser concluídos (status atual: '{venda.status}')."
            )
        if not venda.itens:
            raise RegraNegocioError("A venda não possui itens para faturamento.")

        # Atualiza/valida cliente (permite definir cliente ao fechar orçamento a prazo)
        cliente_alvo_id = (
            dados.cliente_id if dados.cliente_id is not None else venda.cliente_id
        )
        cliente = self._validar_cliente_ativo_opcional(session, cliente_alvo_id)

        forma = dados.condicao_pagamento.forma_pagamento
        if forma is None or forma not in FORMAS_PAGAMENTO_VENDA_VALIDAS:
            raise RegraNegocioError("Forma de pagamento inválida para conclusão da venda.")

        if not eh_pagamento_a_vista(forma) and cliente is None:
            raise RegraNegocioError(
                "Vendas a prazo ou parceladas (Cartão de Crédito, Boleto ou Crediário) "
                "exigem obrigatoriamente um cliente cadastrado (RN-VEN-02)."
            )

        # Valida/aplica eventual ajuste de desconto no fechamento
        novo_desconto = (
            dados.desconto.quantize(Decimal("0.01"))
            if dados.desconto is not None
            else venda.desconto.quantize(Decimal("0.01"))
        )
        if (
            desconto_ja_autorizado is not None
            and novo_desconto <= desconto_ja_autorizado
            and novo_desconto <= venda.subtotal * LIMITE_DESCONTO_GESTAO
        ):
            valor_total = (venda.subtotal - novo_desconto).quantize(Decimal("0.01"))
            if valor_total <= Decimal("0.00"):
                raise RegraNegocioError("O valor total final da venda deve ser maior que zero.")
        else:
            valor_total = self._validar_desconto_e_totais(
                subtotal=venda.subtotal,
                desconto=novo_desconto,
                ator_rbac=ator_rbac,
            )

        # Baixa de estoque e congelamento do custo unitário no momento da venda (RN-VEN-04)
        itens_baixa = [(it.produto_id, it.quantidade) for it in venda.itens]
        custos_congelados = self.estoque_service.aplicar_saida_venda_na_sessao(
            session,
            usuario_id=ator_db.id,
            venda_id=venda.id,
            codigo_venda=venda.codigo,
            itens=itens_baixa,
        )
        for it in venda.itens:
            it.custo_unitario_momento = custos_congelados[it.produto_id]

        agora = utc_now()
        venda.cliente_id = cliente.id if cliente is not None else None
        venda.cliente = cliente
        venda.desconto = novo_desconto
        venda.valor_total = valor_total
        venda.forma_pagamento = forma.value
        venda.numero_parcelas = dados.condicao_pagamento.total_parcelas
        venda.status = StatusVenda.CONCLUIDA.value
        venda.concluida_em = agora
        self.venda_repo.salvar(session, venda)

        nome_cliente = cliente.nome if cliente is not None else "Consumidor Final"
        self.financeiro_service.gerar_contas_receber_venda_na_sessao(
            session,
            usuario_id=ator_db.id,
            venda_id=venda.id,
            codigo_venda=venda.codigo,
            cliente_nome=nome_cliente,
            valor_total=venda.valor_total,
            data_competencia=agora.date(),
            condicao=dados.condicao_pagamento,
            observacoes=dados.observacoes_financeiras,
        )

    def _autorizar_acesso_vendas(
        self, session: Session, ator: Usuario
    ) -> tuple[Usuario, Usuario]:
        ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
        if not pode_acessar_modulo(ator_rbac, ModuloSistema.VENDAS):
            raise PermissaoNegadaError("Sem permissão para acessar o módulo de Vendas.")
        return ator_db, ator_rbac

    def _validar_cliente_ativo_opcional(
        self, session: Session, cliente_id: Optional[uuid.UUID]
    ) -> Optional[Cliente]:
        if cliente_id is None:
            return None
        cliente = self.cliente_repo.buscar_por_id(session, cliente_id)
        if cliente is None:
            raise EntidadeNaoEncontradaError("Cliente informado não encontrado.")
        if not cliente.ativo:
            raise RegraNegocioError(
                f"O cliente '{cliente.nome}' está inativo e não pode ser vinculado a novas vendas."
            )
        return cliente

    def _resolver_vendedor_responsavel(
        self,
        session: Session,
        *,
        ator_db: Usuario,
        ator_rbac: Usuario,
        vendedor_id_informado: Optional[uuid.UUID],
    ) -> Usuario:
        """RN-VEN-06: Assume o usuário logado por padrão; atribuição a terceiro restrita a GERENTE/ADMIN."""
        if vendedor_id_informado is None or vendedor_id_informado == ator_db.id:
            if ator_rbac.perfil not in PERFIS_VENDEDORES_VALIDOS:
                raise PermissaoNegadaError("Perfil atual não autorizado a atuar como vendedor.")
            return ator_db

        if ator_rbac.perfil not in (
            PerfilUsuario.ADMIN.value,
            PerfilUsuario.GERENTE.value,
        ):
            raise PermissaoNegadaError(
                "Apenas GERENTE ou ADMIN podem atribuir uma venda a outro colaborador (RN-VEN-06)."
            )

        vendedor = self.usuario_repo.buscar_por_id(session, vendedor_id_informado)
        if vendedor is None:
            raise EntidadeNaoEncontradaError("Vendedor selecionado não encontrado.")
        if not vendedor.ativo:
            raise RegraNegocioError(
                f"O colaborador '{vendedor.nome}' está inativo e não pode receber novas vendas."
            )
        if vendedor.perfil not in PERFIS_VENDEDORES_VALIDOS:
            raise RegraNegocioError(
                f"O colaborador '{vendedor.nome}' ({vendedor.perfil}) não atua no balcão comercial."
            )
        return vendedor

    def _validar_produtos_revenda_ativos(
        self, session: Session, dados: VendaOrcamentoWriteDTO
    ) -> dict[uuid.UUID, Produto]:
        mapa: dict[uuid.UUID, Produto] = {}
        for item in dados.itens:
            prod = self.produto_repo.buscar_por_id(session, item.produto_id)
            if prod is None:
                raise EntidadeNaoEncontradaError("Produto informado na venda não existe.")
            if not prod.ativo:
                raise RegraNegocioError(
                    f"O item '{prod.sku} — {prod.nome}' está inativo e não pode ser vendido."
                )
            if prod.tipo_item != TipoItem.REVENDA.value:
                raise RegraNegocioError(
                    f"O item '{prod.sku} — {prod.nome}' é classificado como INSUMO_OFICINA "
                    "e está bloqueado para venda no balcão (RN-CAD-04)."
                )
            if prod.preco_venda is None or prod.preco_venda <= Decimal("0.00"):
                raise RegraNegocioError(
                    f"O item '{prod.sku} — {prod.nome}' não possui preço de venda válido cadastrado."
                )
            mapa[prod.id] = prod
        return mapa

    @staticmethod
    def _validar_desconto_e_totais(
        *,
        subtotal: Decimal,
        desconto: Decimal,
        ator_rbac: Usuario,
    ) -> Decimal:
        """RN-VEN-03: Alçada de desconto de até 10% (ATENDENTE) e até 30% (GERENTE / ADMIN)."""
        if subtotal <= Decimal("0.00"):
            raise RegraNegocioError("O subtotal da venda deve ser maior que zero.")
        if desconto < Decimal("0.00"):
            raise RegraNegocioError("O desconto não pode ser negativo.")

        valor_total = (subtotal - desconto).quantize(Decimal("0.01"))
        if valor_total <= Decimal("0.00"):
            raise RegraNegocioError("O valor total final da venda deve ser maior que zero.")

        if desconto > (subtotal * LIMITE_DESCONTO_GESTAO):
            raise RegraNegocioError(
                "Desconto acima do teto máximo permitido de 30% sobre o subtotal (RN-VEN-03)."
            )

        if desconto > (subtotal * LIMITE_DESCONTO_ATENDENTE) and not tem_permissao(
            ator_rbac, AcaoPermissao.DESCONTO_ESPECIAL
        ):
            raise PermissaoNegadaError(
                "Descontos acima de 10% exigem alçada de GERENTE ou ADMIN (RN-VEN-03)."
            )

        return valor_total

    def _recarregar_venda(self, session: Session, venda_id: uuid.UUID) -> Venda:
        recarregada = self.venda_repo.buscar_por_id(session, venda_id)
        if recarregada is None:
            raise EntidadeNaoEncontradaError("Venda não encontrada.")
        return recarregada

    @staticmethod
    def _projetar_venda_resumo(venda: Venda, pode_ver_custo: bool) -> VendaVisaoDTO:
        cliente_nome = venda.cliente.nome if venda.cliente is not None else "Consumidor Final"
        cliente_doc = venda.cliente.cpf_cnpj if venda.cliente is not None else None
        vendedor_nome = venda.vendedor.nome if venda.vendedor is not None else "—"

        qtd_unidades = sum(it.quantidade for it in venda.itens)
        if venda.subtotal > Decimal("0.00"):
            perc_desc = (
                (venda.desconto / venda.subtotal) * Decimal("100")
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            perc_desc = Decimal("0.00")

        custo_total: Optional[Decimal] = None
        margem_valor: Optional[Decimal] = None
        foi_faturada = venda.concluida_em is not None
        if pode_ver_custo and foi_faturada:
            custo_total = sum(
                (Decimal(it.quantidade) * it.custo_unitario_momento for it in venda.itens),
                Decimal("0.00"),
            ).quantize(Decimal("0.01"))
            margem_valor = (venda.valor_total - custo_total).quantize(Decimal("0.01"))

        return VendaVisaoDTO(
            id=venda.id,
            codigo=venda.codigo,
            cliente_id=venda.cliente_id,
            cliente_nome=cliente_nome,
            cliente_documento=cliente_doc,
            vendedor_id=venda.vendedor_id,
            vendedor_nome=vendedor_nome,
            status=venda.status,
            subtotal=venda.subtotal,
            desconto=venda.desconto,
            percentual_desconto=perc_desc,
            valor_total=venda.valor_total,
            forma_pagamento=venda.forma_pagamento,
            numero_parcelas=venda.numero_parcelas,
            qtd_itens_distintos=len(venda.itens),
            qtd_unidades_total=qtd_unidades,
            criado_em=venda.criado_em,
            concluida_em=venda.concluida_em,
            cancelada_em=venda.cancelada_em,
            motivo_cancelamento=venda.motivo_cancelamento,
            observacoes=venda.observacoes,
            custo_total_momento=custo_total,
            margem_bruta_valor=margem_valor,
        )

    def _projetar_venda_detalhe(
        self, venda: Venda, lancamentos: list, pode_ver_custo: bool
    ) -> VendaDetalheDTO:
        resumo = self._projetar_venda_resumo(venda, pode_ver_custo)
        foi_faturada = venda.concluida_em is not None

        itens_dto: list[ItemVendaVisaoDTO] = []
        for it in venda.itens:
            custo_item: Optional[Decimal] = None
            lucro_item: Optional[Decimal] = None
            if pode_ver_custo and foi_faturada:
                custo_item = it.custo_unitario_momento
                lucro_item = (
                    it.subtotal - (Decimal(it.quantidade) * it.custo_unitario_momento)
                ).quantize(Decimal("0.01"))

            itens_dto.append(
                ItemVendaVisaoDTO(
                    id=it.id,
                    produto_id=it.produto_id,
                    produto_sku=it.produto.sku if it.produto else "—",
                    produto_nome=it.produto.nome if it.produto else "—",
                    produto_unidade=it.produto.unidade if it.produto else "UN",
                    estoque_atual_produto=it.produto.estoque_atual if it.produto else 0,
                    quantidade=it.quantidade,
                    preco_unitario=it.preco_unitario,
                    subtotal=it.subtotal,
                    custo_unitario_momento=custo_item,
                    lucro_bruto_item=lucro_item,
                )
            )

        parcelas_dto = [projetar_lancamento_visao(l) for l in lancamentos]
        return VendaDetalheDTO(
            **resumo.model_dump(),
            cliente_telefone=venda.cliente.telefone if venda.cliente else None,
            cliente_email=venda.cliente.email if venda.cliente else None,
            itens=itens_dto,
            parcelas=parcelas_dto,
        )
