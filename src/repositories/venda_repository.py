from __future__ import annotations

import math
import uuid
from datetime import date, datetime, time, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from src.models.base import StatusVenda
from src.models.cadastros import Cliente, Usuario
from src.models.vendas import ItemVenda, Venda
from src.schemas.comum import ResultadoPaginado


class VendaRepository:
    """Persistência, geração de código VD-AAAA-NNNN e consultas paginadas de Vendas."""

    def gerar_proximo_codigo(self, session: Session, ano: int) -> str:
        prefixo = f"VD-{ano}-"
        stmt = (
            select(Venda.codigo)
            .where(Venda.codigo.like(f"{prefixo}%"))
            .order_by(Venda.codigo.desc())
            .limit(1)
        )
        ultimo = session.scalar(stmt)
        proximo_num = 1
        if ultimo and ultimo.startswith(prefixo):
            sufixo = ultimo[len(prefixo) :]
            if sufixo.isdigit():
                proximo_num = int(sufixo) + 1
        return f"{prefixo}{proximo_num:04d}"

    def buscar_por_id(
        self,
        session: Session,
        venda_id: uuid.UUID,
        *,
        para_atualizacao: bool = False,
    ) -> Optional[Venda]:
        stmt = (
            select(Venda)
            .options(
                selectinload(Venda.cliente),
                selectinload(Venda.vendedor),
                selectinload(Venda.itens).selectinload(ItemVenda.produto),
            )
            .where(Venda.id == venda_id)
        )
        if para_atualizacao:
            stmt = stmt.with_for_update()
        return session.scalar(stmt)

    def buscar_por_codigo(
        self, session: Session, codigo: str
    ) -> Optional[Venda]:
        stmt = (
            select(Venda)
            .options(
                selectinload(Venda.cliente),
                selectinload(Venda.vendedor),
                selectinload(Venda.itens).selectinload(ItemVenda.produto),
            )
            .where(func.upper(Venda.codigo) == codigo.strip().upper())
        )
        return session.scalar(stmt)

    def obter_resumo_vendas(
        self, session: Session, referencia_hoje: Optional[date] = None
    ) -> tuple[int, int, Decimal, Decimal]:
        """
        Retorna (orcamentos_abertos, vendas_concluidas_mes, faturamento_mes, ticket_medio_mes).
        """
        hoje = referencia_hoje or date.today()
        inicio_mes = datetime(hoje.year, hoje.month, 1, 0, 0, 0, tzinfo=timezone.utc)
        if hoje.month == 12:
            inicio_prox_mes = datetime(hoje.year + 1, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        else:
            inicio_prox_mes = datetime(
                hoje.year, hoje.month + 1, 1, 0, 0, 0, tzinfo=timezone.utc
            )

        orcamentos = int(
            session.scalar(
                select(func.count(Venda.id)).where(
                    Venda.status == StatusVenda.ORCAMENTO.value
                )
            )
            or 0
        )

        stmt_mes = select(
            func.count(Venda.id),
            func.coalesce(func.sum(Venda.valor_total), Decimal("0.00")),
        ).where(
            Venda.status == StatusVenda.CONCLUIDA.value,
            Venda.concluida_em >= inicio_mes,
            Venda.concluida_em < inicio_prox_mes,
        )
        qtd_mes_raw, fat_mes_raw = session.execute(stmt_mes).one()
        qtd_mes = int(qtd_mes_raw or 0)
        faturamento_mes = Decimal(str(fat_mes_raw or "0.00")).quantize(Decimal("0.01"))

        if qtd_mes > 0:
            ticket_medio = (faturamento_mes / Decimal(qtd_mes)).quantize(
                Decimal("0.01"), rounding=ROUND_HALF_UP
            )
        else:
            ticket_medio = Decimal("0.00")

        return orcamentos, qtd_mes, faturamento_mes, ticket_medio

    def listar_paginado(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        status: Optional[str] = None,
        vendedor_id: Optional[uuid.UUID] = None,
        cliente_id: Optional[uuid.UUID] = None,
        data_inicial: Optional[date] = None,
        data_final: Optional[date] = None,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[Venda]:
        filtros = []
        precisa_joins_busca = False

        if status:
            filtros.append(Venda.status == status)
        if vendedor_id is not None:
            filtros.append(Venda.vendedor_id == vendedor_id)
        if cliente_id is not None:
            filtros.append(Venda.cliente_id == cliente_id)
        if data_inicial is not None:
            dt_ini = datetime.combine(data_inicial, time.min, tzinfo=timezone.utc)
            filtros.append(Venda.criado_em >= dt_ini)
        if data_final is not None:
            dt_fim = datetime.combine(data_final, time.max, tzinfo=timezone.utc)
            filtros.append(Venda.criado_em <= dt_fim)

        if busca and busca.strip():
            precisa_joins_busca = True
            termo = f"%{busca.strip()}%"
            filtros.append(
                or_(
                    Venda.codigo.ilike(termo),
                    Cliente.nome.ilike(termo),
                    Cliente.cpf_cnpj.ilike(termo),
                    Usuario.nome.ilike(termo),
                )
            )

        stmt_count = select(func.count(Venda.id)).select_from(Venda)
        if precisa_joins_busca:
            stmt_count = stmt_count.outerjoin(Venda.cliente).join(Venda.vendedor)
        if filtros:
            stmt_count = stmt_count.where(*filtros)
        total = int(session.scalar(stmt_count) or 0)

        tam = max(1, tamanho_pagina)
        total_pags = max(1, math.ceil(total / tam))
        pag_efetiva = min(max(1, pagina), total_pags)
        offset = (pag_efetiva - 1) * tam

        stmt = select(Venda).options(
            selectinload(Venda.cliente),
            selectinload(Venda.vendedor),
            selectinload(Venda.itens).selectinload(ItemVenda.produto),
        )
        if precisa_joins_busca:
            stmt = stmt.outerjoin(Venda.cliente).join(Venda.vendedor)
        if filtros:
            stmt = stmt.where(*filtros)
        stmt = (
            stmt.order_by(
                Venda.criado_em.desc(),
                Venda.codigo.desc(),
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

    def salvar(self, session: Session, venda: Venda) -> Venda:
        session.add(venda)
        session.flush()
        return venda
