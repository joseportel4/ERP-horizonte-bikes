from __future__ import annotations

import math
import uuid
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import Session, selectinload

from src.models.base import StatusFinanceiro, TipoFinanceiro
from src.models.compras import Compra
from src.models.financeiro import CategoriaFinanceira, LancamentoFinanceiro
from src.models.oficina import OrdemServico
from src.models.vendas import Venda
from src.schemas.comum import ResultadoPaginado

CAT_COMPRA_PADRAO = "Compra de Mercadorias e Insumos"
CAT_VENDA_PADRAO = "Receita de Vendas (Balcão)"
CAT_OS_PADRAO = "Receita de Oficina (Ordens de Serviço)"
CAT_OUTRAS_RECEITAS = "Outras Receitas Operacionais"
CAT_OUTRAS_DESPESAS = "Outras Despesas Administrativas"

PLANO_CONTAS_PADRAO: tuple[tuple[str, TipoFinanceiro], ...] = (
    (CAT_VENDA_PADRAO, TipoFinanceiro.RECEITA),
    (CAT_OS_PADRAO, TipoFinanceiro.RECEITA),
    (CAT_OUTRAS_RECEITAS, TipoFinanceiro.RECEITA),
    (CAT_COMPRA_PADRAO, TipoFinanceiro.DESPESA),
    ("Aluguel e Condomínio", TipoFinanceiro.DESPESA),
    ("Energia, Água e Internet", TipoFinanceiro.DESPESA),
    ("Ferramentas e Manutenção da Oficina", TipoFinanceiro.DESPESA),
    ("Pessoal e Pró-labore", TipoFinanceiro.DESPESA),
    ("Impostos e Taxas", TipoFinanceiro.DESPESA),
    (CAT_OUTRAS_DESPESAS, TipoFinanceiro.DESPESA),
)


