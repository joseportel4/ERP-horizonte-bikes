from __future__ import annotations

import math
import uuid
from datetime import date, datetime, time, timezone
from decimal import Decimal
from typing import Optional

from sqlalchemy import case, func, or_, select
from sqlalchemy.orm import Session, selectinload

from src.models.base import StatusOS
from src.models.cadastros import BicicletaCliente, Cliente
from src.models.oficina import (
    OSHistoricoStatus,
    OSPeca,
    OSServico,
    OrdemServico,
)
from src.schemas.comum import ResultadoPaginado


class OrdemServicoRepository:
    """Persistência, código OS-AAAA-NNNN, histórico de SLA e consultas paginadas de OS."""

    def gerar_proximo_codigo(self, session: Session, ano: int) -> str:
        prefixo = f"OS-{ano}-"
        stmt = (
            select(OrdemServico.codigo)
            .where(OrdemServico.codigo.like(f"{prefixo}%"))
            .order_by(OrdemServico.codigo.desc())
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
        os_id: uuid.UUID,
        *,
        para_atualizacao: bool = False,
    ) -> Optional[OrdemServico]:
        stmt = (
            select(OrdemServico)
            .options(
                selectinload(OrdemServico.cliente),
                selectinload(OrdemServico.bicicleta),
                selectinload(OrdemServico.mecanico),
                selectinload(OrdemServico.aberto_por),
                selectinload(OrdemServico.entregue_por),
                selectinload(OrdemServico.servicos).selectinload(OSServico.servico),
                selectinload(OrdemServico.pecas).selectinload(OSPeca.produto),
                selectinload(OrdemServico.historico_status).selectinload(
                    OSHistoricoStatus.usuario
                ),
            )
            .where(OrdemServico.id == os_id)
        )
        if para_atualizacao:
            stmt = stmt.with_for_update()
        return session.scalar(stmt)

    def buscar_por_codigo(
        self, session: Session, codigo: str
    ) -> Optional[OrdemServico]:
        stmt = (
            select(OrdemServico)
            .options(
                selectinload(OrdemServico.cliente),
                selectinload(OrdemServico.bicicleta),
                selectinload(OrdemServico.mecanico),
                selectinload(OrdemServico.aberto_por),
                selectinload(OrdemServico.entregue_por),
                selectinload(OrdemServico.servicos).selectinload(OSServico.servico),
                selectinload(OrdemServico.pecas).selectinload(OSPeca.produto),
                selectinload(OrdemServico.historico_status).selectinload(
                    OSHistoricoStatus.usuario
                ),
            )
            .where(func.upper(OrdemServico.codigo) == codigo.strip().upper())
        )
        return session.scalar(stmt)

    def obter_resumo_oficina(
        self, session: Session, referencia_hoje: Optional[date] = None
    ) -> tuple[int, int, int, int, Decimal]:
        """
        Retorna (aguardando_fila, em_manutencao, prontas_retirada, entregues_mes, receita_entregues_mes).
        """
        hoje = referencia_hoje or date.today()
        inicio_mes = datetime(hoje.year, hoje.month, 1, 0, 0, 0, tzinfo=timezone.utc)
        if hoje.month == 12:
            inicio_prox_mes = datetime(hoje.year + 1, 1, 1, 0, 0, 0, tzinfo=timezone.utc)
        else:
            inicio_prox_mes = datetime(
                hoje.year, hoje.month + 1, 1, 0, 0, 0, tzinfo=timezone.utc
            )

        stmt_ativos = select(
            func.coalesce(
                func.sum(
                    case(
                        (
                            OrdemServico.status.in_(
                                [
                                    StatusOS.ABERTA.value,
                                    StatusOS.AGUARDANDO_APROVACAO.value,
                                ]
                            ),
                            1,
                        ),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (OrdemServico.status == StatusOS.EM_MANUTENCAO.value, 1),
                        else_=0,
                    )
                ),
                0,
            ),
            func.coalesce(
                func.sum(
                    case((OrdemServico.status == StatusOS.PRONTA.value, 1), else_=0)
                ),
                0,
            ),
        )
        fila_raw, manut_raw, prontas_raw = session.execute(stmt_ativos).one()

        stmt_mes = select(
            func.count(OrdemServico.id),
            func.coalesce(func.sum(OrdemServico.valor_total), Decimal("0.00")),
        ).where(
            OrdemServico.status == StatusOS.ENTREGUE.value,
            OrdemServico.entregue_em >= inicio_mes,
            OrdemServico.entregue_em < inicio_prox_mes,
        )
        entregues_raw, receita_raw = session.execute(stmt_mes).one()

        return (
            int(fila_raw or 0),
            int(manut_raw or 0),
            int(prontas_raw or 0),
            int(entregues_raw or 0),
            Decimal(str(receita_raw or "0.00")).quantize(Decimal("0.01")),
        )

    def listar_paginado(
        self,
        session: Session,
        *,
        busca: Optional[str] = None,
        status: Optional[str] = None,
        apenas_ativas_bancada: bool = False,
        mecanico_id: Optional[uuid.UUID] = None,
        cliente_id: Optional[uuid.UUID] = None,
        data_inicial: Optional[date] = None,
        data_final: Optional[date] = None,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[OrdemServico]:
        filtros = []
        precisa_joins_busca = False

        if status:
            filtros.append(OrdemServico.status == status)
        elif apenas_ativas_bancada:
            filtros.append(
                OrdemServico.status.in_(
                    [
                        StatusOS.ABERTA.value,
                        StatusOS.AGUARDANDO_APROVACAO.value,
                        StatusOS.EM_MANUTENCAO.value,
                        StatusOS.PRONTA.value,
                    ]
                )
            )
        if mecanico_id is not None:
            filtros.append(OrdemServico.mecanico_id == mecanico_id)
        if cliente_id is not None:
            filtros.append(OrdemServico.cliente_id == cliente_id)
        if data_inicial is not None:
            dt_ini = datetime.combine(data_inicial, time.min, tzinfo=timezone.utc)
            filtros.append(OrdemServico.criado_em >= dt_ini)
        if data_final is not None:
            dt_fim = datetime.combine(data_final, time.max, tzinfo=timezone.utc)
            filtros.append(OrdemServico.criado_em <= dt_fim)

        if busca and busca.strip():
            precisa_joins_busca = True
            termo = f"%{busca.strip()}%"
            filtros.append(
                or_(
                    OrdemServico.codigo.ilike(termo),
                    Cliente.nome.ilike(termo),
                    Cliente.cpf_cnpj.ilike(termo),
                    BicicletaCliente.marca.ilike(termo),
                    BicicletaCliente.modelo.ilike(termo),
                    BicicletaCliente.numero_serie.ilike(termo),
                )
            )

        stmt_count = select(func.count(OrdemServico.id)).select_from(OrdemServico)
        if precisa_joins_busca:
            stmt_count = stmt_count.join(OrdemServico.cliente).join(
                OrdemServico.bicicleta
            )
        if filtros:
            stmt_count = stmt_count.where(*filtros)
        total = int(session.scalar(stmt_count) or 0)

        tam = max(1, tamanho_pagina)
        total_pags = max(1, math.ceil(total / tam))
        pag_efetiva = min(max(1, pagina), total_pags)
        offset = (pag_efetiva - 1) * tam

        stmt = select(OrdemServico).options(
            selectinload(OrdemServico.cliente),
            selectinload(OrdemServico.bicicleta),
            selectinload(OrdemServico.mecanico),
            selectinload(OrdemServico.aberto_por),
            selectinload(OrdemServico.entregue_por),
            selectinload(OrdemServico.servicos).selectinload(OSServico.servico),
            selectinload(OrdemServico.pecas).selectinload(OSPeca.produto),
        )
        if precisa_joins_busca:
            stmt = stmt.join(OrdemServico.cliente).join(OrdemServico.bicicleta)
        if filtros:
            stmt = stmt.where(*filtros)
        stmt = (
            stmt.order_by(
                OrdemServico.criado_em.desc(),
                OrdemServico.codigo.desc(),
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

    def registrar_historico(
        self, session: Session, historico: OSHistoricoStatus
    ) -> OSHistoricoStatus:
        session.add(historico)
        session.flush()
        return historico

    def salvar(self, session: Session, os_obj: OrdemServico) -> OrdemServico:
        session.add(os_obj)
        session.flush()
        return os_obj
