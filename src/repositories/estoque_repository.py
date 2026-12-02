from __future__ import annotations

import math
import uuid
from datetime import date, datetime, time, timezone
from decimal import Decimal
from typing import Iterable, Optional

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, selectinload

from src.models.cadastros import Produto
from src.models.estoque import MovimentacaoEstoque
from src.schemas.comum import ResultadoPaginado


class EstoqueRepository:
    """Consultas paginadas de saldos, agregadores e persistência do livro-razão (RN-EST-02)."""

    def buscar_produto_para_atualizacao(
        self, session: Session, produto_id: uuid.UUID
    ) -> Optional[Produto]:
        stmt = (
            select(Produto)
            .options(selectinload(Produto.categoria))
            .where(Produto.id == produto_id)
            .with_for_update()
        )
        return session.scalar(stmt)

    def buscar_produtos_para_atualizacao(
        self, session: Session, produto_ids: Iterable[uuid.UUID]
    ) -> dict[uuid.UUID, Produto]:
        """
        Bloqueia múltiplos produtos em ordem determinística de UUID para evitar deadlocks
        em operações transacionais com vários itens (ex.: recebimento/estorno de compra).
        """
        ids_ordenados = sorted(set(produto_ids))
        if not ids_ordenados:
            return {}
        stmt = (
            select(Produto)
            .options(selectinload(Produto.categoria))
            .where(Produto.id.in_(ids_ordenados))
            .order_by(Produto.id.asc())
            .with_for_update()
        )
        produtos = list(session.scalars(stmt).all())
        return {p.id: p for p in produtos}

    def obter_resumo_estoque(
        self, session: Session
    ) -> tuple[int, int, int, Decimal]:
        """
        Retorna (total_ativos, total_criticos, total_zerados, valor_total_estoque)
        em uma única consulta SQL agregada sobre itens ativos.
        """
        stmt = select(
            func.count(Produto.id),
            func.coalesce(
                func.sum(
                    case(
                        (Produto.estoque_atual <= Produto.estoque_minimo, 1),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(case((Produto.estoque_atual == 0, 1), else_=0)),
                0,
            ),
            func.coalesce(
                func.sum(Produto.estoque_atual * Produto.custo_medio),
                Decimal("0.00"),
            ),
        ).where(Produto.ativo.is_(True))

        linha = session.execute(stmt).one()
        total_ativos = int(linha[0] or 0)
        total_criticos = int(linha[1] or 0)
        total_zerados = int(linha[2] or 0)
        valor_total = Decimal(str(linha[3] or "0.00")).quantize(Decimal("0.01"))
        return total_ativos, total_criticos, total_zerados, valor_total

    def _montar_filtros_saldos(
        self,
        *,
        busca: Optional[str],
        categoria_id: Optional[uuid.UUID],
        tipo_item: Optional[str],
        apenas_criticos: bool,
        apenas_ativos: bool,
    ) -> list:
        filtros = []
        if apenas_ativos:
            filtros.append(Produto.ativo.is_(True))
        if categoria_id is not None:
            filtros.append(Produto.categoria_id == categoria_id)
        if tipo_item:
            filtros.append(Produto.tipo_item == tipo_item)
        if apenas_criticos:
            filtros.append(Produto.estoque_atual <= Produto.estoque_minimo)
        if busca and busca.strip():
            termo = f"%{busca.strip()}%"
            filtros.append(
                or_(
                    Produto.sku.ilike(termo),
                    Produto.nome.ilike(termo),
                    Produto.localizacao.ilike(termo),
                )
            )
        return filtros

    def listar_saldos_paginado(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        categoria_id: Optional[uuid.UUID] = None,
        tipo_item: Optional[str] = None,
        apenas_criticos: bool = False,
        apenas_ativos: bool = True,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[Produto]:
        filtros = self._montar_filtros_saldos(
            busca=busca,
            categoria_id=categoria_id,
            tipo_item=tipo_item,
            apenas_criticos=apenas_criticos,
            apenas_ativos=apenas_ativos,
        )
        stmt_count = select(func.count()).select_from(Produto)
        if filtros:
            stmt_count = stmt_count.where(*filtros)
        total = int(session.scalar(stmt_count) or 0)

        tam = max(1, tamanho_pagina)
        total_pags = max(1, math.ceil(total / tam))
        pag_efetiva = min(max(1, pagina), total_pags)
        offset = (pag_efetiva - 1) * tam

        critico_ordem = case(
            (Produto.estoque_atual <= Produto.estoque_minimo, 0),
            else_=1,
        )
        stmt = select(Produto).options(selectinload(Produto.categoria))
        if filtros:
            stmt = stmt.where(*filtros)
        stmt = (
            stmt.order_by(
                Produto.ativo.desc(),
                critico_ordem.asc(),
                Produto.nome.asc(),
            )
            .limit(tam)
            .offset(offset)
        )
        itens = list(session.scalars(stmt).all())
        return ResultadoPaginado(
            itens=itens,
            total=total,
            pagina=pag_efetiva,
            tamanho_pagina=tam,
        )

    def registrar_movimentacao(
        self, session: Session, movimentacao: MovimentacaoEstoque
    ) -> MovimentacaoEstoque:
        session.add(movimentacao)
        session.flush()
        return movimentacao

    def listar_movimentacoes_paginado(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        produto_id: Optional[uuid.UUID] = None,
        tipo: Optional[str] = None,
        data_inicial: Optional[date] = None,
        data_final: Optional[date] = None,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[MovimentacaoEstoque]:
        filtros = []
        precisa_join_produto = False

        if produto_id is not None:
            filtros.append(MovimentacaoEstoque.produto_id == produto_id)
        if tipo:
            filtros.append(MovimentacaoEstoque.tipo == tipo)
        if data_inicial is not None:
            dt_ini = datetime.combine(data_inicial, time.min, tzinfo=timezone.utc)
            filtros.append(MovimentacaoEstoque.criado_em >= dt_ini)
        if data_final is not None:
            dt_fim = datetime.combine(data_final, time.max, tzinfo=timezone.utc)
            filtros.append(MovimentacaoEstoque.criado_em <= dt_fim)
        if busca and busca.strip():
            precisa_join_produto = True
            termo = f"%{busca.strip()}%"
            filtros.append(
                or_(
                    Produto.sku.ilike(termo),
                    Produto.nome.ilike(termo),
                    MovimentacaoEstoque.motivo.ilike(termo),
                )
            )

        stmt_count = select(func.count(MovimentacaoEstoque.id)).select_from(
            MovimentacaoEstoque
        )
        if precisa_join_produto:
            stmt_count = stmt_count.join(MovimentacaoEstoque.produto)
        if filtros:
            stmt_count = stmt_count.where(*filtros)
        total = int(session.scalar(stmt_count) or 0)

        tam = max(1, tamanho_pagina)
        total_pags = max(1, math.ceil(total / tam))
        pag_efetiva = min(max(1, pagina), total_pags)
        offset = (pag_efetiva - 1) * tam

        stmt = select(MovimentacaoEstoque).options(
            selectinload(MovimentacaoEstoque.produto),
            selectinload(MovimentacaoEstoque.usuario),
            selectinload(MovimentacaoEstoque.compra),
            selectinload(MovimentacaoEstoque.venda),
            selectinload(MovimentacaoEstoque.ordem_servico),
        )
        if precisa_join_produto:
            stmt = stmt.join(MovimentacaoEstoque.produto)
        if filtros:
            stmt = stmt.where(*filtros)
        stmt = (
            stmt.order_by(
                MovimentacaoEstoque.criado_em.desc(),
                MovimentacaoEstoque.id.desc(),
            )
            .limit(tam)
            .offset(offset)
        )
        itens = list(session.scalars(stmt).all())
        return ResultadoPaginado(
            itens=itens,
            total=total,
            pagina=pag_efetiva,
            tamanho_pagina=tam,
        )
