from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy.orm import Session

from src.config.database import transacao_atomica
from src.models.base import TipoItem, TipoMovimentacaoEstoque
from src.models.cadastros import Produto, Usuario
from src.models.estoque import MovimentacaoEstoque
from src.repositories.estoque_repository import EstoqueRepository
from src.schemas.comum import ResultadoPaginado
from src.schemas.estoque import (
    AjusteInventarioWriteDTO,
    ConsumoOficinaWriteDTO,
    MovimentacaoEstoqueVisaoDTO,
    ResumoEstoqueDTO,
    SaldoEstoqueVisaoDTO,
)
from src.services.exceptions import EntidadeNaoEncontradaError, RegraNegocioError
from src.services.rbac import (
    AcaoPermissao,
    ModuloSistema,
    exigir_permissao,
    pode_acessar_modulo,
    resolver_ator_autorizado,
    tem_permissao,
)
from src.services.exceptions import PermissaoNegadaError

TIPOS_ENTRADA = frozenset(
    {
        TipoMovimentacaoEstoque.ENTRADA_COMPRA.value,
        TipoMovimentacaoEstoque.ESTORNO_VENDA.value,
        TipoMovimentacaoEstoque.ESTORNO_OS.value,
        TipoMovimentacaoEstoque.AJUSTE_ENTRADA.value,
    }
)


