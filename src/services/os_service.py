from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional

from sqlalchemy.orm import Session

from src.config.database import transacao_atomica
from src.models.base import PerfilUsuario, StatusOS, TipoItem, utc_now
from src.models.cadastros import BicicletaCliente, Cliente, Produto, Servico, Usuario
from src.models.oficina import (
    OSHistoricoStatus,
    OSPeca,
    OSServico,
    OrdemServico,
)
from src.repositories.catalogo_repository import ProdutoRepository, ServicoRepository
from src.repositories.cliente_repository import BicicletaRepository, ClienteRepository
from src.repositories.estoque_repository import EstoqueRepository
from src.repositories.financeiro_repository import FinanceiroRepository
from src.repositories.os_repository import OrdemServicoRepository
from src.repositories.usuario_repository import UsuarioRepository
from src.schemas.comum import ResultadoPaginado
from src.schemas.oficina import (
    AberturaOSDTO,
    AtualizarDiagnosticoOSDTO,
    CancelamentoOSDTO,
    EntregaOSDTO,
    FORMAS_PAGAMENTO_OS_VALIDAS,
    ItemPecaOSWriteDTO,
    ItemServicoOSWriteDTO,
    OSHistoricoVisaoDTO,
    OSPecaVisaoDTO,
    OSServicoVisaoDTO,
    OrdemServicoDetalheDTO,
    OrdemServicoVisaoDTO,
    ResumoOficinaDTO,
    TransicaoStatusOSDTO,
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
from src.services.venda_service import (
    LIMITE_DESCONTO_ATENDENTE,
    LIMITE_DESCONTO_GESTAO,
)

STATUS_EDITAVEIS_BANCADA = frozenset(
    {
        StatusOS.ABERTA.value,
        StatusOS.AGUARDANDO_APROVACAO.value,
        StatusOS.EM_MANUTENCAO.value,
    }
)

PERFIS_MECANICOS_VALIDOS = frozenset(
    {
        PerfilUsuario.MECANICO.value,
        PerfilUsuario.GERENTE.value,
        PerfilUsuario.ADMIN.value,
    }
)


class OrdemServicoService:
    """
    Módulo Operacional — Oficina Especializada / Ordens de Serviço (RN-OFI-01 a RN-OFI-06).
    Coordena recepção, diagnóstico, consumo de peças em bancada (estoque_baixado),
    rastreamento de SLA em os_historico_status e fechamento financeiro integrado.
    """

    def __init__(
        self,
        os_repo: Optional[OrdemServicoRepository] = None,
        cliente_repo: Optional[ClienteRepository] = None,
        bike_repo: Optional[BicicletaRepository] = None,
        produto_repo: Optional[ProdutoRepository] = None,
        servico_repo: Optional[ServicoRepository] = None,
        usuario_repo: Optional[UsuarioRepository] = None,
        estoque_repo: Optional[EstoqueRepository] = None,
        financeiro_repo: Optional[FinanceiroRepository] = None,
        estoque_service: Optional[EstoqueService] = None,
        financeiro_service: Optional[FinanceiroService] = None,
    ) -> None:
        self.os_repo = os_repo or OrdemServicoRepository()
        self.cliente_repo = cliente_repo or ClienteRepository()
        self.bike_repo = bike_repo or BicicletaRepository()
        self.produto_repo = produto_repo or ProdutoRepository()
        self.servico_repo = servico_repo or ServicoRepository()
        self.usuario_repo = usuario_repo or UsuarioRepository()
        self.estoque_repo = estoque_repo or EstoqueRepository()
        self.financeiro_repo = financeiro_repo or FinanceiroRepository()
        self.estoque_service = estoque_service or EstoqueService(repo=self.estoque_repo)
        self.financeiro_service = financeiro_service or FinanceiroService(
            repo=self.financeiro_repo
        )

    # -------------------------------------------------------------------------
    # CONSULTAS, LISTAGENS E DETALHAMENTO COM SIGILO DE CUSTO (RN-AUTH-02)
    # -------------------------------------------------------------------------

    def obter_resumo(
        self,
        session: Session,
        ator: Usuario,
        *,
        referencia_hoje: Optional[date] = None,
    ) -> ResumoOficinaDTO:
        self._autorizar_acesso_oficina(session, ator)
        fila, manut, prontas, entregues_mes, rec_mes = (
            self.os_repo.obter_resumo_oficina(session, referencia_hoje=referencia_hoje)
        )
        return ResumoOficinaDTO(
            aguardando_fila=fila,
            em_manutencao=manut,
            prontas_retirada=prontas,
            entregues_mes=entregues_mes,
            receita_entregues_mes=rec_mes,
        )

    def listar_mecanicos_elegiveis(
        self, session: Session, ator: Usuario
    ) -> list[Usuario]:
        self._autorizar_acesso_oficina(session, ator)
        return self.usuario_repo.listar_mecanicos_ativos(session)

    def listar_os_paginado(
        self,
        session: Session,
        ator: Usuario,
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
    ) -> ResultadoPaginado[OrdemServicoVisaoDTO]:
        _ator_db, ator_rbac = self._autorizar_acesso_oficina(session, ator)
        pode_ver_custo = tem_permissao(ator_rbac, AcaoPermissao.VER_PRECO_CUSTO)

        if data_inicial and data_final and data_inicial > data_final:
            raise RegraNegocioError(
                "A data inicial do filtro não pode ser posterior à data final."
            )

        pag = self.os_repo.listar_paginado(
            session,
            busca=busca,
            status=status,
            apenas_ativas_bancada=apenas_ativas_bancada,
            mecanico_id=mecanico_id,
            cliente_id=cliente_id,
            data_inicial=data_inicial,
            data_final=data_final,
            pagina=pagina,
            tamanho_pagina=tamanho_pagina,
        )
        dtos = [self._projetar_os_resumo(os_obj, pode_ver_custo) for os_obj in pag.itens]
        return ResultadoPaginado(
            itens=dtos,
            total=pag.total,
            pagina=pag.pagina,
            tamanho_pagina=pag.tamanho_pagina,
        )

    def detalhar_os(
        self, session: Session, ator: Usuario, os_id: uuid.UUID
    ) -> OrdemServicoDetalheDTO:
        _ator_db, ator_rbac = self._autorizar_acesso_oficina(session, ator)
        pode_ver_custo = tem_permissao(ator_rbac, AcaoPermissao.VER_PRECO_CUSTO)

        os_obj = self.os_repo.buscar_por_id(session, os_id)
        if os_obj is None:
            raise EntidadeNaoEncontradaError("Ordem de Serviço não encontrada.")

        lancamentos = self.financeiro_repo.listar_por_os(session, os_obj.id)
        return self._projetar_os_detalhe(os_obj, lancamentos, pode_ver_custo)

    # -------------------------------------------------------------------------
    # RECEPÇÃO E EXECUÇÃO EM BANCADA (DIAGNÓSTICO, SERVIÇOS E PEÇAS)
    # -------------------------------------------------------------------------

    def abrir_os(
        self, session: Session, ator: Usuario, dados: AberturaOSDTO
    ) -> OrdemServico:
        """
        RN-OFI-01 / RN-OFI-02 / RN-OFI-06:
        Recepção exclusiva de Balcão/Gestão (ABRIR_E_ENTREGAR_OS).
        Valida Cliente ativo + Bicicleta ativa pertencente ao cliente + Mecânico responsável.
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.ABRIR_E_ENTREGAR_OS)

            cliente = self._validar_cliente_ativo(session, dados.cliente_id)
            bicicleta = self._validar_bicicleta_do_cliente(
                session, dados.bicicleta_id, cliente.id
            )
            mecanico = self._validar_mecanico_ativo(session, dados.mecanico_id)

            agora = utc_now()
            codigo = self.os_repo.gerar_proximo_codigo(session, agora.year)

            nova_os = OrdemServico(
                codigo=codigo,
                cliente_id=cliente.id,
                bicicleta_id=bicicleta.id,
                mecanico_id=mecanico.id,
                aberto_por_id=ator_db.id,
                status=StatusOS.ABERTA.value,
                problema_relatado=dados.problema_relatado,
                previsao_entrega=dados.previsao_entrega,
                observacoes=dados.observacoes,
                valor_servicos=Decimal("0.00"),
                valor_pecas=Decimal("0.00"),
                desconto=Decimal("0.00"),
                valor_total=Decimal("0.00"),
                numero_parcelas=1,
            )
            self.os_repo.salvar(session, nova_os)
            self._gravar_historico_status(
                session,
                os_obj=nova_os,
                status_anterior=None,
                status_novo=StatusOS.ABERTA.value,
                ator_db=ator_db,
                observacao="Recepção e abertura da Ordem de Serviço",
            )
            return self._recarregar_os(session, nova_os.id)

    def atualizar_dados_tecnicos(
        self,
        session: Session,
        ator: Usuario,
        os_id: uuid.UUID,
        dados: AtualizarDiagnosticoOSDTO,
    ) -> OrdemServico:
        """Atualiza diagnóstico técnico, observações, previsão de entrega ou mecânico na bancada."""
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.EXECUTAR_OS_BANCADA)

            os_obj = self._obter_os_bloqueada_editavel(session, os_id)

            if dados.mecanico_id is not None and dados.mecanico_id != os_obj.mecanico_id:
                mecanico = self._validar_mecanico_ativo(session, dados.mecanico_id)
                os_obj.mecanico_id = mecanico.id
                os_obj.mecanico = mecanico

            os_obj.diagnostico_tecnico = dados.diagnostico_tecnico
            os_obj.observacoes = dados.observacoes
            os_obj.previsao_entrega = dados.previsao_entrega
            self.os_repo.salvar(session, os_obj)
            return self._recarregar_os(session, os_obj.id)

    def adicionar_servico(
        self,
        session: Session,
        ator: Usuario,
        os_id: uuid.UUID,
        dados: ItemServicoOSWriteDTO,
    ) -> OrdemServico:
        """Vincula serviço de mão de obra (preço base do catálogo) à OS em andamento."""
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.EXECUTAR_OS_BANCADA)

            os_obj = self._obter_os_bloqueada_editavel(session, os_id)
            servico = self._validar_servico_ativo(session, dados.servico_id)

            preco_unit = servico.preco_base.quantize(Decimal("0.01"))
            existente = next(
                (
                    s
                    for s in os_obj.servicos
                    if s.servico_id == servico.id and (s.observacao or None) == dados.observacao
                ),
                None,
            )
            if existente is not None:
                nova_qtd = existente.quantidade + dados.quantidade
                existente.quantidade = nova_qtd
                existente.preco_unitario = preco_unit
                existente.subtotal = (Decimal(nova_qtd) * preco_unit).quantize(
                    Decimal("0.01")
                )
            else:
                sub = (Decimal(dados.quantidade) * preco_unit).quantize(Decimal("0.01"))
                os_obj.servicos.append(
                    OSServico(
                        servico_id=servico.id,
                        quantidade=dados.quantidade,
                        preco_unitario=preco_unit,
                        subtotal=sub,
                        observacao=dados.observacao,
                    )
                )

            self._recalcular_totais_os(os_obj)
            self.os_repo.salvar(session, os_obj)
            return self._recarregar_os(session, os_obj.id)

    def remover_servico(
        self,
        session: Session,
        ator: Usuario,
        os_id: uuid.UUID,
        os_servico_id: uuid.UUID,
    ) -> OrdemServico:
        with transacao_atomica(session):
            _ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.EXECUTAR_OS_BANCADA)

            os_obj = self._obter_os_bloqueada_editavel(session, os_id)
            alvo = next((s for s in os_obj.servicos if s.id == os_servico_id), None)
            if alvo is None:
                raise EntidadeNaoEncontradaError("Serviço vinculado não encontrado nesta OS.")

            os_obj.servicos.remove(alvo)
            self._recalcular_totais_os(os_obj)
            self.os_repo.salvar(session, os_obj)
            return self._recarregar_os(session, os_obj.id)

    def adicionar_peca(
        self,
        session: Session,
        ator: Usuario,
        os_id: uuid.UUID,
        dados: ItemPecaOSWriteDTO,
    ) -> OrdemServico:
        """
        RN-OFI-03 / RN-CAD-04:
        - Em ABERTA ou AGUARDANDO_APROVACAO: adiciona como orçamento (estoque_baixado = FALSE).
        - Em EM_MANUTENCAO: valida saldo e já realiza a baixa imediata (SAIDA_OS + estoque_baixado = TRUE).
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.EXECUTAR_OS_BANCADA)

            os_obj = self._obter_os_bloqueada_editavel(session, os_id)
            produto = self._validar_produto_revenda_ativo(session, dados.produto_id)
            preco_unit = produto.preco_venda.quantize(Decimal("0.01"))

            if os_obj.status == StatusOS.EM_MANUTENCAO.value:
                custos = self.estoque_service.aplicar_saida_os_na_sessao(
                    session,
                    usuario_id=ator_db.id,
                    ordem_servico_id=os_obj.id,
                    codigo_os=os_obj.codigo,
                    itens=[(produto.id, dados.quantidade)],
                )
                sub = (Decimal(dados.quantidade) * preco_unit).quantize(Decimal("0.01"))
                os_obj.pecas.append(
                    OSPeca(
                        produto_id=produto.id,
                        quantidade=dados.quantidade,
                        preco_unitario=preco_unit,
                        custo_unitario_momento=custos[produto.id],
                        subtotal=sub,
                        estoque_baixado=True,
                    )
                )
            else:
                existente = next(
                    (
                        p
                        for p in os_obj.pecas
                        if p.produto_id == produto.id and not p.estoque_baixado
                    ),
                    None,
                )
                if existente is not None:
                    nova_qtd = existente.quantidade + dados.quantidade
                    existente.quantidade = nova_qtd
                    existente.preco_unitario = preco_unit
                    existente.subtotal = (Decimal(nova_qtd) * preco_unit).quantize(
                        Decimal("0.01")
                    )
                else:
                    sub = (Decimal(dados.quantidade) * preco_unit).quantize(
                        Decimal("0.01")
                    )
                    os_obj.pecas.append(
                        OSPeca(
                            produto_id=produto.id,
                            quantidade=dados.quantidade,
                            preco_unitario=preco_unit,
                            custo_unitario_momento=Decimal("0.00"),
                            subtotal=sub,
                            estoque_baixado=False,
                        )
                    )

            self._recalcular_totais_os(os_obj)
            self.os_repo.salvar(session, os_obj)
            return self._recarregar_os(session, os_obj.id)

    def remover_peca(
        self,
        session: Session,
        ator: Usuario,
        os_id: uuid.UUID,
        os_peca_id: uuid.UUID,
        *,
        motivo: Optional[str] = None,
    ) -> OrdemServico:
        """
        Remove peça da OS. Caso a peça já tenha sido baixada em EM_MANUTENCAO,
        devolve a quantidade ao estoque registrando ESTORNO_OS no livro-razão.
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.EXECUTAR_OS_BANCADA)

            os_obj = self._obter_os_bloqueada_editavel(session, os_id)
            alvo = next((p for p in os_obj.pecas if p.id == os_peca_id), None)
            if alvo is None:
                raise EntidadeNaoEncontradaError("Peça vinculada não encontrada nesta OS.")

            if alvo.estoque_baixado:
                motivo_estorno = (
                    motivo.strip()
                    if motivo and motivo.strip()
                    else "Peça retirada da OS durante manutenção em bancada"
                )
                self.estoque_service.estornar_saida_os_na_sessao(
                    session,
                    usuario_id=ator_db.id,
                    ordem_servico_id=os_obj.id,
                    codigo_os=os_obj.codigo,
                    motivo=motivo_estorno,
                    itens=[
                        (
                            alvo.produto_id,
                            alvo.quantidade,
                            alvo.custo_unitario_momento,
                        )
                    ],
                )

            os_obj.pecas.remove(alvo)
            self._recalcular_totais_os(os_obj)
            self.os_repo.salvar(session, os_obj)
            return self._recarregar_os(session, os_obj.id)

    # -------------------------------------------------------------------------
    # TRANSIÇÕES DA MÁQUINA DE ESTADOS E FECHAMENTO (RN-OFI-01 a RN-OFI-06)
    # -------------------------------------------------------------------------

    def enviar_para_aprovacao(
        self,
        session: Session,
        ator: Usuario,
        os_id: uuid.UUID,
        dados: Optional[TransicaoStatusOSDTO] = None,
    ) -> OrdemServico:
        """Transição ABERTA -> AGUARDANDO_APROVACAO após diagnóstico e composição do orçamento."""
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.EXECUTAR_OS_BANCADA)

            os_obj = self._obter_os_bloqueada_obrigatoria(session, os_id)
            if os_obj.status != StatusOS.ABERTA.value:
                raise RegraNegocioError(
                    f"Apenas OS em status 'ABERTA' podem avançar para aprovação (status atual: '{os_obj.status}')."
                )
            if not os_obj.servicos and not os_obj.pecas:
                raise RegraNegocioError(
                    "Inclua ao menos um serviço ou peça no orçamento antes de enviar para aprovação do cliente."
                )

            anterior = os_obj.status
            os_obj.status = StatusOS.AGUARDANDO_APROVACAO.value
            self.os_repo.salvar(session, os_obj)
            self._gravar_historico_status(
                session,
                os_obj=os_obj,
                status_anterior=anterior,
                status_novo=StatusOS.AGUARDANDO_APROVACAO.value,
                ator_db=ator_db,
                observacao=(
                    dados.observacao
                    if dados and dados.observacao
                    else "Orçamento técnico concluído; aguardando aprovação do cliente"
                ),
            )
            return self._recarregar_os(session, os_obj.id)

    def aprovar_e_iniciar_manutencao(
        self,
        session: Session,
        ator: Usuario,
        os_id: uuid.UUID,
        dados: Optional[TransicaoStatusOSDTO] = None,
    ) -> OrdemServico:
        """
        RN-OFI-03: Transição AGUARDANDO_APROVACAO -> EM_MANUTENCAO.
        Valida e baixa imediatamente todas as peças orçadas ainda pendentes (SAIDA_OS).
        Pode ser acionada pelo Balcão (após retorno do cliente) ou pela Bancada/Gestão.
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            self._exigir_balcao_ou_bancada(ator_rbac)

            os_obj = self._obter_os_bloqueada_obrigatoria(session, os_id)
            if os_obj.status != StatusOS.AGUARDANDO_APROVACAO.value:
                raise RegraNegocioError(
                    f"Apenas OS em 'AGUARDANDO_APROVACAO' podem iniciar manutenção (status atual: '{os_obj.status}')."
                )

            pecas_pendentes = [p for p in os_obj.pecas if not p.estoque_baixado]
            if pecas_pendentes:
                itens_baixa = [(p.produto_id, p.quantidade) for p in pecas_pendentes]
                custos = self.estoque_service.aplicar_saida_os_na_sessao(
                    session,
                    usuario_id=ator_db.id,
                    ordem_servico_id=os_obj.id,
                    codigo_os=os_obj.codigo,
                    itens=itens_baixa,
                )
                for p in pecas_pendentes:
                    p.custo_unitario_momento = custos[p.produto_id]
                    p.estoque_baixado = True

            agora = utc_now()
            anterior = os_obj.status
            os_obj.status = StatusOS.EM_MANUTENCAO.value
            os_obj.aprovada_em = agora
            os_obj.iniciada_manutencao_em = agora
            self.os_repo.salvar(session, os_obj)

            self._gravar_historico_status(
                session,
                os_obj=os_obj,
                status_anterior=anterior,
                status_novo=StatusOS.EM_MANUTENCAO.value,
                ator_db=ator_db,
                observacao=(
                    dados.observacao
                    if dados and dados.observacao
                    else "Orçamento aprovado pelo cliente; manutenção iniciada"
                ),
            )
            return self._recarregar_os(session, os_obj.id)

    def concluir_manutencao(
        self,
        session: Session,
        ator: Usuario,
        os_id: uuid.UUID,
        dados: Optional[TransicaoStatusOSDTO] = None,
    ) -> OrdemServico:
        """
        RN-OFI-04: Transição EM_MANUTENCAO -> PRONTA.
        Restrita à Bancada/Gestão (EXECUTAR_OS_BANCADA) e exige ao menos 1 serviço vinculado.
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.EXECUTAR_OS_BANCADA)

            os_obj = self._obter_os_bloqueada_obrigatoria(session, os_id)
            if os_obj.status != StatusOS.EM_MANUTENCAO.value:
                raise RegraNegocioError(
                    f"Apenas OS em 'EM_MANUTENCAO' podem ser marcadas como prontas (status atual: '{os_obj.status}')."
                )
            if not os_obj.servicos:
                raise RegraNegocioError(
                    "A Ordem de Serviço deve possuir ao menos 1 serviço de mão de obra "
                    "registrado para avançar ao status PRONTA (RN-OFI-04)."
                )

            agora = utc_now()
            anterior = os_obj.status
            self._recalcular_totais_os(os_obj)
            os_obj.status = StatusOS.PRONTA.value
            os_obj.pronta_em = agora
            self.os_repo.salvar(session, os_obj)

            self._gravar_historico_status(
                session,
                os_obj=os_obj,
                status_anterior=anterior,
                status_novo=StatusOS.PRONTA.value,
                ator_db=ator_db,
                observacao=(
                    dados.observacao
                    if dados and dados.observacao
                    else "Serviço técnico finalizado na bancada; pronta para retirada"
                ),
            )
            return self._recarregar_os(session, os_obj.id)

    def entregar_e_faturar_os(
        self,
        session: Session,
        ator: Usuario,
        os_id: uuid.UUID,
        dados: EntregaOSDTO,
    ) -> OrdemServico:
        """
        RN-OFI-05: Transição PRONTA -> ENTREGUE.
        Estritamente vedada ao MECANICO (exige ABRIR_E_ENTREGAR_OS).
        Consolida totais/desconto, gera Contas a Receber (origem OS) e libera comprovante PDF.
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
            exigir_permissao(ator_rbac, AcaoPermissao.ABRIR_E_ENTREGAR_OS)

            os_obj = self._obter_os_bloqueada_obrigatoria(session, os_id)
            if os_obj.status != StatusOS.PRONTA.value:
                raise RegraNegocioError(
                    f"Apenas OS em status 'PRONTA' podem ser entregues e faturadas (status atual: '{os_obj.status}')."
                )

            forma = dados.condicao_pagamento.forma_pagamento
            if forma is None or forma not in FORMAS_PAGAMENTO_OS_VALIDAS:
                raise RegraNegocioError("Forma de pagamento inválida para faturamento da OS.")

            self._recalcular_totais_os(os_obj, desconto_override=dados.desconto)
            subtotal_bruto = (os_obj.valor_servicos + os_obj.valor_pecas).quantize(
                Decimal("0.01")
            )
            valor_total = self._validar_desconto_entrega(
                subtotal_bruto=subtotal_bruto,
                desconto=os_obj.desconto,
                ator_rbac=ator_rbac,
            )

            agora = utc_now()
            anterior = os_obj.status
            os_obj.valor_total = valor_total
            os_obj.forma_pagamento = forma.value
            os_obj.numero_parcelas = dados.condicao_pagamento.total_parcelas
            os_obj.entregue_por_id = ator_db.id
            os_obj.entregue_por = ator_db
            os_obj.entregue_em = agora
            os_obj.status = StatusOS.ENTREGUE.value
            self.os_repo.salvar(session, os_obj)

            nome_cliente = os_obj.cliente.nome if os_obj.cliente else "Cliente Oficina"
            self.financeiro_service.gerar_contas_receber_os_na_sessao(
                session,
                usuario_id=ator_db.id,
                ordem_servico_id=os_obj.id,
                codigo_os=os_obj.codigo,
                cliente_nome=nome_cliente,
                valor_total=os_obj.valor_total,
                data_competencia=agora.date(),
                condicao=dados.condicao_pagamento,
                observacoes=dados.observacoes_financeiras,
            )

            self._gravar_historico_status(
                session,
                os_obj=os_obj,
                status_anterior=anterior,
                status_novo=StatusOS.ENTREGUE.value,
                ator_db=ator_db,
                observacao=f"Bicicleta entregue e faturada ({forma.value} em {os_obj.numero_parcelas}x)",
            )
            return self._recarregar_os(session, os_obj.id)

    def cancelar_ou_estornar_os(
        self,
        session: Session,
        ator: Usuario,
        os_id: uuid.UUID,
        dados: CancelamentoOSDTO,
    ) -> OrdemServico:
        """
        - Em ABERTA ou AGUARDANDO_APROVACAO: cancela orçamento sem impacto em estoque/financeiro.
        - Em EM_MANUTENCAO, PRONTA ou ENTREGUE: exige ESTORNAR_OPERACAO (GERENTE/ADMIN),
          estorna exclusivamente peças com estoque_baixado=TRUE (ESTORNO_OS) e, se ENTREGUE,
          estorna os títulos financeiros vinculados.
        """
        with transacao_atomica(session):
            ator_db, ator_rbac = resolver_ator_autorizado(session, ator)

            os_obj = self._obter_os_bloqueada_obrigatoria(session, os_id)
            if os_obj.status == StatusOS.CANCELADA.value:
                raise RegraNegocioError("Esta Ordem de Serviço já está cancelada.")

            anterior = os_obj.status

            if anterior in (
                StatusOS.ABERTA.value,
                StatusOS.AGUARDANDO_APROVACAO.value,
            ):
                self._exigir_balcao_ou_bancada(ator_rbac)
            else:
                exigir_permissao(ator_rbac, AcaoPermissao.ESTORNAR_OPERACAO)

                pecas_baixadas = [p for p in os_obj.pecas if p.estoque_baixado]
                if pecas_baixadas:
                    itens_estorno = [
                        (p.produto_id, p.quantidade, p.custo_unitario_momento)
                        for p in pecas_baixadas
                    ]
                    self.estoque_service.estornar_saida_os_na_sessao(
                        session,
                        usuario_id=ator_db.id,
                        ordem_servico_id=os_obj.id,
                        codigo_os=os_obj.codigo,
                        motivo=dados.motivo,
                        itens=itens_estorno,
                    )
                    for p in pecas_baixadas:
                        p.estoque_baixado = False

                if anterior == StatusOS.ENTREGUE.value:
                    self.financeiro_service.estornar_lancamentos_os_na_sessao(
                        session,
                        usuario_id=ator_db.id,
                        ordem_servico_id=os_obj.id,
                        codigo_os=os_obj.codigo,
                        motivo=dados.motivo,
                    )

            os_obj.status = StatusOS.CANCELADA.value
            os_obj.cancelada_em = utc_now()
            os_obj.motivo_cancelamento = dados.motivo
            self.os_repo.salvar(session, os_obj)

            self._gravar_historico_status(
                session,
                os_obj=os_obj,
                status_anterior=anterior,
                status_novo=StatusOS.CANCELADA.value,
                ator_db=ator_db,
                observacao=f"Cancelamento / Estorno: {dados.motivo}",
            )
            return self._recarregar_os(session, os_obj.id)

    # -------------------------------------------------------------------------
    # AUXILIARES PRIVADOS E PROJEÇÕES
    # -------------------------------------------------------------------------

    def _autorizar_acesso_oficina(
        self, session: Session, ator: Usuario
    ) -> tuple[Usuario, Usuario]:
        ator_db, ator_rbac = resolver_ator_autorizado(session, ator)
        if not pode_acessar_modulo(ator_rbac, ModuloSistema.OFICINA):
            raise PermissaoNegadaError("Sem permissão para acessar o módulo da Oficina.")
        return ator_db, ator_rbac

    @staticmethod
    def _exigir_balcao_ou_bancada(ator_rbac: Usuario) -> None:
        if not (
            tem_permissao(ator_rbac, AcaoPermissao.ABRIR_E_ENTREGAR_OS)
            or tem_permissao(ator_rbac, AcaoPermissao.EXECUTAR_OS_BANCADA)
        ):
            raise PermissaoNegadaError(
                "Perfil atual sem permissão para operar esta etapa da Ordem de Serviço."
            )

    def _obter_os_bloqueada_obrigatoria(
        self, session: Session, os_id: uuid.UUID
    ) -> OrdemServico:
        os_obj = self.os_repo.buscar_por_id(session, os_id, para_atualizacao=True)
        if os_obj is None:
            raise EntidadeNaoEncontradaError("Ordem de Serviço não encontrada.")
        return os_obj

    def _obter_os_bloqueada_editavel(
        self, session: Session, os_id: uuid.UUID
    ) -> OrdemServico:
        os_obj = self._obter_os_bloqueada_obrigatoria(session, os_id)
        if os_obj.status not in STATUS_EDITAVEIS_BANCADA:
            raise RegraNegocioError(
                f"Não é permitido alterar diagnóstico, peças ou serviços de uma OS em status '{os_obj.status}'."
            )
        return os_obj

    def _validar_cliente_ativo(
        self, session: Session, cliente_id: uuid.UUID
    ) -> Cliente:
        cliente = self.cliente_repo.buscar_por_id(session, cliente_id)
        if cliente is None:
            raise EntidadeNaoEncontradaError("Cliente não encontrado.")
        if not cliente.ativo:
            raise RegraNegocioError(
                f"O cliente '{cliente.nome}' está inativo e não pode abrir nova Ordem de Serviço."
            )
        return cliente

    def _validar_bicicleta_do_cliente(
        self,
        session: Session,
        bicicleta_id: uuid.UUID,
        cliente_id: uuid.UUID,
    ) -> BicicletaCliente:
        bike = self.bike_repo.buscar_por_id(session, bicicleta_id)
        if bike is None:
            raise EntidadeNaoEncontradaError("Bicicleta não encontrada.")
        if bike.cliente_id != cliente_id:
            raise RegraNegocioError(
                "A bicicleta selecionada não pertence ao cliente informado (RN-OFI-02)."
            )
        if not bike.ativo:
            raise RegraNegocioError(
                f"A bicicleta '{bike.marca} {bike.modelo}' está inativa e não pode receber nova OS."
            )
        return bike

    def _validar_mecanico_ativo(
        self, session: Session, mecanico_id: uuid.UUID
    ) -> Usuario:
        mecanico = self.usuario_repo.buscar_por_id(session, mecanico_id)
        if mecanico is None:
            raise EntidadeNaoEncontradaError("Mecânico responsável não encontrado.")
        if not mecanico.ativo:
            raise RegraNegocioError(
                f"O colaborador '{mecanico.nome}' está inativo e não pode assumir novas OS."
            )
        if mecanico.perfil not in PERFIS_MECANICOS_VALIDOS:
            raise RegraNegocioError(
                f"O colaborador '{mecanico.nome}' ({mecanico.perfil}) não atua na bancada técnica."
            )
        return mecanico

    def _validar_servico_ativo(
        self, session: Session, servico_id: uuid.UUID
    ) -> Servico:
        srv = self.servico_repo.buscar_por_id(session, servico_id)
        if srv is None:
            raise EntidadeNaoEncontradaError("Serviço não encontrado no catálogo.")
        if not srv.ativo:
            raise RegraNegocioError(
                f"O serviço '{srv.codigo} — {srv.nome}' está inativo."
            )
        return srv

    def _validar_produto_revenda_ativo(
        self, session: Session, produto_id: uuid.UUID
    ) -> Produto:
        prod = self.produto_repo.buscar_por_id(session, produto_id)
        if prod is None:
            raise EntidadeNaoEncontradaError("Peça não encontrada no catálogo.")
        if not prod.ativo:
            raise RegraNegocioError(
                f"A peça '{prod.sku} — {prod.nome}' está inativa."
            )
        if prod.tipo_item != TipoItem.REVENDA.value:
            raise RegraNegocioError(
                f"O item '{prod.sku} — {prod.nome}' é classificado como INSUMO_OFICINA. "
                "Insumos de bancada não entram em os_pecas; utilize a requisição de insumo no Estoque (RN-CAD-04 / RN-EST-05)."
            )
        if prod.preco_venda is None or prod.preco_venda <= Decimal("0.00"):
            raise RegraNegocioError(
                f"A peça '{prod.sku} — {prod.nome}' não possui preço de venda válido."
            )
        return prod

    @staticmethod
    def _recalcular_totais_os(
        os_obj: OrdemServico, *, desconto_override: Optional[Decimal] = None
    ) -> None:
        val_srv = sum(
            (s.subtotal for s in os_obj.servicos), Decimal("0.00")
        ).quantize(Decimal("0.01"))
        val_pec = sum(
            (p.subtotal for p in os_obj.pecas), Decimal("0.00")
        ).quantize(Decimal("0.01"))
        desc = (
            desconto_override.quantize(Decimal("0.01"))
            if desconto_override is not None
            else os_obj.desconto.quantize(Decimal("0.01"))
        )
        bruto = (val_srv + val_pec).quantize(Decimal("0.01"))
        if desc > bruto:
            desc = Decimal("0.00") if desconto_override is None else desc
        os_obj.valor_servicos = val_srv
        os_obj.valor_pecas = val_pec
        os_obj.desconto = desc
        os_obj.valor_total = max(Decimal("0.00"), (bruto - desc).quantize(Decimal("0.01")))

    @staticmethod
    def _validar_desconto_entrega(
        *,
        subtotal_bruto: Decimal,
        desconto: Decimal,
        ator_rbac: Usuario,
    ) -> Decimal:
        if subtotal_bruto <= Decimal("0.00"):
            raise RegraNegocioError(
                "A Ordem de Serviço não possui valor positivo para faturamento."
            )
        if desconto < Decimal("0.00"):
            raise RegraNegocioError("O desconto não pode ser negativo.")

        valor_total = (subtotal_bruto - desconto).quantize(Decimal("0.01"))
        if valor_total <= Decimal("0.00"):
            raise RegraNegocioError(
                "O valor total final da Ordem de Serviço deve ser maior que zero."
            )

        if desconto > (subtotal_bruto * LIMITE_DESCONTO_GESTAO):
            raise RegraNegocioError(
                "Desconto acima do teto máximo permitido de 30% sobre o total da OS."
            )

        if desconto > (subtotal_bruto * LIMITE_DESCONTO_ATENDENTE) and not tem_permissao(
            ator_rbac, AcaoPermissao.DESCONTO_ESPECIAL
        ):
            raise PermissaoNegadaError(
                "Descontos acima de 10% no fechamento da OS exigem alçada de GERENTE ou ADMIN."
            )

        return valor_total

    def _gravar_historico_status(
        self,
        session: Session,
        *,
        os_obj: OrdemServico,
        status_anterior: Optional[str],
        status_novo: str,
        ator_db: Usuario,
        observacao: Optional[str] = None,
    ) -> OSHistoricoStatus:
        hist = OSHistoricoStatus(
            ordem_servico_id=os_obj.id,
            status_anterior=status_anterior,
            status_novo=status_novo,
            usuario_id=ator_db.id,
            observacao=observacao,
        )
        hist.usuario = ator_db
        os_obj.historico_status.append(hist)
        return self.os_repo.registrar_historico(session, hist)

    def _recarregar_os(self, session: Session, os_id: uuid.UUID) -> OrdemServico:
        recarregada = self.os_repo.buscar_por_id(session, os_id)
        if recarregada is None:
            raise EntidadeNaoEncontradaError("Ordem de Serviço não encontrada.")
        return recarregada

    @staticmethod
    def _descrever_bicicleta(bike: Optional[BicicletaCliente]) -> str:
        if bike is None:
            return "—"
        detalhes = [d for d in (bike.aro, bike.cor) if d]
        sufixo = f" ({' · '.join(detalhes)})" if detalhes else ""
        return f"{bike.marca} {bike.modelo}{sufixo}"

    @classmethod
    def _projetar_os_resumo(
        cls, os_obj: OrdemServico, pode_ver_custo: bool
    ) -> OrdemServicoVisaoDTO:
        bruto = (os_obj.valor_servicos + os_obj.valor_pecas).quantize(Decimal("0.01"))
        if bruto > Decimal("0.00"):
            perc_desc = (
                (os_obj.desconto / bruto) * Decimal("100")
            ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        else:
            perc_desc = Decimal("0.00")

        tempo_est_total = sum(
            (
                (s.servico.tempo_estimado_min or 0) * s.quantidade
                for s in os_obj.servicos
                if s.servico is not None
            ),
            0,
        )

        custo_pecas: Optional[Decimal] = None
        margem_os: Optional[Decimal] = None
        ja_teve_baixa_ou_entrega = (
            os_obj.iniciada_manutencao_em is not None
            or os_obj.entregue_em is not None
        )
        if pode_ver_custo and ja_teve_baixa_ou_entrega:
            custo_pecas = sum(
                (
                    Decimal(p.quantidade) * p.custo_unitario_momento
                    for p in os_obj.pecas
                ),
                Decimal("0.00"),
            ).quantize(Decimal("0.01"))
            margem_os = (os_obj.valor_total - custo_pecas).quantize(Decimal("0.01"))

        return OrdemServicoVisaoDTO(
            id=os_obj.id,
            codigo=os_obj.codigo,
            cliente_id=os_obj.cliente_id,
            cliente_nome=os_obj.cliente.nome if os_obj.cliente else "—",
            cliente_documento=os_obj.cliente.cpf_cnpj if os_obj.cliente else None,
            bicicleta_id=os_obj.bicicleta_id,
            bicicleta_descricao=cls._descrever_bicicleta(os_obj.bicicleta),
            mecanico_id=os_obj.mecanico_id,
            mecanico_nome=os_obj.mecanico.nome if os_obj.mecanico else "—",
            aberto_por_nome=os_obj.aberto_por.nome if os_obj.aberto_por else "—",
            entregue_por_nome=(
                os_obj.entregue_por.nome if os_obj.entregue_por is not None else None
            ),
            status=os_obj.status,
            problema_relatado=os_obj.problema_relatado,
            diagnostico_tecnico=os_obj.diagnostico_tecnico,
            observacoes=os_obj.observacoes,
            valor_servicos=os_obj.valor_servicos,
            valor_pecas=os_obj.valor_pecas,
            subtotal_bruto=bruto,
            desconto=os_obj.desconto,
            percentual_desconto=perc_desc,
            valor_total=os_obj.valor_total,
            forma_pagamento=os_obj.forma_pagamento,
            numero_parcelas=os_obj.numero_parcelas,
            qtd_servicos=sum(s.quantidade for s in os_obj.servicos),
            qtd_pecas=sum(p.quantidade for p in os_obj.pecas),
            tempo_estimado_total_min=tempo_est_total,
            previsao_entrega=os_obj.previsao_entrega,
            criado_em=os_obj.criado_em,
            aprovada_em=os_obj.aprovada_em,
            iniciada_manutencao_em=os_obj.iniciada_manutencao_em,
            pronta_em=os_obj.pronta_em,
            entregue_em=os_obj.entregue_em,
            cancelada_em=os_obj.cancelada_em,
            motivo_cancelamento=os_obj.motivo_cancelamento,
            custo_pecas_congelado=custo_pecas,
            margem_bruta_os=margem_os,
        )

    def _projetar_os_detalhe(
        self, os_obj: OrdemServico, lancamentos: list, pode_ver_custo: bool
    ) -> OrdemServicoDetalheDTO:
        resumo = self._projetar_os_resumo(os_obj, pode_ver_custo)
        ja_teve_baixa = os_obj.iniciada_manutencao_em is not None

        servicos_dto = [
            OSServicoVisaoDTO(
                id=s.id,
                servico_id=s.servico_id,
                servico_codigo=s.servico.codigo if s.servico else "—",
                servico_nome=s.servico.nome if s.servico else "—",
                tempo_estimado_min=(
                    s.servico.tempo_estimado_min if s.servico else None
                ),
                quantidade=s.quantidade,
                preco_unitario=s.preco_unitario,
                subtotal=s.subtotal,
                observacao=s.observacao,
            )
            for s in os_obj.servicos
        ]

        pecas_dto = [
            OSPecaVisaoDTO(
                id=p.id,
                produto_id=p.produto_id,
                produto_sku=p.produto.sku if p.produto else "—",
                produto_nome=p.produto.nome if p.produto else "—",
                produto_unidade=p.produto.unidade if p.produto else "UN",
                estoque_atual_produto=p.produto.estoque_atual if p.produto else 0,
                quantidade=p.quantidade,
                preco_unitario=p.preco_unitario,
                subtotal=p.subtotal,
                estoque_baixado=p.estoque_baixado,
                custo_unitario_momento=(
                    p.custo_unitario_momento
                    if (pode_ver_custo and (p.estoque_baixado or ja_teve_baixa))
                    else None
                ),
            )
            for p in os_obj.pecas
        ]

        historico_dto = [
            OSHistoricoVisaoDTO(
                id=h.id,
                status_anterior=h.status_anterior,
                status_novo=h.status_novo,
                usuario_nome=h.usuario.nome if h.usuario else "—",
                observacao=h.observacao,
                criado_em=h.criado_em,
            )
            for h in os_obj.historico_status
        ]

        parcelas_dto = [projetar_lancamento_visao(l) for l in lancamentos]
        bike = os_obj.bicicleta
        cli = os_obj.cliente

        return OrdemServicoDetalheDTO(
            **resumo.model_dump(),
            cliente_telefone=cli.telefone if cli else None,
            cliente_email=cli.email if cli else None,
            bicicleta_aro=bike.aro if bike else None,
            bicicleta_cor=bike.cor if bike else None,
            bicicleta_numero_serie=bike.numero_serie if bike else None,
            servicos=servicos_dto,
            pecas=pecas_dto,
            historico=historico_dto,
            parcelas=parcelas_dto,
        )
