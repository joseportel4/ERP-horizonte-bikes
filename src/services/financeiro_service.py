from __future__ import annotations

import uuid
from datetime import date, timedelta
from decimal import Decimal, ROUND_DOWN
from typing import Optional

from sqlalchemy.orm import Session

from src.config.database import transacao_atomica
from src.models.base import (
    FormaPagamento,
    OrigemFinanceiro,
    StatusFinanceiro,
    TipoFinanceiro,
    hoje_referencia,
)
from src.models.cadastros import Usuario
from src.models.financeiro import CategoriaFinanceira, LancamentoFinanceiro
from src.repositories.financeiro_repository import (
    CAT_COMPRA_PADRAO,
    CAT_OS_PADRAO,
    CAT_OUTRAS_DESPESAS,
    CAT_OUTRAS_RECEITAS,
    CAT_VENDA_PADRAO,
    FinanceiroRepository,
)
from src.schemas.comum import ResultadoPaginado
from src.schemas.financeiro import (
    CancelamentoLancamentoManualDTO,
    CategoriaFinanceiraWriteDTO,
    CondicaoPagamentoDTO,
    FluxoCaixaConsolidadoDTO,
    LancamentoFinanceiroVisaoDTO,
    LancamentoManualWriteDTO,
    LinhaOrigemFluxoDTO,
    LinhaTemporalFluxoDTO,
    LiquidacaoTituloDTO,
    ParcelaCalculadaDTO,
    ResumoFinanceiroPainelDTO,
)
from src.schemas.vendas import eh_pagamento_a_vista
from src.services.exceptions import (
    EntidadeNaoEncontradaError,
    PermissaoNegadaError,
    RegraNegocioError,
)
from src.services.rbac import (
    AcaoPermissao,
    ModuloSistema,
    exigir_permissao,
    pode_acessar_modulo,
    resolver_ator_autorizado,
)

CATEGORIAS_SISTEMA_PROTEGIDAS: frozenset[str] = frozenset(
    {
        CAT_COMPRA_PADRAO.lower(),
        CAT_VENDA_PADRAO.lower(),
        CAT_OS_PADRAO.lower(),
        CAT_OUTRAS_RECEITAS.lower(),
        CAT_OUTRAS_DESPESAS.lower(),
    }
)

ORDEM_ORIGENS_RELATORIO: tuple[str, ...] = (
    OrigemFinanceiro.VENDA.value,
    OrigemFinanceiro.OS.value,
    OrigemFinanceiro.COMPRA.value,
    OrigemFinanceiro.MANUAL.value,
)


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


def projetar_lancamento_visao(
    lanc: LancamentoFinanceiro,
    *,
    referencia_hoje: Optional[date] = None,
) -> LancamentoFinanceiroVisaoDTO:
    hoje = referencia_hoje or date.today()
    origem_cod: Optional[str] = None
    if lanc.compra is not None:
        origem_cod = lanc.compra.codigo
    elif lanc.venda is not None:
        origem_cod = lanc.venda.codigo
    elif lanc.ordem_servico is not None:
        origem_cod = lanc.ordem_servico.codigo

    dif_liq: Optional[Decimal] = None
    if (
        lanc.status == StatusFinanceiro.PAGO.value
        and lanc.valor_pago is not None
    ):
        dif_liq = (lanc.valor_pago - lanc.valor_original).quantize(Decimal("0.01"))

    atrasado = (
        lanc.status == StatusFinanceiro.PENDENTE.value
        and lanc.data_vencimento < hoje
    )

    return LancamentoFinanceiroVisaoDTO(
        id=lanc.id,
        categoria_financeira_id=lanc.categoria_financeira_id,
        categoria_nome=lanc.categoria_financeira.nome if lanc.categoria_financeira else "—",
        tipo=lanc.tipo,
        origem=lanc.origem,
        origem_codigo=origem_cod,
        descricao=lanc.descricao,
        numero_parcela=lanc.numero_parcela,
        total_parcelas=lanc.total_parcelas,
        valor_original=lanc.valor_original,
        valor_pago=lanc.valor_pago,
        diferenca_liquidacao=dif_liq,
        data_competencia=lanc.data_competencia,
        data_vencimento=lanc.data_vencimento,
        data_pagamento=lanc.data_pagamento,
        forma_pagamento=lanc.forma_pagamento,
        status=lanc.status,
        esta_atrasado=atrasado,
        observacoes=lanc.observacoes,
        usuario_nome=lanc.usuario.nome if lanc.usuario is not None else None,
        baixado_por_nome=(
            lanc.baixado_por.nome if lanc.baixado_por is not None else None
        ),
        criado_em=lanc.criado_em,
    )


