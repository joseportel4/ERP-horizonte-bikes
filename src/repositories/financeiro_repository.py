from __future__ import annotations

import uuid
from typing import Optional

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from src.models.base import TipoFinanceiro
from src.models.financeiro import CategoriaFinanceira, LancamentoFinanceiro

CAT_COMPRA_PADRAO = "Compra de Mercadorias e Insumos"
CAT_VENDA_PADRAO = "Receita de Vendas (Balcão)"
CAT_OS_PADRAO = "Receita de Oficina (Ordens de Serviço)"
CAT_OUTRAS_RECEITAS = "Outras Receitas Operacionais"
CAT_OUTRAS_DESPESAS = "Outras Despesas Administrativas"


class FinanceiroRepository:
    """Persistência de categorias financeiras e títulos de Contas a Pagar / Receber (RN-FIN-01)."""

    def buscar_categoria_por_id(
        self, session: Session, categoria_id: uuid.UUID
    ) -> Optional[CategoriaFinanceira]:
        return session.get(CategoriaFinanceira, categoria_id)

    def buscar_categoria_por_nome(
        self, session: Session, nome: str
    ) -> Optional[CategoriaFinanceira]:
        stmt = select(CategoriaFinanceira).where(
            func.lower(CategoriaFinanceira.nome) == nome.strip().lower()
        )
        return session.scalar(stmt)

    def obter_ou_criar_categoria_padrao(
        self, session: Session, *, nome: str, tipo: TipoFinanceiro
    ) -> CategoriaFinanceira:
        """
        Obtém a categoria canônica do plano de contas (seed 002) ou a cria sob demanda
        quando executando em banco limpo/teste em memória.
        """
        existente = self.buscar_categoria_por_nome(session, nome)
        if existente is not None:
            return existente

        nova = CategoriaFinanceira(
            nome=nome.strip(),
            tipo=tipo.value,
            ativo=True,
        )
        session.add(nova)
        session.flush()
        return nova

    def listar_categorias(
        self,
        session: Session,
        *,
        tipo: Optional[str] = None,
        apenas_ativas: bool = True,
    ) -> list[CategoriaFinanceira]:
        stmt = select(CategoriaFinanceira)
        if apenas_ativas:
            stmt = stmt.where(CategoriaFinanceira.ativo.is_(True))
        if tipo:
            stmt = stmt.where(CategoriaFinanceira.tipo == tipo)
        stmt = stmt.order_by(
            CategoriaFinanceira.tipo.asc(), CategoriaFinanceira.nome.asc()
        )
        return list(session.scalars(stmt).all())

    def salvar_lancamento(
        self, session: Session, lancamento: LancamentoFinanceiro
    ) -> LancamentoFinanceiro:
        session.add(lancamento)
        session.flush()
        return lancamento

    def salvar_lancamentos(
        self, session: Session, lancamentos: list[LancamentoFinanceiro]
    ) -> list[LancamentoFinanceiro]:
        session.add_all(lancamentos)
        session.flush()
        return lancamentos

    def listar_por_compra(
        self, session: Session, compra_id: uuid.UUID, *, para_atualizacao: bool = False
    ) -> list[LancamentoFinanceiro]:
        stmt = (
            select(LancamentoFinanceiro)
            .options(
                selectinload(LancamentoFinanceiro.categoria_financeira),
                selectinload(LancamentoFinanceiro.compra),
            )
            .where(LancamentoFinanceiro.compra_id == compra_id)
            .order_by(
                LancamentoFinanceiro.numero_parcela.asc(),
                LancamentoFinanceiro.criado_em.asc(),
            )
        )
        if para_atualizacao:
            stmt = stmt.with_for_update()
        return list(session.scalars(stmt).all())

    def listar_por_venda(
        self, session: Session, venda_id: uuid.UUID, *, para_atualizacao: bool = False
    ) -> list[LancamentoFinanceiro]:
        stmt = (
            select(LancamentoFinanceiro)
            .options(
                selectinload(LancamentoFinanceiro.categoria_financeira),
                selectinload(LancamentoFinanceiro.venda),
            )
            .where(LancamentoFinanceiro.venda_id == venda_id)
            .order_by(
                LancamentoFinanceiro.numero_parcela.asc(),
                LancamentoFinanceiro.criado_em.asc(),
            )
        )
        if para_atualizacao:
            stmt = stmt.with_for_update()
        return list(session.scalars(stmt).all())

    def listar_por_os(
        self,
        session: Session,
        ordem_servico_id: uuid.UUID,
        *,
        para_atualizacao: bool = False,
    ) -> list[LancamentoFinanceiro]:
        stmt = (
            select(LancamentoFinanceiro)
            .options(
                selectinload(LancamentoFinanceiro.categoria_financeira),
                selectinload(LancamentoFinanceiro.ordem_servico),
            )
            .where(LancamentoFinanceiro.ordem_servico_id == ordem_servico_id)
            .order_by(
                LancamentoFinanceiro.numero_parcela.asc(),
                LancamentoFinanceiro.criado_em.asc(),
            )
        )
        if para_atualizacao:
            stmt = stmt.with_for_update()
        return list(session.scalars(stmt).all())