class FinanceiroRepository:
    """
    Persistência de categorias financeiras, títulos de Contas a Pagar / Receber
    e agregações SQL do Fluxo de Caixa (RN-FIN-01 a RN-FIN-05).
    """

    # -------------------------------------------------------------------------
    # PLANO DE CONTAS (CATEGORIAS FINANCEIRAS)
    # -------------------------------------------------------------------------

    def buscar_categoria_por_id(
        self, session: Session, categoria_id: uuid.UUID
    ) -> Optional[CategoriaFinanceira]:
        return session.get(CategoriaFinanceira, categoria_id)

    def buscar_categoria_por_nome(
        self, session: Session, nome: str
    ) -> Optional[CategoriaFinanceira]:
        alvo = nome.strip().lower()
        stmt = select(CategoriaFinanceira).where(
            or_(
                CategoriaFinanceira.nome == nome.strip(),
                func.lower(CategoriaFinanceira.nome) == alvo,
            )
        )
        encontrada = session.scalar(stmt)
        if encontrada is not None:
            return encontrada
        # Fallback para acentuação Unicode (ex.: 'Á', 'Ç', 'Ã') em ambientes SQLite de teste
        for cat in session.scalars(select(CategoriaFinanceira)).all():
            if cat.nome.strip().lower() == alvo:
                return cat
        return None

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

    def garantir_plano_contas_padrao(self, session: Session) -> None:
        """Garante idempotentemente que as categorias base do plano de contas existam."""
        nomes_existentes = {
            n.strip().lower()
            for n in session.scalars(select(CategoriaFinanceira.nome)).all()
        }
        novas: list[CategoriaFinanceira] = []
        for nome, tipo in PLANO_CONTAS_PADRAO:
            if nome.strip().lower() not in nomes_existentes:
                novas.append(
                    CategoriaFinanceira(
                        nome=nome,
                        tipo=tipo.value,
                        ativo=True,
                    )
                )
        if novas:
            session.add_all(novas)
            session.flush()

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
            CategoriaFinanceira.ativo.desc(),
            CategoriaFinanceira.tipo.asc(),
            CategoriaFinanceira.nome.asc(),
        )
        return list(session.scalars(stmt).all())

    def salvar_categoria(
        self, session: Session, categoria: CategoriaFinanceira
    ) -> CategoriaFinanceira:
        session.add(categoria)
        session.flush()
        return categoria

    # -------------------------------------------------------------------------
    # PERSISTÊNCIA E BUSCA DE LANÇAMENTOS FINANCEIROS
    # -------------------------------------------------------------------------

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

    def buscar_lancamento_por_id(
        self,
        session: Session,
        lancamento_id: uuid.UUID,
        *,
        para_atualizacao: bool = False,
    ) -> Optional[LancamentoFinanceiro]:
        stmt = (
            select(LancamentoFinanceiro)
            .options(
                selectinload(LancamentoFinanceiro.categoria_financeira),
                selectinload(LancamentoFinanceiro.compra),
                selectinload(LancamentoFinanceiro.venda),
                selectinload(LancamentoFinanceiro.ordem_servico),
                selectinload(LancamentoFinanceiro.usuario),
                selectinload(LancamentoFinanceiro.baixado_por),
            )
            .where(LancamentoFinanceiro.id == lancamento_id)
        )
        if para_atualizacao:
            stmt = stmt.with_for_update()
        return session.scalar(stmt)

    def listar_por_compra(
        self, session: Session, compra_id: uuid.UUID, *, para_atualizacao: bool = False
    ) -> list[LancamentoFinanceiro]:
        stmt = (
            select(LancamentoFinanceiro)
            .options(
                selectinload(LancamentoFinanceiro.categoria_financeira),
                selectinload(LancamentoFinanceiro.compra),
                selectinload(LancamentoFinanceiro.usuario),
                selectinload(LancamentoFinanceiro.baixado_por),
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
                selectinload(LancamentoFinanceiro.usuario),
                selectinload(LancamentoFinanceiro.baixado_por),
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
                selectinload(LancamentoFinanceiro.usuario),
                selectinload(LancamentoFinanceiro.baixado_por),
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

    # -------------------------------------------------------------------------
    # PAGINAÇÃO SQL ESCALÁVEL E AGREGAÇÕES DE TESOURARIA / FLUXO DE CAIXA
    # -------------------------------------------------------------------------

    def listar_lancamentos_paginado(
        self,
        session: Session,
        *,
        tipo: Optional[str] = None,
        status: Optional[str] = None,
        apenas_vencidos: bool = False,
        origem: Optional[str] = None,
        categoria_id: Optional[uuid.UUID] = None,
        busca: Optional[str] = None,
        campo_data: str = "vencimento",
        data_inicial: Optional[date] = None,
        data_final: Optional[date] = None,
        referencia_hoje: Optional[date] = None,
        pagina: int = 1,
        tamanho_pagina: int = 20,
    ) -> ResultadoPaginado[LancamentoFinanceiro]:
        hoje = referencia_hoje or date.today()
        filtros = []
        precisa_joins_origem = False

        if tipo:
            filtros.append(LancamentoFinanceiro.tipo == tipo)

        if apenas_vencidos:
            filtros.append(
                LancamentoFinanceiro.status == StatusFinanceiro.PENDENTE.value
            )
            filtros.append(LancamentoFinanceiro.data_vencimento < hoje)
        elif status:
            filtros.append(LancamentoFinanceiro.status == status)

        if origem:
            filtros.append(LancamentoFinanceiro.origem == origem)
        if categoria_id is not None:
            filtros.append(LancamentoFinanceiro.categoria_financeira_id == categoria_id)

        coluna_data = {
            "vencimento": LancamentoFinanceiro.data_vencimento,
            "pagamento": LancamentoFinanceiro.data_pagamento,
            "competencia": LancamentoFinanceiro.data_competencia,
        }.get(campo_data, LancamentoFinanceiro.data_vencimento)

        if data_inicial is not None:
            filtros.append(coluna_data >= data_inicial)
        if data_final is not None:
            filtros.append(coluna_data <= data_final)

        if busca and busca.strip():
            precisa_joins_origem = True
            termo = f"%{busca.strip()}%"
            filtros.append(
                or_(
                    LancamentoFinanceiro.descricao.ilike(termo),
                    Compra.codigo.ilike(termo),
                    Venda.codigo.ilike(termo),
                    OrdemServico.codigo.ilike(termo),
                )
            )

        stmt_count = select(func.count(LancamentoFinanceiro.id)).select_from(
            LancamentoFinanceiro
        )
        if precisa_joins_origem:
            stmt_count = (
                stmt_count.outerjoin(LancamentoFinanceiro.compra)
                .outerjoin(LancamentoFinanceiro.venda)
                .outerjoin(LancamentoFinanceiro.ordem_servico)
            )
        if filtros:
            stmt_count = stmt_count.where(*filtros)
        total = int(session.scalar(stmt_count) or 0)

        tam = max(1, tamanho_pagina)
        total_pags = max(1, math.ceil(total / tam))
        pag_efetiva = min(max(1, pagina), total_pags)
        offset = (pag_efetiva - 1) * tam

        prioridade_status = case(
            (
                and_(
                    LancamentoFinanceiro.status == StatusFinanceiro.PENDENTE.value,
                    LancamentoFinanceiro.data_vencimento < hoje,
                ),
                0,
            ),
            (LancamentoFinanceiro.status == StatusFinanceiro.PENDENTE.value, 1),
            (LancamentoFinanceiro.status == StatusFinanceiro.PAGO.value, 2),
            else_=3,
        )

        stmt = select(LancamentoFinanceiro).options(
            selectinload(LancamentoFinanceiro.categoria_financeira),
            selectinload(LancamentoFinanceiro.compra),
            selectinload(LancamentoFinanceiro.venda),
            selectinload(LancamentoFinanceiro.ordem_servico),
            selectinload(LancamentoFinanceiro.usuario),
            selectinload(LancamentoFinanceiro.baixado_por),
        )
        if precisa_joins_origem:
            stmt = (
                stmt.outerjoin(LancamentoFinanceiro.compra)
                .outerjoin(LancamentoFinanceiro.venda)
                .outerjoin(LancamentoFinanceiro.ordem_servico)
            )
        if filtros:
            stmt = stmt.where(*filtros)
        stmt = (
            stmt.order_by(
                prioridade_status.asc(),
                LancamentoFinanceiro.data_vencimento.asc(),
                LancamentoFinanceiro.numero_parcela.asc(),
                LancamentoFinanceiro.criado_em.desc(),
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

    def obter_resumo_painel(
        self, session: Session, *, referencia_hoje: Optional[date] = None
    ) -> dict[str, Decimal | int]:
        hoje = referencia_hoje or date.today()
        inicio_mes = date(hoje.year, hoje.month, 1)
        if hoje.month == 12:
            inicio_prox_mes = date(hoje.year + 1, 1, 1)
        else:
            inicio_prox_mes = date(hoje.year, hoje.month + 1, 1)

        cond_rec_pago = and_(
            LancamentoFinanceiro.status == StatusFinanceiro.PAGO.value,
            LancamentoFinanceiro.tipo == TipoFinanceiro.RECEITA.value,
        )
        cond_desp_pago = and_(
            LancamentoFinanceiro.status == StatusFinanceiro.PAGO.value,
            LancamentoFinanceiro.tipo == TipoFinanceiro.DESPESA.value,
        )
        cond_rec_pend = and_(
            LancamentoFinanceiro.status == StatusFinanceiro.PENDENTE.value,
            LancamentoFinanceiro.tipo == TipoFinanceiro.RECEITA.value,
        )
        cond_rec_venc = and_(
            cond_rec_pend,
            LancamentoFinanceiro.data_vencimento < hoje,
        )
        cond_desp_pend = and_(
            LancamentoFinanceiro.status == StatusFinanceiro.PENDENTE.value,
            LancamentoFinanceiro.tipo == TipoFinanceiro.DESPESA.value,
        )
        cond_desp_venc = and_(
            cond_desp_pend,
            LancamentoFinanceiro.data_vencimento < hoje,
        )
        cond_mes_pagto = and_(
            LancamentoFinanceiro.data_pagamento >= inicio_mes,
            LancamentoFinanceiro.data_pagamento < inicio_prox_mes,
        )

        stmt = select(
            func.coalesce(
                func.sum(case((cond_rec_pago, LancamentoFinanceiro.valor_pago), else_=Decimal("0.00"))),
                Decimal("0.00"),
            ),
            func.coalesce(
                func.sum(case((cond_desp_pago, LancamentoFinanceiro.valor_pago), else_=Decimal("0.00"))),
                Decimal("0.00"),
            ),
            func.coalesce(
                func.sum(case((cond_rec_pend, LancamentoFinanceiro.valor_original), else_=Decimal("0.00"))),
                Decimal("0.00"),
            ),
            func.coalesce(
                func.sum(case((cond_rec_venc, LancamentoFinanceiro.valor_original), else_=Decimal("0.00"))),
                Decimal("0.00"),
            ),
            func.coalesce(
                func.sum(case((cond_rec_venc, 1), else_=0)),
                0,
            ),
            func.coalesce(
                func.sum(case((cond_desp_pend, LancamentoFinanceiro.valor_original), else_=Decimal("0.00"))),
                Decimal("0.00"),
            ),
            func.coalesce(
                func.sum(case((cond_desp_venc, LancamentoFinanceiro.valor_original), else_=Decimal("0.00"))),
                Decimal("0.00"),
            ),
            func.coalesce(
                func.sum(case((cond_desp_venc, 1), else_=0)),
                0,
            ),
            func.coalesce(
                func.sum(
                    case(
                        (and_(cond_rec_pago, cond_mes_pagto), LancamentoFinanceiro.valor_pago),
                        else_=Decimal("0.00"),
                    )
                ),
                Decimal("0.00"),
            ),
            func.coalesce(
                func.sum(
                    case(
                        (and_(cond_desp_pago, cond_mes_pagto), LancamentoFinanceiro.valor_pago),
                        else_=Decimal("0.00"),
                    )
                ),
                Decimal("0.00"),
            ),
        )
        row = session.execute(stmt).one()
        q = lambda v: Decimal(str(v or "0.00")).quantize(Decimal("0.01"))

        tot_rec_pago = q(row[0])
        tot_desp_pago = q(row[1])
        rec_mes = q(row[8])
        desp_mes = q(row[9])

        return {
            "saldo_atual_caixa": (tot_rec_pago - tot_desp_pago).quantize(Decimal("0.01")),
            "a_receber_pendente": q(row[2]),
            "a_receber_vencido": q(row[3]),
            "qtd_receber_vencido": int(row[4] or 0),
            "a_pagar_pendente": q(row[5]),
            "a_pagar_vencido": q(row[6]),
            "qtd_pagar_vencido": int(row[7] or 0),
            "receitas_pagas_mes": rec_mes,
            "despesas_pagas_mes": desp_mes,
            "resultado_realizado_mes": (rec_mes - desp_mes).quantize(Decimal("0.01")),
        }

    def obter_insumos_fluxo_caixa(
        self,
        session: Session,
        *,
        data_inicial: date,
        data_final: date,
    ) -> tuple[
        Decimal,
        list[tuple[date, str, str, Decimal]],
        list[tuple[date, str, str, Decimal]],
    ]:
        """
        Retorna via SQL ANSI puro:
        1. saldo_inicial_realizado (receitas pagas - despesas pagas antes de data_inicial)
        2. realizados_periodo: lista de (data_pagamento, origem, tipo, soma_valor_pago)
        3. pendentes_periodo: lista de (data_vencimento, origem, tipo, soma_valor_original)
        """
        stmt_ini = select(
            func.coalesce(
                func.sum(
                    case(
                        (
                            LancamentoFinanceiro.tipo == TipoFinanceiro.RECEITA.value,
                            LancamentoFinanceiro.valor_pago,
                        ),
                        else_=Decimal("0.00"),
                    )
                ),
                Decimal("0.00"),
            ),
            func.coalesce(
                func.sum(
                    case(
                        (
                            LancamentoFinanceiro.tipo == TipoFinanceiro.DESPESA.value,
                            LancamentoFinanceiro.valor_pago,
                        ),
                        else_=Decimal("0.00"),
                    )
                ),
                Decimal("0.00"),
            ),
        ).where(
            LancamentoFinanceiro.status == StatusFinanceiro.PAGO.value,
            LancamentoFinanceiro.data_pagamento < data_inicial,
        )
        rec_ant, desp_ant = session.execute(stmt_ini).one()
        saldo_ini = (
            Decimal(str(rec_ant or "0.00")) - Decimal(str(desp_ant or "0.00"))
        ).quantize(Decimal("0.01"))

        stmt_real = (
            select(
                LancamentoFinanceiro.data_pagamento,
                LancamentoFinanceiro.origem,
                LancamentoFinanceiro.tipo,
                func.coalesce(func.sum(LancamentoFinanceiro.valor_pago), Decimal("0.00")),
            )
            .where(
                LancamentoFinanceiro.status == StatusFinanceiro.PAGO.value,
                LancamentoFinanceiro.data_pagamento >= data_inicial,
                LancamentoFinanceiro.data_pagamento <= data_final,
            )
            .group_by(
                LancamentoFinanceiro.data_pagamento,
                LancamentoFinanceiro.origem,
                LancamentoFinanceiro.tipo,
            )
        )
        realizados = [
            (
                dt,
                str(orig),
                str(tp),
                Decimal(str(soma or "0.00")).quantize(Decimal("0.01")),
            )
            for dt, orig, tp, soma in session.execute(stmt_real).all()
            if dt is not None
        ]

        stmt_pend = (
            select(
                LancamentoFinanceiro.data_vencimento,
                LancamentoFinanceiro.origem,
                LancamentoFinanceiro.tipo,
                func.coalesce(
                    func.sum(LancamentoFinanceiro.valor_original), Decimal("0.00")
                ),
            )
            .where(
                LancamentoFinanceiro.status == StatusFinanceiro.PENDENTE.value,
                LancamentoFinanceiro.data_vencimento >= data_inicial,
                LancamentoFinanceiro.data_vencimento <= data_final,
            )
            .group_by(
                LancamentoFinanceiro.data_vencimento,
                LancamentoFinanceiro.origem,
                LancamentoFinanceiro.tipo,
            )
        )
        pendentes = [
            (
                dt,
                str(orig),
                str(tp),
                Decimal(str(soma or "0.00")).quantize(Decimal("0.01")),
            )
            for dt, orig, tp, soma in session.execute(stmt_pend).all()
            if dt is not None
        ]

        return saldo_ini, realizados, pendentes
