from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal, ROUND_DOWN
from typing import Optional

from sqlalchemy.orm import Session

from src.models.base import (
    FormaPagamento,
    OrigemFinanceiro,
    StatusFinanceiro,
    TipoFinanceiro,
)
from src.models.financeiro import LancamentoFinanceiro
from src.repositories.financeiro_repository import (
    CAT_COMPRA_PADRAO,
    CAT_OUTRAS_DESPESAS,
    CAT_OUTRAS_RECEITAS,
    CAT_VENDA_PADRAO,
    FinanceiroRepository,
)
from src.schemas.financeiro import (
    CondicaoPagamentoDTO,
    LancamentoFinanceiroVisaoDTO,
    ParcelaCalculadaDTO,
)
from src.schemas.vendas import eh_pagamento_a_vista
from src.services.exceptions import RegraNegocioError


def calcular_parcelas_exatas(
    valor_total: Decimal,
    condicao: CondicaoPagamentoDTO,
) -> list[ParcelaCalculadaDTO]:
    """
    RN-GER-03: Divide `valor_total` em 1..N parcelas usando aritmética Decimal exata,
    alocando eventual centavo residual na 1ª parcela (soma(parcelas) == valor_total).
    """
    total_quantizado = Decimal(str(valor_total)).quantize(Decimal("0.01"))
    if total_quantizado <= Decimal("0.00"):
        raise RegraNegocioError("O valor total para parcelamento deve ser maior que zero.")

    n = condicao.total_parcelas
    valor_base = (total_quantizado / Decimal(n)).quantize(
        Decimal("0.01"), rounding=ROUND_DOWN
    )
    if valor_base <= Decimal("0.00"):
        raise RegraNegocioError(
            "O valor total é insuficiente para o número de parcelas informado "
            "(cada parcela deve ser de ao menos R$ 0,01)."
        )

    residuo = total_quantizado - (valor_base * Decimal(n))

    if condicao.vencimentos_personalizados is not None:
        datas = list(condicao.vencimentos_personalizados)
    else:
        datas = [
            condicao.primeiro_vencimento + timedelta(days=condicao.intervalo_dias * idx)
            for idx in range(n)
        ]

    parcelas: list[ParcelaCalculadaDTO] = []
    for idx in range(n):
        valor_parcela = valor_base + residuo if idx == 0 else valor_base
        parcelas.append(
            ParcelaCalculadaDTO(
                numero_parcela=idx + 1,
                total_parcelas=n,
                valor_original=valor_parcela,
                data_vencimento=datas[idx],
            )
        )
    return parcelas


def projetar_lancamento_visao(lanc: LancamentoFinanceiro) -> LancamentoFinanceiroVisaoDTO:
    origem_cod: Optional[str] = None
    if lanc.compra is not None:
        origem_cod = lanc.compra.codigo
    elif lanc.venda is not None:
        origem_cod = lanc.venda.codigo
    elif lanc.ordem_servico is not None:
        origem_cod = lanc.ordem_servico.codigo

    return LancamentoFinanceiroVisaoDTO(
        id=lanc.id,
        categoria_nome=lanc.categoria_financeira.nome if lanc.categoria_financeira else "—",
        tipo=lanc.tipo,
        origem=lanc.origem,
        origem_codigo=origem_cod,
        descricao=lanc.descricao,
        numero_parcela=lanc.numero_parcela,
        total_parcelas=lanc.total_parcelas,
        valor_original=lanc.valor_original,
        valor_pago=lanc.valor_pago,
        data_competencia=lanc.data_competencia,
        data_vencimento=lanc.data_vencimento,
        data_pagamento=lanc.data_pagamento,
        forma_pagamento=lanc.forma_pagamento,
        status=lanc.status,
        esta_atrasado=lanc.esta_atrasado,
        observacoes=lanc.observacoes,
    )


