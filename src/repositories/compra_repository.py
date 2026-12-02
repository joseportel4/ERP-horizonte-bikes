from __future__ import annotations

import math
import uuid
from datetime import date, datetime, time, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from src.models.base import StatusCompra
from src.models.cadastros import Fornecedor
from src.models.compras import Compra, ItemCompra
from src.schemas.comum import ResultadoPaginado


class CompraRepository:
    """Persistência, geração de código CP-AAAA-NNNN e consultas paginadas de Compras."""

    def gerar_proximo_codigo(self, session: Session, ano: int) -> str:
        prefixo = f"CP-{ano}-"
        stmt = (
            select(Compra.codigo)
            .where(Compra.codigo.like(f"{prefixo}%"))
            .order_by(Compra.codigo.desc())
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
        compra_id: uuid.UUID,
        *,
        para_atualizacao: bool = False,
    ) -> Optional[Compra]:
        stmt = (
            select(Compra)
            .options(
                selectinload(Compra.fornecedor),
                selectinload(Compra.usuario),
                selectinload(Compra.recebido_por),
                selectinload(Compra.itens).selectinload(ItemCompra.produto),
            )
            .where(Compra.id == compra_id)
        )
        if para_atualizacao:
            stmt = stmt.with_for_update()
        return session.scalar(stmt)

    def buscar_por_codigo(
        self, session: Session, codigo: str
    ) -> Optional[Compra]:
        stmt = (
            select(Compra)
            .options(
                selectinload(Compra.fornecedor),
                selectinload(Compra.usuario),
                selectinload(Compra.recebido_por),
                selectinload(Compra.itens).selectinload(ItemCompra.produto),
            )
            .where(func.upper(Compra.codigo) == codigo.strip().upper())
        )
        return session.scalar(stmt)

    def obter_resumo_compras(
        self, session: Session, referencia_hoje: Optional[date] = None
    ) -> tuple[int, int, Decimal]:
        """
        Retorna (pedidos_abertos, recebidas_mes_atual, valor_recebido_mes_atual).
        """
        hoje = referencia_hoje or date.today()
        inicio_mes = datetime(hoje.year, hoje.month, 1, 0, 0, 0, tzinfo=timezone.utc)
        if hoje.month == 12:
            inicio_prox_mes = datetime(hoje.year + 1, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        else:
            inicio_prox_mes = datetime(
                hoje.year, hoje.month + 1, 1, 0, 0, 0, tzinfo=timezone.utc
            )

        abertos = int(
            session.scalar(
                select(func.count(Compra.id)).where(
                    Compra.status == StatusCompra.ABERTA.value
                )
            )
            or 0
        )

        stmt_mes = select(
            func.count(Compra.id),
            func.coalesce(func.sum(Compra.valor_total), Decimal("0.00")),
        ).where(
            Compra.status == StatusCompra.RECEBIDA.value,
            Compra.recebida_em >= inicio_mes,
            Compra.recebida_em < inicio_prox_mes,
        )
        qtd_mes, valor_mes = session.execute(stmt_mes).one()
        return (
            abertos,
            int(qtd_mes or 0),
            Decimal(str(valor_mes or "0.00")).quantize(Decimal("0.01")),
        )

    def listar_paginado(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        status: Optional[str] = None,
        fornecedor_id: Optional[uuid.UUID] = None,
        data_inicial: Optional[date] = None,
        data_final: Optional[date] = None,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[Compra]:
        filtros = []
        precisa_join_fornecedor = False

        if status:
            filtros.append(Compra.status == status)
        if fornecedor_id is not None:
            filtros.append(Compra.fornecedor_id == fornecedor_id)
        if data_inicial is not None:
            filtros.append(Compra.data_emissao >= data_inicial)
        if data_final is not None:
            filtros.append(Compra.data_emissao <= data_final)
        if busca and busca.strip():
            precisa_join_fornecedor = True
            termo = f"%{busca.strip()}%"
            filtros.append(
                or_(
                    Compra.codigo.ilike(termo),
                    Compra.numero_nota.ilike(termo),
                    Fornecedor.razao_social.ilike(termo),
                    Fornecedor.nome_fantasia.ilike(termo),
                    Fornecedor.cnpj_cpf.ilike(termo),
                )
            )

        stmt_count = select(func.count(Compra.id)).select_from(Compra)
        if precisa_join_fornecedor:
            stmt_count = stmt_count.join(Compra.fornecedor)
        if filtros:
            stmt_count = stmt_count.where(*filtros)
        total = int(session.scalar(stmt_count) or 0)

        tam = max(1, tamanho_pagina)
        total_pags = max(1, math.ceil(total / tam))
        pag_efetiva = min(max(1, pagina), total_pags)
        offset = (pag_efetiva - 1) * tam

        stmt = select(Compra).options(
            selectinload(Compra.fornecedor),
            selectinload(Compra.usuario),
            selectinload(Compra.recebido_por),
            selectinload(Compra.itens).selectinload(ItemCompra.produto),
        )
        if precisa_join_fornecedor:
            stmt = stmt.join(Compra.fornecedor)
        if filtros:
            stmt = stmt.where(*filtros)
        stmt = (
            stmt.order_by(
                Compra.data_emissao.desc(),
                Compra.criado_em.desc(),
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

    def salvar(self, session: Session, compra: Compra) -> Compra:
        session.add(compra)
        session.flush()
        return compra