class FinanceiroService:
    """
    Módulo Financeiro Completo (RN-FIN-01 a RN-FIN-05, RN-GER-01 a RN-GER-03).
    Consolida Contas a Pagar, Contas a Receber, Lançamentos Avulsos, Liquidação de Títulos
    e Fluxo de Caixa (Realizado vs. Projetado).
    """

    def __init__(self, repo: Optional[FinanceiroRepository] = None) -> None:
        self.repo = repo or FinanceiroRepository()

    def prever_parcelas(
        self, valor_total: Decimal, condicao: CondicaoPagamentoDTO
    ) -> list[ParcelaCalculadaDTO]:
        return calcular_parcelas_exatas(valor_total, condicao)

    # -------------------------------------------------------------------------
    # PLANO DE CONTAS (CATEGORIAS FINANCEIRAS)
    # -------------------------------------------------------------------------

    def listar_categorias(
        self,
        session: Session,
        ator: Usuario,
        *,
        tipo: Optional[str] = None,
        apenas_ativas: bool = True,
    ) -> list[CategoriaFinanceira]:
        with transacao_atomica(session):
            self._autorizar_acesso_financeiro(session, ator)
            self.repo.garantir_plano_contas_padrao(session)
            return self.repo.listar_categorias(
                session, tipo=tipo, apenas_ativas=apenas_ativas
            )

    def criar_categoria(
        self,
        session: Session,
        ator: Usuario,
        dados: CategoriaFinanceiraWriteDTO,
    ) -> CategoriaFinanceira:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_FINANCEIRO)

            if self.repo.buscar_categoria_por_nome(session, dados.nome) is not None:
                raise RegraNegocioError(
                    f"Já existe uma categoria financeira com o nome '{dados.nome}'."
                )

            nova = CategoriaFinanceira(
                nome=dados.nome,
                tipo=dados.tipo.value,
                ativo=True,
            )
            return self.repo.salvar_categoria(session, nova)

    def atualizar_categoria(
        self,
        session: Session,
        ator: Usuario,
        categoria_id: uuid.UUID,
        dados: CategoriaFinanceiraWriteDTO,
    ) -> CategoriaFinanceira:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_FINANCEIRO)

            cat = self._obter_categoria_obrigatoria(session, categoria_id)
            if cat.nome.lower() in CATEGORIAS_SISTEMA_PROTEGIDAS:
                raise RegraNegocioError(
                    f"A categoria padrão de sistema '{cat.nome}' não pode ser renomeada."
                )
            if cat.tipo != dados.tipo.value:
                raise RegraNegocioError(
                    "Não é permitido alterar a natureza (RECEITA/DESPESA) de uma categoria existente."
                )

            existente = self.repo.buscar_categoria_por_nome(session, dados.nome)
            if existente is not None and existente.id != cat.id:
                raise RegraNegocioError(
                    f"Já existe outra categoria financeira com o nome '{dados.nome}'."
                )

            cat.nome = dados.nome
            return self.repo.salvar_categoria(session, cat)

    def alterar_status_categoria(
        self,
        session: Session,
        ator: Usuario,
        categoria_id: uuid.UUID,
        ativo: bool,
    ) -> CategoriaFinanceira:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_FINANCEIRO)

            cat = self._obter_categoria_obrigatoria(session, categoria_id)
            if not ativo and cat.nome.lower() in CATEGORIAS_SISTEMA_PROTEGIDAS:
                raise RegraNegocioError(
                    f"A categoria padrão '{cat.nome}' é utilizada nas integrações automáticas e não pode ser inativada."
                )

            cat.ativo = ativo
            return self.repo.salvar_categoria(session, cat)

    # -------------------------------------------------------------------------
    # CONSULTAS EXECUTIVAS, LISTAGEM PAGINADA E FLUXO DE CAIXA
    # -------------------------------------------------------------------------

    def obter_resumo_painel(
        self,
        session: Session,
        ator: Usuario,
        *,
        referencia_hoje: Optional[date] = None,
    ) -> ResumoFinanceiroPainelDTO:
        self._autorizar_acesso_financeiro(session, ator)
        dados = self.repo.obter_resumo_painel(
            session, referencia_hoje=referencia_hoje
        )
        return ResumoFinanceiroPainelDTO(**dados)

    def listar_lancamentos_paginado(
        self,
        session: Session,
        ator: Usuario,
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
    ) -> ResultadoPaginado[LancamentoFinanceiroVisaoDTO]:
        self._autorizar_acesso_financeiro(session, ator)

        if data_inicial and data_final and data_inicial > data_final:
            raise RegraNegocioError(
                "A data inicial do filtro não pode ser posterior à data final."
            )

        pag = self.repo.listar_lancamentos_paginado(
            session,
            tipo=tipo,
            status=status,
            apenas_vencidos=apenas_vencidos,
            origem=origem,
            categoria_id=categoria_id,
            busca=busca,
            campo_data=campo_data,
            data_inicial=data_inicial,
            data_final=data_final,
            referencia_hoje=referencia_hoje,
            pagina=pagina,
            tamanho_pagina=tamanho_pagina,
        )
        dtos = [
            projetar_lancamento_visao(l, referencia_hoje=referencia_hoje)
            for l in pag.itens
        ]
        return ResultadoPaginado(
            itens=dtos,
            total=pag.total,
            pagina=pag.pagina,
            tamanho_pagina=pag.tamanho_pagina,
        )

    def detalhar_lancamento(
        self,
        session: Session,
        ator: Usuario,
        lancamento_id: uuid.UUID,
        *,
        referencia_hoje: Optional[date] = None,
    ) -> LancamentoFinanceiroVisaoDTO:
        self._autorizar_acesso_financeiro(session, ator)
        lanc = self.repo.buscar_lancamento_por_id(session, lancamento_id)
        if lanc is None:
            raise EntidadeNaoEncontradaError("Título financeiro não encontrado.")
        return projetar_lancamento_visao(lanc, referencia_hoje=referencia_hoje)

    def obter_fluxo_caixa(
        self,
        session: Session,
        ator: Usuario,
        *,
        data_inicial: date,
        data_final: date,
        agrupamento: Optional[str] = None,
    ) -> FluxoCaixaConsolidadoDTO:
        """
        Consolida o Fluxo de Caixa Realizado (regime de caixa por data_pagamento)
        vs. Projetado (títulos PENDENTE por data_vencimento) e concilia por módulo de origem.
        """
        self._autorizar_acesso_financeiro(session, ator)
        if data_inicial > data_final:
            raise RegraNegocioError(
                "A data inicial do Fluxo de Caixa não pode ser posterior à data final."
            )

        modo = agrupamento or (
            "DIARIO" if (data_final - data_inicial).days <= 62 else "MENSAL"
        )
        saldo_ini, realizados, pendentes = self.repo.obter_insumos_fluxo_caixa(
            session, data_inicial=data_inicial, data_final=data_final
        )

        # 1. Acumulação por Origem Operacional (VENDA, OS, COMPRA, MANUAL)
        mapa_origem: dict[str, dict[str, Decimal]] = {
            orig: {
                "ent_real": Decimal("0.00"),
                "sai_real": Decimal("0.00"),
                "rec_pend": Decimal("0.00"),
                "pag_pend": Decimal("0.00"),
            }
            for orig in ORDEM_ORIGENS_RELATORIO
        }

        # 2. Acumulação Temporal (DIARIO: YYYY-MM-DD | MENSAL: YYYY-MM)
        buckets: dict[str, dict[str, Decimal]] = {}

        def _chave_e_rotulo(dt: date) -> tuple[str, str]:
            if modo == "MENSAL":
                return dt.strftime("%Y-%m"), dt.strftime("%m/%Y")
            return dt.isoformat(), dt.strftime("%d/%m/%Y")

        rotulos_bucket: dict[str, str] = {}

        def _garantir_bucket(dt: date) -> dict[str, Decimal]:
            ch, rot = _chave_e_rotulo(dt)
            rotulos_bucket[ch] = rot
            if ch not in buckets:
                buckets[ch] = {
                    "ent_real": Decimal("0.00"),
                    "sai_real": Decimal("0.00"),
                    "rec_proj": Decimal("0.00"),
                    "pag_proj": Decimal("0.00"),
                }
            return buckets[ch]

        for dt_pag, orig, tp, soma in realizados:
            cel_orig = mapa_origem.setdefault(
                orig,
                {
                    "ent_real": Decimal("0.00"),
                    "sai_real": Decimal("0.00"),
                    "rec_pend": Decimal("0.00"),
                    "pag_pend": Decimal("0.00"),
                },
            )
            b = _garantir_bucket(dt_pag)
            if tp == TipoFinanceiro.RECEITA.value:
                cel_orig["ent_real"] += soma
                b["ent_real"] += soma
            else:
                cel_orig["sai_real"] += soma
                b["sai_real"] += soma

        for dt_venc, orig, tp, soma in pendentes:
            cel_orig = mapa_origem.setdefault(
                orig,
                {
                    "ent_real": Decimal("0.00"),
                    "sai_real": Decimal("0.00"),
                    "rec_pend": Decimal("0.00"),
                    "pag_pend": Decimal("0.00"),
                },
            )
            b = _garantir_bucket(dt_venc)
            if tp == TipoFinanceiro.RECEITA.value:
                cel_orig["rec_pend"] += soma
                b["rec_proj"] += soma
            else:
                cel_orig["pag_pend"] += soma
                b["pag_proj"] += soma

        linhas_origem: list[LinhaOrigemFluxoDTO] = []
        ent_real_tot = Decimal("0.00")
        sai_real_tot = Decimal("0.00")
        rec_pend_tot = Decimal("0.00")
        pag_pend_tot = Decimal("0.00")

        for orig in ORDEM_ORIGENS_RELATORIO:
            c = mapa_origem[orig]
            ent_r = c["ent_real"].quantize(Decimal("0.01"))
            sai_r = c["sai_real"].quantize(Decimal("0.01"))
            rec_p = c["rec_pend"].quantize(Decimal("0.01"))
            pag_p = c["pag_pend"].quantize(Decimal("0.01"))

            ent_real_tot += ent_r
            sai_real_tot += sai_r
            rec_pend_tot += rec_p
            pag_pend_tot += pag_p

            liq_real = (ent_r - sai_r).quantize(Decimal("0.01"))
            liq_proj = ((ent_r + rec_p) - (sai_r + pag_p)).quantize(Decimal("0.01"))
            linhas_origem.append(
                LinhaOrigemFluxoDTO(
                    origem=orig,
                    entradas_realizadas=ent_r,
                    saidas_realizadas=sai_r,
                    a_receber_pendente=rec_p,
                    a_pagar_pendente=pag_p,
                    saldo_liquido_realizado=liq_real,
                    saldo_liquido_projetado=liq_proj,
                )
            )

        serie: list[LinhaTemporalFluxoDTO] = []
        saldo_corrente = saldo_ini
        for ch in sorted(buckets.keys()):
            b = buckets[ch]
            ent_r = b["ent_real"].quantize(Decimal("0.01"))
            sai_r = b["sai_real"].quantize(Decimal("0.01"))
            rec_p = b["rec_proj"].quantize(Decimal("0.01"))
            pag_p = b["pag_proj"].quantize(Decimal("0.01"))

            liq_r = (ent_r - sai_r).quantize(Decimal("0.01"))
            liq_p = ((ent_r + rec_p) - (sai_r + pag_p)).quantize(Decimal("0.01"))
            saldo_corrente = (saldo_corrente + liq_p).quantize(Decimal("0.01"))

            serie.append(
                LinhaTemporalFluxoDTO(
                    periodo=ch,
                    rotulo=rotulos_bucket[ch],
                    entradas_realizadas=ent_r,
                    saidas_realizadas=sai_r,
                    a_receber_projetado=rec_p,
                    a_pagar_projetado=pag_p,
                    liquido_realizado=liq_r,
                    liquido_projetado=liq_p,
                    saldo_acumulado_projetado=saldo_corrente,
                )
            )

        res_real = (ent_real_tot - sai_real_tot).quantize(Decimal("0.01"))
        saldo_fim_real = (saldo_ini + res_real).quantize(Decimal("0.01"))
        res_proj = (
            (ent_real_tot + rec_pend_tot) - (sai_real_tot + pag_pend_tot)
        ).quantize(Decimal("0.01"))
        saldo_fim_proj = (saldo_ini + res_proj).quantize(Decimal("0.01"))

        return FluxoCaixaConsolidadoDTO(
            data_inicial=data_inicial,
            data_final=data_final,
            agrupamento=modo,
            saldo_inicial_realizado=saldo_ini,
            entradas_realizadas_periodo=ent_real_tot.quantize(Decimal("0.01")),
            saidas_realizadas_periodo=sai_real_tot.quantize(Decimal("0.01")),
            resultado_realizado_periodo=res_real,
            saldo_final_realizado=saldo_fim_real,
            a_receber_periodo=rec_pend_tot.quantize(Decimal("0.01")),
            a_pagar_periodo=pag_pend_tot.quantize(Decimal("0.01")),
            resultado_projetado_periodo=res_proj,
            saldo_final_projetado=saldo_fim_proj,
            por_origem=linhas_origem,
            serie_temporal=serie,
        )

    # -------------------------------------------------------------------------
    # OPERAÇÕES DE TESOURARIA (LANÇAMENTOS MANUAIS, BAIXA E ESTORNO PROTEGIDO)
    # -------------------------------------------------------------------------

    def registrar_lancamento_manual(
        self,
        session: Session,
        ator: Usuario,
        dados: LancamentoManualWriteDTO,
    ) -> list[LancamentoFinanceiro]:
        """
        RN-FIN-02: Registra despesa ou receita operacional avulsa (origem = MANUAL),
        restrita a GERENTE / ADMIN, validando categoria ativa e compatibilidade de tipo.
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_FINANCEIRO)

            categoria = self._obter_categoria_obrigatoria(
                session, dados.categoria_financeira_id
            )
            if not categoria.ativo:
                raise RegraNegocioError(
                    f"A categoria financeira '{categoria.nome}' está inativa."
                )
            if categoria.tipo != dados.tipo.value:
                raise RegraNegocioError(
                    f"Incompatibilidade de plano de contas: a categoria '{categoria.nome}' "
                    f"é do tipo '{categoria.tipo}', mas o lançamento foi informado como '{dados.tipo.value}'."
                )

            forma_str = (
                dados.condicao_pagamento.forma_pagamento.value
                if dados.condicao_pagamento.forma_pagamento is not None
                else None
            )
            total_quantizado = dados.valor_total.quantize(Decimal("0.01"))

            if dados.liquidar_imediatamente:
                dt_pag = dados.data_pagamento or dados.data_competencia
                lanc_imediato = LancamentoFinanceiro(
                    categoria_financeira_id=categoria.id,
                    tipo=dados.tipo.value,
                    origem=OrigemFinanceiro.MANUAL.value,
                    descricao=dados.descricao,
                    numero_parcela=1,
                    total_parcelas=1,
                    valor_original=total_quantizado,
                    valor_pago=total_quantizado,
                    data_competencia=dados.data_competencia,
                    data_vencimento=dados.condicao_pagamento.primeiro_vencimento,
                    data_pagamento=dt_pag,
                    forma_pagamento=forma_str,
                    status=StatusFinanceiro.PAGO.value,
                    usuario_id=ator_db.id,
                    baixado_por_id=ator_db.id,
                    observacoes=dados.observacoes,
                )
                return [self.repo.salvar_lancamento(session, lanc_imediato)]

            parcelas_calc = calcular_parcelas_exatas(
                total_quantizado, dados.condicao_pagamento
            )
            lancamentos: list[LancamentoFinanceiro] = []
            for p in parcelas_calc:
                desc = (
                    f"{dados.descricao} ({p.numero_parcela}/{p.total_parcelas})"[:200]
                    if p.total_parcelas > 1
                    else dados.descricao
                )
                lancamentos.append(
                    LancamentoFinanceiro(
                        categoria_financeira_id=categoria.id,
                        tipo=dados.tipo.value,
                        origem=OrigemFinanceiro.MANUAL.value,
                        descricao=desc,
                        numero_parcela=p.numero_parcela,
                        total_parcelas=p.total_parcelas,
                        valor_original=p.valor_original,
                        valor_pago=None,
                        data_competencia=dados.data_competencia,
                        data_vencimento=p.data_vencimento,
                        data_pagamento=None,
                        forma_pagamento=forma_str,
                        status=StatusFinanceiro.PENDENTE.value,
                        usuario_id=ator_db.id,
                        baixado_por_id=None,
                        observacoes=dados.observacoes,
                    )
                )
            return self.repo.salvar_lancamentos(session, lancamentos)

    def liquidar_titulo(
        self,
        session: Session,
        ator: Usuario,
        lancamento_id: uuid.UUID,
        dados: LiquidacaoTituloDTO,
    ) -> LancamentoFinanceiro:
        """
        RN-FIN-03: Baixa financeira de título PENDENTE -> PAGO,
        preservando valor_original intacto e gravando valor_pago, data_pagamento e baixado_por_id.
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_FINANCEIRO)

            lanc = self.repo.buscar_lancamento_por_id(
                session, lancamento_id, para_atualizacao=True
            )
            if lanc is None:
                raise EntidadeNaoEncontradaError("Título financeiro não encontrado.")

            if lanc.status != StatusFinanceiro.PENDENTE.value:
                raise RegraNegocioError(
                    f"Apenas títulos em status 'PENDENTE' podem ser liquidados (status atual: '{lanc.status}')."
                )

            lanc.valor_pago = dados.valor_pago.quantize(Decimal("0.01"))
            lanc.data_pagamento = dados.data_pagamento
            lanc.forma_pagamento = dados.forma_pagamento.value
            lanc.status = StatusFinanceiro.PAGO.value
            lanc.baixado_por_id = ator_db.id
            lanc.baixado_por = ator_db

            if dados.observacoes:
                lanc.observacoes = (
                    f"{lanc.observacoes} | Baixa: {dados.observacoes}"
                    if lanc.observacoes
                    else f"Baixa: {dados.observacoes}"
                )

            return self.repo.salvar_lancamento(session, lanc)

    def cancelar_ou_estornar_lancamento_manual(
        self,
        session: Session,
        ator: Usuario,
        lancamento_id: uuid.UUID,
        dados: CancelamentoLancamentoManualDTO,
        *,
        data_estorno: Optional[date] = None,
    ) -> LancamentoFinanceiro:
        """
        RN-FIN-05 / RN-GER-01:
        - Bloqueia estritamente cancelamento avulso de títulos gerados por COMPRA, VENDA ou OS.
        - Para títulos MANUAL:
          * Se PENDENTE -> altera status para CANCELADO.
          * Se PAGO -> preserva o título original intacto e gera lançamento compensatório inverso (PAGO).
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.OPERAR_FINANCEIRO)

            lanc = self.repo.buscar_lancamento_por_id(
                session, lancamento_id, para_atualizacao=True
            )
            if lanc is None:
                raise EntidadeNaoEncontradaError("Título financeiro não encontrado.")

            if lanc.origem != OrigemFinanceiro.MANUAL.value:
                raise RegraNegocioError(
                    f"Operação bloqueada (RN-FIN-05): este título pertence à origem '{lanc.origem}'. "
                    "O cancelamento ou estorno deve ser realizado diretamente na operação de origem "
                    "(Compras, Vendas ou Oficina) para manter o Estoque sincronizado."
                )

            if lanc.status == StatusFinanceiro.CANCELADO.value:
                raise RegraNegocioError("Este lançamento manual já está cancelado.")

            if lanc.status == StatusFinanceiro.PENDENTE.value:
                lanc.status = StatusFinanceiro.CANCELADO.value
                nota = f"Cancelado manualmente: {dados.motivo}"
                lanc.observacoes = (
                    f"{lanc.observacoes} | {nota}" if lanc.observacoes else nota
                )
                return self.repo.salvar_lancamento(session, lanc)

            # Título MANUAL já PAGO -> Estorno compensatório preservando histórico (RN-GER-01)
            exigir_permissao(ator_rbac, AcaoPermissao.ESTORNAR_OPERACAO)
            obs_atual = lanc.observacoes or ""
            if "[ESTORNADO]" in obs_atual or "[COMPENSATORIO]" in obs_atual:
                raise RegraNegocioError(
                    "Este lançamento manual já foi estornado ou é um registro compensatório de estorno."
                )

            hoje = data_estorno or hoje_referencia()
            valor_efetivo = (lanc.valor_pago or lanc.valor_original).quantize(
                Decimal("0.01")
            )

            if lanc.tipo == TipoFinanceiro.DESPESA.value:
                novo_tipo = TipoFinanceiro.RECEITA
                nome_cat_comp = CAT_OUTRAS_RECEITAS
            else:
                novo_tipo = TipoFinanceiro.DESPESA
                nome_cat_comp = CAT_OUTRAS_DESPESAS

            cat_comp = self.repo.obter_ou_criar_categoria_padrao(
                session, nome=nome_cat_comp, tipo=novo_tipo
            )

            lanc.observacoes = (
                f"{obs_atual} | [ESTORNADO] {dados.motivo}"
                if obs_atual
                else f"[ESTORNADO] {dados.motivo}"
            )
            self.repo.salvar_lancamento(session, lanc)

            compensatorio = LancamentoFinanceiro(
                categoria_financeira_id=cat_comp.id,
                tipo=novo_tipo.value,
                origem=OrigemFinanceiro.MANUAL.value,
                descricao=f"Estorno manual: {lanc.descricao}"[:200],
                numero_parcela=1,
                total_parcelas=1,
                valor_original=valor_efetivo,
                valor_pago=valor_efetivo,
                data_competencia=hoje,
                data_vencimento=hoje,
                data_pagamento=hoje,
                forma_pagamento=lanc.forma_pagamento or FormaPagamento.PIX.value,
                status=StatusFinanceiro.PAGO.value,
                usuario_id=ator_db.id,
                baixado_por_id=ator_db.id,
                observacoes=f"[COMPENSATORIO] Estorno de '{lanc.descricao}': {dados.motivo}",
            )
            return self.repo.salvar_lancamento(session, compensatorio)

    # -------------------------------------------------------------------------
    # ROTINAS INTERNAS TRANSACIONAIS (ACIONADAS POR COMPRAS, VENDAS E OFICINA)
    # -------------------------------------------------------------------------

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
        RN-CMP-04 / RN-FIN-05 / RN-GER-01:
        - Marca parcelas PENDENTE como CANCELADO.
        - Caso haja parcelas já liquidadas (PAGO), preserva o histórico original intacto
          e gera um lançamento compensatório de recomposição de caixa (RECEITA, origem COMPRA, PAGO).
        """
        hoje = data_estorno or hoje_referencia()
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
        hoje = data_estorno or hoje_referencia()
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

    def gerar_contas_receber_os_na_sessao(
        self,
        session: Session,
        *,
        usuario_id: uuid.UUID,
        ordem_servico_id: uuid.UUID,
        codigo_os: str,
        cliente_nome: str,
        valor_total: Decimal,
        data_competencia: date,
        condicao: CondicaoPagamentoDTO,
        observacoes: Optional[str] = None,
    ) -> list[LancamentoFinanceiro]:
        """
        RN-OFI-05 / RN-FIN-01:
        Gera Contas a Receber (RECEITA, origem OS) no fechamento ENTREGUE:
        - À vista: nasce PAGO na data atual.
        - A prazo: nasce PENDENTE em 1..N parcelas exatas em Decimal.
        """
        if condicao.forma_pagamento is None:
            raise RegraNegocioError(
                "A forma de pagamento é obrigatória para faturar a Ordem de Serviço."
            )

        categoria = self.repo.obter_ou_criar_categoria_padrao(
            session,
            nome=CAT_OS_PADRAO,
            tipo=TipoFinanceiro.RECEITA,
        )
        forma_str = condicao.forma_pagamento.value
        total_quantizado = Decimal(str(valor_total)).quantize(Decimal("0.01"))

        if eh_pagamento_a_vista(condicao.forma_pagamento):
            if condicao.total_parcelas != 1:
                raise RegraNegocioError(
                    "Pagamentos à vista exigem parcela única (1x)."
                )
            descricao = f"OS {codigo_os} ({cliente_nome}) — À vista"[:200]
            lanc_vista = LancamentoFinanceiro(
                categoria_financeira_id=categoria.id,
                tipo=TipoFinanceiro.RECEITA.value,
                origem=OrigemFinanceiro.OS.value,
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
                ordem_servico_id=ordem_servico_id,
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
            descricao = f"OS {codigo_os} ({cliente_nome}) — {sufixo_parc}"[:200]
            lancamentos.append(
                LancamentoFinanceiro(
                    categoria_financeira_id=categoria.id,
                    tipo=TipoFinanceiro.RECEITA.value,
                    origem=OrigemFinanceiro.OS.value,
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
                    ordem_servico_id=ordem_servico_id,
                    usuario_id=usuario_id,
                    baixado_por_id=None,
                    observacoes=observacoes,
                )
            )
        return self.repo.salvar_lancamentos(session, lancamentos)

    def estornar_lancamentos_os_na_sessao(
        self,
        session: Session,
        *,
        usuario_id: uuid.UUID,
        ordem_servico_id: uuid.UUID,
        codigo_os: str,
        motivo: str,
        data_estorno: Optional[date] = None,
    ) -> list[LancamentoFinanceiro]:
        """
        RN-GER-01 / RN-FIN-05:
        Cancela parcelas PENDENTE e gera lançamento compensatório DESPESA (origem OS, PAGO)
        para valores já recebidos, preservando integralmente o histórico original.
        """
        hoje = data_estorno or hoje_referencia()
        existentes = self.repo.listar_por_os(
            session, ordem_servico_id, para_atualizacao=True
        )
        soma_ja_recebida = Decimal("0.00")
        forma_referencia = FormaPagamento.PIX.value

        nota_estorno = f"Cancelado por estorno da OS {codigo_os}: {motivo}"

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
                origem=OrigemFinanceiro.OS.value,
                descricao=f"Estorno financeiro OS {codigo_os}"[:200],
                numero_parcela=1,
                total_parcelas=1,
                valor_original=soma_ja_recebida.quantize(Decimal("0.01")),
                valor_pago=soma_ja_recebida.quantize(Decimal("0.01")),
                data_competencia=hoje,
                data_vencimento=hoje,
                data_pagamento=hoje,
                forma_pagamento=forma_referencia,
                status=StatusFinanceiro.PAGO.value,
                ordem_servico_id=ordem_servico_id,
                usuario_id=usuario_id,
                baixado_por_id=usuario_id,
                observacoes=f"Devolução automática de valores recebidos ({codigo_os}): {motivo}",
            )
            self.repo.salvar_lancamento(session, compensatorio)
            existentes.append(compensatorio)

        return existentes

    # -------------------------------------------------------------------------
    # AUXILIARES PRIVADOS
    # -------------------------------------------------------------------------

    def _autorizar_acesso_financeiro(
        self, session: Session, ator: Usuario
    ) -> tuple[Usuario, Usuario]:
        ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
        if not pode_acessar_modulo(ator_rbac, ModuloSistema.FINANCEIRO):
            raise PermissaoNegadaError("Sem permissão para acessar o módulo Financeiro.")
        return ator_db, ator_rbac

    def _obter_categoria_obrigatoria(
        self, session: Session, categoria_id: uuid.UUID
    ) -> CategoriaFinanceira:
        cat = self.repo.buscar_categoria_por_id(session, categoria_id)
        if cat is None:
            raise EntidadeNaoEncontradaError("Categoria financeira não encontrada.")
        return cat