def calcular_novo_custo_medio(
    *,
    saldo_anterior: int,
    custo_medio_anterior: Decimal,
    quantidade_entrada: int,
    custo_unitario_entrada: Decimal,
) -> Decimal:
    """
    RN-CMP-03: Fórmula exata do custo médio ponderado em Decimal (2 casas, ROUND_HALF_UP).
    """
    saldo_posterior = saldo_anterior + quantidade_entrada
    if saldo_posterior <= 0:
        return Decimal("0.00")

    valor_anterior = Decimal(saldo_anterior) * custo_medio_anterior
    valor_entrada = Decimal(quantidade_entrada) * custo_unitario_entrada
    novo = (valor_anterior + valor_entrada) / Decimal(saldo_posterior)
    return novo.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def calcular_custo_medio_apos_estorno_compra(
    *,
    saldo_anterior: int,
    custo_medio_atual: Decimal,
    quantidade_estornada: int,
    custo_unitario_compra: Decimal,
) -> Decimal:
    """
    Recompõe o custo médio ao estornar uma entrada de compra (RN-CMP-04),
    garantindo que custo_medio nunca fique negativo.
    """
    saldo_posterior = saldo_anterior - quantidade_estornada
    if saldo_posterior <= 0:
        return Decimal("0.00")

    valor_atual = Decimal(saldo_anterior) * custo_medio_atual
    valor_compra = Decimal(quantidade_estornada) * custo_unitario_compra
    valor_restante = valor_atual - valor_compra
    if valor_restante <= Decimal("0.00"):
        return custo_medio_atual

    recalculado = (valor_restante / Decimal(saldo_posterior)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return recalculado if recalculado > Decimal("0.00") else custo_medio_atual


def _classificar_situacao_saldo(estoque_atual: int, estoque_minimo: int) -> str:
    if estoque_atual <= 0:
        return "ZERADO"
    if estoque_atual <= estoque_minimo:
        return "CRITICO"
    return "NORMAL"


def _formatar_origem_movimentacao(mov: MovimentacaoEstoque) -> str:
    if mov.compra is not None:
        return f"Compra {mov.compra.codigo}"
    if mov.venda is not None:
        return f"Venda {mov.venda.codigo}"
    if mov.ordem_servico is not None:
        return f"OS {mov.ordem_servico.codigo}"
    if mov.tipo == TipoMovimentacaoEstoque.CONSUMO_OFICINA.value:
        return "Bancada / Oficina"
    if mov.tipo in (
        TipoMovimentacaoEstoque.AJUSTE_ENTRADA.value,
        TipoMovimentacaoEstoque.AJUSTE_SAIDA.value,
    ):
        return "Ajuste de Inventário"
    return "Operação Interna"


class EstoqueService:
    """
    Motor central do Livro-Razão de Estoque (RN-EST-01 a RN-EST-05).
    Nenhuma alteração de saldo ou custo médio ocorre fora deste serviço.
    """

    def __init__(self, repo: Optional[EstoqueRepository] = None) -> None:
        self.repo = repo or EstoqueRepository()

    # -------------------------------------------------------------------------
    # CONSULTAS ESCALÁVEIS COM SIGILO DE CUSTO (RN-AUTH-02 / RN-EST-04)
    # -------------------------------------------------------------------------

    def obter_resumo(
        self, session: Session, ator: Usuario
    ) -> ResumoEstoqueDTO:
        _ator_db, ator_rbac = self._autorizar_leitura_estoque(session, ator)
        pode_ver_custo = tem_permissao(ator_rbac, AcaoPermissao.VER_PRECO_CUSTO)

        ativos, criticos, zerados, valor_total = self.repo.obter_resumo_estoque(session)
        return ResumoEstoqueDTO(
            total_ativos=ativos,
            total_criticos=criticos,
            total_zerados=zerados,
            valor_total_estoque=valor_total if pode_ver_custo else None,
        )

    def listar_saldos_paginado(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        categoria_id: Optional[uuid.UUID] = None,
        tipo_item: Optional[str] = None,
        apenas_criticos: bool = False,
        apenas_ativos: bool = True,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[SaldoEstoqueVisaoDTO]:
        _ator_db, ator_rbac = self._autorizar_leitura_estoque(session, ator)
        pode_ver_custo = tem_permissao(ator_rbac, AcaoPermissao.VER_PRECO_CUSTO)

        pag = self.repo.listar_saldos_paginado(
            session,
            busca=busca,
            categoria_id=categoria_id,
            tipo_item=tipo_item,
            apenas_criticos=apenas_criticos,
            apenas_ativos=apenas_ativos,
            pagina=pagina,
            tamanho_pagina=tamanho_pagina,
        )
        dtos = [self._projetar_saldo(p, pode_ver_custo) for p in pag.itens]
        return ResultadoPaginado(
            itens=dtos,
            total=pag.total,
            pagina=pag.pagina,
            tamanho_pagina=pag.tamanho_pagina,
        )

    def listar_movimentacoes_paginado(
        self,
        session: Session,
        ator: Usuario,
        *,
        busca: Optional[str] = None,
        produto_id: Optional[uuid.UUID] = None,
        tipo: Optional[str] = None,
        data_inicial: Optional[date] = None,
        data_final: Optional[date] = None,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[MovimentacaoEstoqueVisaoDTO]:
        _ator_db, ator_rbac = self._autorizar_leitura_estoque(session, ator)
        pode_ver_custo = tem_permissao(ator_rbac, AcaoPermissao.VER_PRECO_CUSTO)

        if data_inicial and data_final and data_inicial > data_final:
            raise RegraNegocioError(
                "A data inicial do filtro não pode ser posterior à data final."
            )

        pag = self.repo.listar_movimentacoes_paginado(
            session,
            busca=busca,
            produto_id=produto_id,
            tipo=tipo,
            data_inicial=data_inicial,
            data_final=data_final,
            pagina=pagina,
            tamanho_pagina=tamanho_pagina,
        )
        dtos = [self._projetar_movimentacao(m, pode_ver_custo) for m in pag.itens]
        return ResultadoPaginado(
            itens=dtos,
            total=pag.total,
            pagina=pag.pagina,
            tamanho_pagina=pag.tamanho_pagina,
        )

    # -------------------------------------------------------------------------
    # OPERAÇÕES MANUAIS AUDITADAS (AJUSTE E CONSUMO DE OFICINA)
    # -------------------------------------------------------------------------

    def registrar_ajuste_inventario(
        self,
        session: Session,
        ator: Usuario,
        dados: AjusteInventarioWriteDTO,
    ) -> MovimentacaoEstoque:
        """RN-EST-03: Ajuste de entrada/saída restrito a GERENTE e ADMIN com motivo obrigatório."""
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.AJUSTAR_INVENTARIO)

            produto = self._obter_produto_bloqueado_obrigatorio(session, dados.produto_id)
            if not produto.ativo:
                raise RegraNegocioError(
                    f"O item '{produto.sku} — {produto.nome}' está inativo e não pode sofrer ajuste."
                )

            saldo_ant = produto.estoque_atual

            if dados.tipo == TipoMovimentacaoEstoque.AJUSTE_ENTRADA.value:
                custo_ref = (
                    dados.custo_unitario
                    if dados.custo_unitario is not None
                    else produto.custo_medio
                )
                if custo_ref <= Decimal("0.00"):
                    raise RegraNegocioError(
                        "Este item ainda não possui custo médio histórico. Informe um custo "
                        "unitário maior que zero para registrar o ajuste de entrada."
                    )

                novo_custo = calcular_novo_custo_medio(
                    saldo_anterior=saldo_ant,
                    custo_medio_anterior=produto.custo_medio,
                    quantidade_entrada=dados.quantidade,
                    custo_unitario_entrada=custo_ref,
                )
                saldo_post = saldo_ant + dados.quantidade
                produto.estoque_atual = saldo_post
                produto.custo_medio = novo_custo
                custo_mov = custo_ref
            else:
                self._validar_saldo_disponivel(produto, dados.quantidade)
                saldo_post = saldo_ant - dados.quantidade
                produto.estoque_atual = saldo_post
                custo_mov = produto.custo_medio

            mov = MovimentacaoEstoque(
                produto_id=produto.id,
                usuario_id=ator_db.id,
                tipo=dados.tipo,
                quantidade=dados.quantidade,
                saldo_anterior=saldo_ant,
                saldo_posterior=saldo_post,
                custo_unitario=custo_mov,
                motivo=dados.motivo,
            )
            return self.repo.registrar_movimentacao(session, mov)

    def requisitar_insumo_oficina(
        self,
        session: Session,
        ator: Usuario,
        dados: ConsumoOficinaWriteDTO,
    ) -> MovimentacaoEstoque:
        """
        RN-EST-05: Baixa de embalagem fechada exclusiva para itens INSUMO_OFICINA,
        autorizada para MECANICO, GERENTE e ADMIN.
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.REQUISITAR_INSUMO_OFICINA)

            produto = self._obter_produto_bloqueado_obrigatorio(session, dados.produto_id)
            if not produto.ativo:
                raise RegraNegocioError(
                    f"O insumo '{produto.sku} — {produto.nome}' está inativo."
                )
            if produto.tipo_item != TipoItem.INSUMO_OFICINA.value:
                raise RegraNegocioError(
                    f"O item '{produto.sku} — {produto.nome}' é classificado como REVENDA. "
                    "Peças de revenda devem ser baixadas via Ordem de Serviço ou Venda, "
                    "nunca como consumo interno de bancada."
                )

            self._validar_saldo_disponivel(produto, dados.quantidade)

            saldo_ant = produto.estoque_atual
            saldo_post = saldo_ant - dados.quantidade
            produto.estoque_atual = saldo_post

            mov = MovimentacaoEstoque(
                produto_id=produto.id,
                usuario_id=ator_db.id,
                tipo=TipoMovimentacaoEstoque.CONSUMO_OFICINA.value,
                quantidade=dados.quantidade,
                saldo_anterior=saldo_ant,
                saldo_posterior=saldo_post,
                custo_unitario=produto.custo_medio,
                motivo=dados.motivo,
            )
            return self.repo.registrar_movimentacao(session, mov)

    # -------------------------------------------------------------------------
    # ROTINAS INTERNAS TRANSACIONAIS (INTEGRAÇÃO COM COMPRAS, VENDAS E OS)
    # -------------------------------------------------------------------------

    def aplicar_entrada_compra_na_sessao(
        self,
        session: Session,
        *,
        usuario_id: uuid.UUID,
        compra_id: uuid.UUID,
        codigo_compra: str,
        itens: list[tuple[uuid.UUID, int, Decimal]],
    ) -> list[MovimentacaoEstoque]:
        """
        Executa ENTRADA_COMPRA e recálculo de custo médio ponderado dentro da transação ativa.
        `itens`: lista de (produto_id, quantidade, custo_unitario).
        """
        mapa_produtos = self.repo.buscar_produtos_para_atualizacao(
            session, [pid for pid, _, _ in itens]
        )
        movimentacoes: list[MovimentacaoEstoque] = []

        for produto_id, quantidade, custo_unitario in itens:
            produto = mapa_produtos.get(produto_id)
            if produto is None:
                raise EntidadeNaoEncontradaError("Produto da compra não encontrado no estoque.")
            if not produto.ativo:
                raise RegraNegocioError(
                    f"Não é possível receber o item inativo '{produto.sku} — {produto.nome}'."
                )

            saldo_ant = produto.estoque_atual
            novo_custo = calcular_novo_custo_medio(
                saldo_anterior=saldo_ant,
                custo_medio_anterior=produto.custo_medio,
                quantidade_entrada=quantidade,
                custo_unitario_entrada=custo_unitario,
            )
            saldo_post = saldo_ant + quantidade
            produto.estoque_atual = saldo_post
            produto.custo_medio = novo_custo

            mov = MovimentacaoEstoque(
                produto_id=produto.id,
                usuario_id=usuario_id,
                tipo=TipoMovimentacaoEstoque.ENTRADA_COMPRA.value,
                quantidade=quantidade,
                saldo_anterior=saldo_ant,
                saldo_posterior=saldo_post,
                custo_unitario=custo_unitario,
                compra_id=compra_id,
                motivo=f"Recebimento da compra {codigo_compra}",
            )
            movimentacoes.append(self.repo.registrar_movimentacao(session, mov))

        return movimentacoes

    def estornar_entrada_compra_na_sessao(
        self,
        session: Session,
        *,
        usuario_id: uuid.UUID,
        compra_id: uuid.UUID,
        codigo_compra: str,
        motivo: str,
        itens: list[tuple[uuid.UUID, int, Decimal]],
    ) -> list[MovimentacaoEstoque]:
        """
        Executa ESTORNO_COMPRA validando saldo suficiente em todos os itens (RN-CMP-04 / RN-EST-01).
        """
        mapa_produtos = self.repo.buscar_produtos_para_atualizacao(
            session, [pid for pid, _, _ in itens]
        )

        # Valida disponibilidade de todos os itens antes de mutar qualquer registro
        for produto_id, quantidade, _custo_unitario in itens:
            produto = mapa_produtos.get(produto_id)
            if produto is None:
                raise EntidadeNaoEncontradaError("Produto da compra não encontrado no estoque.")
            if produto.estoque_atual < quantidade:
                raise RegraNegocioError(
                    f"Estorno bloqueado: o item '{produto.sku} — {produto.nome}' possui saldo "
                    f"atual de {produto.estoque_atual} {produto.unidade}, insuficiente para "
                    f"reverter a entrada de {quantidade} {produto.unidade}."
                )

        movimentacoes: list[MovimentacaoEstoque] = []
        for produto_id, quantidade, custo_unitario in itens:
            produto = mapa_produtos[produto_id]
            saldo_ant = produto.estoque_atual
            novo_custo = calcular_custo_medio_apos_estorno_compra(
                saldo_anterior=saldo_ant,
                custo_medio_atual=produto.custo_medio,
                quantidade_estornada=quantidade,
                custo_unitario_compra=custo_unitario,
            )
            saldo_post = saldo_ant - quantidade
            produto.estoque_atual = saldo_post
            produto.custo_medio = novo_custo

            mov = MovimentacaoEstoque(
                produto_id=produto.id,
                usuario_id=usuario_id,
                tipo=TipoMovimentacaoEstoque.ESTORNO_COMPRA.value,
                quantidade=quantidade,
                saldo_anterior=saldo_ant,
                saldo_posterior=saldo_post,
                custo_unitario=custo_unitario,
                compra_id=compra_id,
                motivo=f"Estorno da compra {codigo_compra}: {motivo}",
            )
            movimentacoes.append(self.repo.registrar_movimentacao(session, mov))

        return movimentacoes

    def aplicar_saida_venda_na_sessao(
        self,
        session: Session,
        *,
        usuario_id: uuid.UUID,
        venda_id: uuid.UUID,
        codigo_venda: str,
        itens: list[tuple[uuid.UUID, int]],
    ) -> dict[uuid.UUID, Decimal]:
        """
        RN-VEN-04 / RN-EST-01 / RN-CAD-04:
        Valida disponibilidade e natureza REVENDA de todos os itens, deduz saldo e grava SAIDA_VENDA.
        Retorna mapa {produto_id: custo_unitario_momento} para congelamento da margem bruta.
        """
        mapa_produtos = self.repo.buscar_produtos_para_atualizacao(
            session, [pid for pid, _ in itens]
        )

        # Valida integralmente todos os itens antes de mutar qualquer registro
        for produto_id, quantidade in itens:
            produto = mapa_produtos.get(produto_id)
            if produto is None:
                raise EntidadeNaoEncontradaError("Produto da venda não encontrado no estoque.")
            if not produto.ativo:
                raise RegraNegocioError(
                    f"O item '{produto.sku} — {produto.nome}' está inativo e não pode ser vendido."
                )
            if produto.tipo_item != TipoItem.REVENDA.value:
                raise RegraNegocioError(
                    f"O item '{produto.sku} — {produto.nome}' é um insumo interno de oficina "
                    "e está bloqueado para venda no balcão (RN-CAD-04)."
                )
            self._validar_saldo_disponivel(produto, quantidade)

        custos_congelados: dict[uuid.UUID, Decimal] = {}
        for produto_id, quantidade in itens:
            produto = mapa_produtos[produto_id]
            saldo_ant = produto.estoque_atual
            saldo_post = saldo_ant - quantidade
            custo_momento = produto.custo_medio.quantize(Decimal("0.01"))

            produto.estoque_atual = saldo_post
            custos_congelados[produto.id] = custo_momento

            mov = MovimentacaoEstoque(
                produto_id=produto.id,
                usuario_id=usuario_id,
                tipo=TipoMovimentacaoEstoque.SAIDA_VENDA.value,
                quantidade=quantidade,
                saldo_anterior=saldo_ant,
                saldo_posterior=saldo_post,
                custo_unitario=custo_momento,
                venda_id=venda_id,
                motivo=f"Faturamento da venda {codigo_venda}",
            )
            self.repo.registrar_movimentacao(session, mov)

        return custos_congelados

    def estornar_saida_venda_na_sessao(
        self,
        session: Session,
        *,
        usuario_id: uuid.UUID,
        venda_id: uuid.UUID,
        codigo_venda: str,
        motivo: str,
        itens: list[tuple[uuid.UUID, int, Decimal]],
    ) -> list[MovimentacaoEstoque]:
        """
        RN-VEN-05 / RN-EST-02:
        Recompõe o saldo físico dos produtos vendidos e registra ESTORNO_VENDA no livro-razão.
        """
        mapa_produtos = self.repo.buscar_produtos_para_atualizacao(
            session, [pid for pid, _, _ in itens]
        )
        movimentacoes: list[MovimentacaoEstoque] = []

        for produto_id, quantidade, custo_momento in itens:
            produto = mapa_produtos.get(produto_id)
            if produto is None:
                raise EntidadeNaoEncontradaError("Produto da venda não encontrado no estoque.")

            saldo_ant = produto.estoque_atual
            novo_custo = calcular_novo_custo_medio(
                saldo_anterior=saldo_ant,
                custo_medio_anterior=produto.custo_medio,
                quantidade_entrada=quantidade,
                custo_unitario_entrada=custo_momento,
            )
            saldo_post = saldo_ant + quantidade
            produto.estoque_atual = saldo_post
            produto.custo_medio = novo_custo

            mov = MovimentacaoEstoque(
                produto_id=produto.id,
                usuario_id=usuario_id,
                tipo=TipoMovimentacaoEstoque.ESTORNO_VENDA.value,
                quantidade=quantidade,
                saldo_anterior=saldo_ant,
                saldo_posterior=saldo_post,
                custo_unitario=custo_momento,
                venda_id=venda_id,
                motivo=f"Estorno da venda {codigo_venda}: {motivo}",
            )
            movimentacoes.append(self.repo.registrar_movimentacao(session, mov))

        return movimentacoes

    def aplicar_saida_os_na_sessao(
        self,
        session: Session,
        *,
        usuario_id: uuid.UUID,
        ordem_servico_id: uuid.UUID,
        codigo_os: str,
        itens: list[tuple[uuid.UUID, int]],
    ) -> dict[uuid.UUID, Decimal]:
        """
        RN-OFI-03 / RN-EST-01 / RN-CAD-04:
        Baixa imediata de peças unitárias (REVENDA) aplicadas em Ordem de Serviço (EM_MANUTENCAO).
        Retorna mapa {produto_id: custo_unitario_momento} para congelar margem no BI.
        """
        if not itens:
            return {}

        # Consolida quantidades por produto caso haja mais de uma entrada pendente
        agrupado: dict[uuid.UUID, int] = {}
        for pid, qtd in itens:
            agrupado[pid] = agrupado.get(pid, 0) + qtd

        mapa_produtos = self.repo.buscar_produtos_para_atualizacao(
            session, list(agrupado.keys())
        )

        for produto_id, quantidade_total in agrupado.items():
            produto = mapa_produtos.get(produto_id)
            if produto is None:
                raise EntidadeNaoEncontradaError("Peça da OS não encontrada no estoque.")
            if not produto.ativo:
                raise RegraNegocioError(
                    f"A peça '{produto.sku} — {produto.nome}' está inativa e não pode sair para manutenção."
                )
            if produto.tipo_item != TipoItem.REVENDA.value:
                raise RegraNegocioError(
                    f"O item '{produto.sku} — {produto.nome}' é um INSUMO_OFICINA e deve ser "
                    "requisitado por embalagem fechada no módulo de Estoque (RN-EST-05 / RN-CAD-04)."
                )
            self._validar_saldo_disponivel(produto, quantidade_total)

        custos_congelados: dict[uuid.UUID, Decimal] = {}
        for produto_id, quantidade_total in agrupado.items():
            produto = mapa_produtos[produto_id]
            saldo_ant = produto.estoque_atual
            saldo_post = saldo_ant - quantidade_total
            custo_momento = produto.custo_medio.quantize(Decimal("0.01"))

            produto.estoque_atual = saldo_post
            custos_congelados[produto.id] = custo_momento

            mov = MovimentacaoEstoque(
                produto_id=produto.id,
                usuario_id=usuario_id,
                tipo=TipoMovimentacaoEstoque.SAIDA_OS.value,
                quantidade=quantidade_total,
                saldo_anterior=saldo_ant,
                saldo_posterior=saldo_post,
                custo_unitario=custo_momento,
                ordem_servico_id=ordem_servico_id,
                motivo=f"Aplicação de peça em bancada na OS {codigo_os}",
            )
            self.repo.registrar_movimentacao(session, mov)

        return custos_congelados

    def estornar_saida_os_na_sessao(
        self,
        session: Session,
        *,
        usuario_id: uuid.UUID,
        ordem_servico_id: uuid.UUID,
        codigo_os: str,
        motivo: str,
        itens: list[tuple[uuid.UUID, int, Decimal]],
    ) -> list[MovimentacaoEstoque]:
        """
        RN-OFI-03 / RN-EST-02:
        Recompõe no estoque as peças efetivamente baixadas de uma OS (cancelamento excepcional
        ou devolução de peça durante manutenção), gravando ESTORNO_OS no livro-razão.
        """
        if not itens:
            return []

        mapa_produtos = self.repo.buscar_produtos_para_atualizacao(
            session, [pid for pid, _, _ in itens]
        )
        movimentacoes: list[MovimentacaoEstoque] = []

        for produto_id, quantidade, custo_momento in itens:
            produto = mapa_produtos.get(produto_id)
            if produto is None:
                raise EntidadeNaoEncontradaError("Peça da OS não encontrada no estoque.")

            saldo_ant = produto.estoque_atual
            novo_custo = calcular_novo_custo_medio(
                saldo_anterior=saldo_ant,
                custo_medio_anterior=produto.custo_medio,
                quantidade_entrada=quantidade,
                custo_unitario_entrada=custo_momento,
            )
            saldo_post = saldo_ant + quantidade
            produto.estoque_atual = saldo_post
            produto.custo_medio = novo_custo

            mov = MovimentacaoEstoque(
                produto_id=produto.id,
                usuario_id=usuario_id,
                tipo=TipoMovimentacaoEstoque.ESTORNO_OS.value,
                quantidade=quantidade,
                saldo_anterior=saldo_ant,
                saldo_posterior=saldo_post,
                custo_unitario=custo_momento,
                ordem_servico_id=ordem_servico_id,
                motivo=f"Estorno de peça da OS {codigo_os}: {motivo}",
            )
            movimentacoes.append(self.repo.registrar_movimentacao(session, mov))

        return movimentacoes

    # -------------------------------------------------------------------------
    # AUXILIARES PRIVADOS
    # -------------------------------------------------------------------------

    def _autorizar_leitura_estoque(
        self, session: Session, ator: Usuario
    ) -> tuple[Usuario, Usuario]:
        ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
        if not pode_acessar_modulo(ator_rbac, ModuloSistema.ESTOQUE):
            raise PermissaoNegadaError("Sem permissão para consultar o módulo de Estoque.")
        return ator_db, ator_rbac

    def _obter_produto_bloqueado_obrigatorio(
        self, session: Session, produto_id: uuid.UUID
    ) -> Produto:
        produto = self.repo.buscar_produto_para_atualizacao(session, produto_id)
        if produto is None:
            raise EntidadeNaoEncontradaError("Produto não encontrado.")
        return produto

    @staticmethod
    def _validar_saldo_disponivel(produto: Produto, quantidade_solicitada: int) -> None:
        if produto.estoque_atual < quantidade_solicitada:
            raise RegraNegocioError(
                f"Saldo insuficiente para '{produto.sku} — {produto.nome}': "
                f"disponível {produto.estoque_atual} {produto.unidade}, "
                f"solicitado {quantidade_solicitada} {produto.unidade}."
            )

    @staticmethod
    def _projetar_saldo(produto: Produto, pode_ver_custo: bool) -> SaldoEstoqueVisaoDTO:
        situacao = _classificar_situacao_saldo(
            produto.estoque_atual, produto.estoque_minimo
        )
        valor_item = (
            (Decimal(produto.estoque_atual) * produto.custo_medio).quantize(
                Decimal("0.01")
            )
            if pode_ver_custo
            else None
        )
        return SaldoEstoqueVisaoDTO(
            id=produto.id,
            categoria_id=produto.categoria_id,
            categoria_nome=produto.categoria.nome if produto.categoria else "—",
            sku=produto.sku,
            nome=produto.nome,
            tipo_item=produto.tipo_item,
            unidade=produto.unidade,
            localizacao=produto.localizacao,
            estoque_atual=produto.estoque_atual,
            estoque_minimo=produto.estoque_minimo,
            situacao_estoque=situacao,
            em_ponto_reposicao=(produto.estoque_atual <= produto.estoque_minimo),
            custo_medio=produto.custo_medio if pode_ver_custo else None,
            preco_venda=produto.preco_venda,
            valor_total_item=valor_item,
            ativo=produto.ativo,
        )

    @staticmethod
    def _projetar_movimentacao(
        mov: MovimentacaoEstoque, pode_ver_custo: bool
    ) -> MovimentacaoEstoqueVisaoDTO:
        natureza = "ENTRADA" if mov.tipo in TIPOS_ENTRADA else "SAIDA"
        return MovimentacaoEstoqueVisaoDTO(
            id=mov.id,
            criado_em=mov.criado_em,
            produto_id=mov.produto_id,
            produto_sku=mov.produto.sku if mov.produto else "—",
            produto_nome=mov.produto.nome if mov.produto else "—",
            produto_unidade=mov.produto.unidade if mov.produto else "UN",
            tipo=mov.tipo,
            natureza=natureza,
            quantidade=mov.quantidade,
            saldo_anterior=mov.saldo_anterior,
            saldo_posterior=mov.saldo_posterior,
            custo_unitario=mov.custo_unitario if pode_ver_custo else None,
            origem_rotulo=_formatar_origem_movimentacao(mov),
            motivo=mov.motivo,
            usuario_nome=mov.usuario.nome if mov.usuario else "—",
        )