class FinanceiroService:
    """
    Motor financeiro base da Fase 3 (geração de parcelas de Contas a Pagar e estorno sincronizado).
    Será expandido na Fase 4 (Vendas), Fase 5 (OS) e Fase 6 (Baixas, Despesas Manuais e Fluxo de Caixa).
    """

    def __init__(self, repo: Optional[FinanceiroRepository] = None) -> None:
        self.repo = repo or FinanceiroRepository()

    def prever_parcelas(
        self, valor_total: Decimal, condicao: CondicaoPagamentoDTO
    ) -> list[ParcelaCalculadaDTO]:
        return calcular_parcelas_exatas(valor_total, condicao)

    def gerar_contas_pagar_compra_na_sessao(
        self,
        session: Session,
        *,
        usuario_id: uuid.UUID,
        compra_id: uuid.UUID,
        codigo_compra: str,
        fornecedor_nome: str,
        valor_total: Decimal,
        data_competencia: date,
        condicao: CondicaoPagamentoDTO,
        observacoes: Optional[str] = None,
    ) -> list[LancamentoFinanceiro]:
        """
        RN-CMP-03 / RN-FIN-01: Gera 1..N títulos PENDENTE de DESPESA vinculados a compra_id.
        """
        categoria = self.repo.obter_ou_criar_categoria_padrao(
            session,
            nome=CAT_COMPRA_PADRAO,
            tipo=TipoFinanceiro.DESPESA,
        )
        parcelas_calc = calcular_parcelas_exatas(valor_total, condicao)
        forma_str = (
            condicao.forma_pagamento.value if condicao.forma_pagamento is not None else None
        )

        lancamentos: list[LancamentoFinanceiro] = []
        for p in parcelas_calc:
            sufixo_parc = (
                f"Parcela {p.numero_parcela}/{p.total_parcelas}"
                if p.total_parcelas > 1
                else "Parcela única"
            )
            descricao = f"Compra {codigo_compra} ({fornecedor_nome}) — {sufixo_parc}"[:200]
            lancamentos.append(
                LancamentoFinanceiro(
                    categoria_financeira_id=categoria.id,
                    tipo=TipoFinanceiro.DESPESA.value,
                    origem=OrigemFinanceiro.COMPRA.value,
                    descricao=descricao,
                    numero_parcela=p.numero_parcela,
                    total_parcelas=p.total_parcelas,
                    valor_original=p.valor_original,
                    valor_pago=None,
                    data_competencia=data_competencia,
                    data_vencimento=p.data_vencimento,
                    data_pagamento=None,
                    forma_pagamento=forma_str,
                    status=StatusFinanceiro.PENDENTE.value,
                    compra_id=compra_id,
                    usuario_id=usuario_id,
                    observacoes=observacoes,
                )
            )
        return self.repo.salvar_lancamentos(session, lancamentos)

    def estornar_lancamentos_compra_na_sessao(
        self,
        session: Session,
        *,
        usuario_id: uuid.UUID,
        compra_id: uuid.UUID,
        codigo_compra: str,
        motivo: str,
        data_estorno: Optional[date] = None,
    ) -> list[LancamentoFinanceiro]:
        """
        RN-CMP-04 / RN-FIN-05 / RN-GER-01 (Opção A aprovada):
        - Marca parcelas PENDENTE como CANCELADO.
        - Caso haja parcelas já liquidadas (PAGO), preserva o histórico original intacto
          e gera um lançamento compensatório de recomposição de caixa (RECEITA, origem COMPRA, PAGO).
        """
        hoje = data_estorno or date.today()
        existentes = self.repo.listar_por_compra(
            session, compra_id, para_atualizacao=True
        )
        soma_ja_paga = Decimal("0.00")
        forma_referencia = FormaPagamento.TRANSFERENCIA.value

        nota_estorno = f"Cancelado por estorno da compra {codigo_compra}: {motivo}"

        for lanc in existentes:
            if lanc.status == StatusFinanceiro.PENDENTE.value:
                lanc.status = StatusFinanceiro.CANCELADO.value
                lanc.observacoes = (
                    f"{lanc.observacoes} | {nota_estorno}"
                    if lanc.observacoes
                    else nota_estorno
                )
            elif (
                lanc.status == StatusFinanceiro.PAGO.value
                and lanc.tipo == TipoFinanceiro.DESPESA.value
                and lanc.valor_pago is not None
            ):
                soma_ja_paga += lanc.valor_pago
                if lanc.forma_pagamento:
                    forma_referencia = lanc.forma_pagamento

        session.flush()

        if soma_ja_paga > Decimal("0.00"):
            cat_estorno = self.repo.obter_ou_criar_categoria_padrao(
                session,
                nome=CAT_OUTRAS_RECEITAS,
                tipo=TipoFinanceiro.RECEITA,
            )
            compensatorio = LancamentoFinanceiro(
                categoria_financeira_id=cat_estorno.id,
                tipo=TipoFinanceiro.RECEITA.value,
                origem=OrigemFinanceiro.COMPRA.value,
                descricao=f"Estorno financeiro Compra {codigo_compra}"[:200],
                numero_parcela=1,
                total_parcelas=1,
                valor_original=soma_ja_paga.quantize(Decimal("0.01")),
                valor_pago=soma_ja_paga.quantize(Decimal("0.01")),
                data_competencia=hoje,
                data_vencimento=hoje,
                data_pagamento=hoje,
                forma_pagamento=forma_referencia,
                status=StatusFinanceiro.PAGO.value,
                compra_id=compra_id,
                usuario_id=usuario_id,
                baixado_por_id=usuario_id,
                observacoes=f"Recomposição automática de valores pagos ({codigo_compra}): {motivo}",
            )
            self.repo.salvar_lancamento(session, compensatorio)
            existentes.append(compensatorio)

        return existentes

    def gerar_contas_receber_venda_na_sessao(
        self,
        session: Session,
        *,
        usuario_id: uuid.UUID,
        venda_id: uuid.UUID,
        codigo_venda: str,
        cliente_nome: str,
        valor_total: Decimal,
        data_competencia: date,
        condicao: CondicaoPagamentoDTO,
        observacoes: Optional[str] = None,
    ) -> list[LancamentoFinanceiro]:
        """
        RN-VEN-04 / RN-FIN-01:
        - Pagamentos à vista (Dinheiro, PIX, Cartão de Débito): gera título RECEITA já PAGO na data atual.
        - Pagamentos a prazo (Cartão de Crédito, Boleto, Crediário): gera 1..N parcelas PENDENTE exatas.
        """
        if condicao.forma_pagamento is None:
            raise RegraNegocioError(
                "A forma de pagamento é obrigatória para gerar os títulos da venda."
            )

        categoria = self.repo.obter_ou_criar_categoria_padrao(
            session,
            nome=CAT_VENDA_PADRAO,
            tipo=TipoFinanceiro.RECEITA,
        )
        forma_str = condicao.forma_pagamento.value
        total_quantizado = Decimal(str(valor_total)).quantize(Decimal("0.01"))

        if eh_pagamento_a_vista(condicao.forma_pagamento):
            if condicao.total_parcelas != 1:
                raise RegraNegocioError(
                    "Pagamentos à vista exigem parcela única (1x)."
                )
            descricao = f"Venda {codigo_venda} ({cliente_nome}) — À vista"[:200]
            lanc_vista = LancamentoFinanceiro(
                categoria_financeira_id=categoria.id,
                tipo=TipoFinanceiro.RECEITA.value,
                origem=OrigemFinanceiro.VENDA.value,
                descricao=descricao,
                numero_parcela=1,
                total_parcelas=1,
                valor_original=total_quantizado,
                valor_pago=total_quantizado,
                data_competencia=data_competencia,
                data_vencimento=data_competencia,
                data_pagamento=data_competencia,
                forma_pagamento=forma_str,
                status=StatusFinanceiro.PAGO.value,
                venda_id=venda_id,
                usuario_id=usuario_id,
                baixado_por_id=usuario_id,
                observacoes=observacoes,
            )
            return [self.repo.salvar_lancamento(session, lanc_vista)]

        parcelas_calc = calcular_parcelas_exatas(total_quantizado, condicao)
        lancamentos: list[LancamentoFinanceiro] = []
        for p in parcelas_calc:
            sufixo_parc = (
                f"Parcela {p.numero_parcela}/{p.total_parcelas}"
                if p.total_parcelas > 1
                else "Parcela única"
            )
            descricao = f"Venda {codigo_venda} ({cliente_nome}) — {sufixo_parc}"[:200]
            lancamentos.append(
                LancamentoFinanceiro(
                    categoria_financeira_id=categoria.id,
                    tipo=TipoFinanceiro.RECEITA.value,
                    origem=OrigemFinanceiro.VENDA.value,
                    descricao=descricao,
                    numero_parcela=p.numero_parcela,
                    total_parcelas=p.total_parcelas,
                    valor_original=p.valor_original,
                    valor_pago=None,
                    data_competencia=data_competencia,
                    data_vencimento=p.data_vencimento,
                    data_pagamento=None,
                    forma_pagamento=forma_str,
                    status=StatusFinanceiro.PENDENTE.value,
                    venda_id=venda_id,
                    usuario_id=usuario_id,
                    baixado_por_id=None,
                    observacoes=observacoes,
                )
            )
        return self.repo.salvar_lancamentos(session, lancamentos)

    def estornar_lancamentos_venda_na_sessao(
        self,
        session: Session,
        *,
        usuario_id: uuid.UUID,
        venda_id: uuid.UUID,
        codigo_venda: str,
        motivo: str,
        data_estorno: Optional[date] = None,
    ) -> list[LancamentoFinanceiro]:
        """
        RN-VEN-05 / RN-FIN-05 / RN-GER-01:
        - Marca parcelas PENDENTE como CANCELADO.
        - Caso haja parcelas já liquidadas (PAGO, ex.: venda à vista ou parcela recebida),
          preserva o registro original intacto e gera lançamento compensatório de saída de caixa
          (DESPESA, origem VENDA, PAGO).
        """
        hoje = data_estorno or date.today()
        existentes = self.repo.listar_por_venda(
            session, venda_id, para_atualizacao=True
        )
        soma_ja_recebida = Decimal("0.00")
        forma_referencia = FormaPagamento.PIX.value

        nota_estorno = f"Cancelado por estorno da venda {codigo_venda}: {motivo}"

        for lanc in existentes:
            if lanc.status == StatusFinanceiro.PENDENTE.value:
                lanc.status = StatusFinanceiro.CANCELADO.value
                lanc.observacoes = (
                    f"{lanc.observacoes} | {nota_estorno}"
                    if lanc.observacoes
                    else nota_estorno
                )
            elif (
                lanc.status == StatusFinanceiro.PAGO.value
                and lanc.tipo == TipoFinanceiro.RECEITA.value
                and lanc.valor_pago is not None
            ):
                soma_ja_recebida += lanc.valor_pago
                if lanc.forma_pagamento:
                    forma_referencia = lanc.forma_pagamento

        session.flush()

        if soma_ja_recebida > Decimal("0.00"):
            cat_estorno = self.repo.obter_ou_criar_categoria_padrao(
                session,
                nome=CAT_OUTRAS_DESPESAS,
                tipo=TipoFinanceiro.DESPESA,
            )
            compensatorio = LancamentoFinanceiro(
                categoria_financeira_id=cat_estorno.id,
                tipo=TipoFinanceiro.DESPESA.value,
                origem=OrigemFinanceiro.VENDA.value,
                descricao=f"Estorno financeiro Venda {codigo_venda}"[:200],
                numero_parcela=1,
                total_parcelas=1,
                valor_original=soma_ja_recebida.quantize(Decimal("0.01")),
                valor_pago=soma_ja_recebida.quantize(Decimal("0.01")),
                data_competencia=hoje,
                data_vencimento=hoje,
                data_pagamento=hoje,
                forma_pagamento=forma_referencia,
                status=StatusFinanceiro.PAGO.value,
                venda_id=venda_id,
                usuario_id=usuario_id,
                baixado_por_id=usuario_id,
                observacoes=f"Devolução automática de valores recebidos ({codigo_venda}): {motivo}",
            )
            self.repo.salvar_lancamento(session, compensatorio)
            existentes.append(compensatorio)

        return existentes
