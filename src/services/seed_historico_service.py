from __future__ import annotations

import random
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Optional, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.models.base import (
    FormaPagamento,
    OrigemFinanceiro,
    PerfilUsuario,
    StatusFinanceiro,
    TipoFinanceiro,
    TipoItem,
    relogio_simulado,
)
from src.models.cadastros import (
    BicicletaCliente,
    CategoriaProduto,
    Cliente,
    Fornecedor,
    Produto,
    Servico,
    Usuario,
)
from src.models.compras import Compra
from src.models.estoque import MovimentacaoEstoque
from src.models.financeiro import CategoriaFinanceira, LancamentoFinanceiro
from src.models.oficina import OrdemServico
from src.models.vendas import Venda
from src.repositories.financeiro_repository import FinanceiroRepository
from src.schemas.cadastros import (
    BicicletaWriteDTO,
    CategoriaProdutoWriteDTO,
    ClienteWriteDTO,
    FornecedorWriteDTO,
    ProdutoWriteDTO,
    ServicoWriteDTO,
)
from src.schemas.compras import (
    CancelamentoCompraDTO,
    CompraWriteDTO,
    ItemCompraWriteDTO,
    RecebimentoCompraDTO,
)
from src.schemas.estoque import AjusteInventarioWriteDTO, ConsumoOficinaWriteDTO
from src.schemas.financeiro import (
    CondicaoPagamentoDTO,
    LancamentoManualWriteDTO,
    LiquidacaoTituloDTO,
)
from src.schemas.oficina import (
    AberturaOSDTO,
    AtualizarDiagnosticoOSDTO,
    CancelamentoOSDTO,
    EntregaOSDTO,
    ItemPecaOSWriteDTO,
    ItemServicoOSWriteDTO,
    TransicaoStatusOSDTO,
)
from src.schemas.usuario import UsuarioAlterarStatus, UsuarioPreCadastro
from src.schemas.vendas import (
    CancelamentoVendaDTO,
    ConclusaoVendaDTO,
    ItemVendaWriteDTO,
    VendaOrcamentoWriteDTO,
)
from src.services.catalogo_service import CatalogoService
from src.services.cliente_service import ClienteService
from src.services.compra_service import CompraService
from src.services.estoque_service import EstoqueService
from src.services.financeiro_service import FinanceiroService
from src.services.fornecedor_service import FornecedorService
from src.services.os_service import OrdemServicoService
from src.services.usuario_service import UsuarioService
from src.services.venda_service import VendaService

SKU_MARCADOR_CARGA = "BIKE-SNS-29"


@dataclass
class ResultadoSeedHistorico:
    ja_populado: bool
    usuarios_garantidos: int
    clientes: int
    bicicletas: int
    fornecedores: int
    produtos: int
    servicos: int
    compras: int
    vendas: int
    ordens_servico: int
    movimentacoes_estoque: int
    lancamentos_financeiros: int


def _gerar_cpf_valido(base9: str) -> str:
    """Calcula os dois dígitos verificadores reais (Módulo 11) para uma base de 9 dígitos."""
    digitos = [int(c) for c in base9]
    soma1 = sum(d * peso for d, peso in zip(digitos, range(10, 1, -1)))
    r1 = (soma1 * 10) % 11
    dv1 = 0 if r1 == 10 else r1
    digitos.append(dv1)
    soma2 = sum(d * peso for d, peso in zip(digitos, range(11, 1, -1)))
    r2 = (soma2 * 10) % 11
    dv2 = 0 if r2 == 10 else r2
    digitos.append(dv2)
    return "".join(str(d) for d in digitos)


def _gerar_cnpj_valido(base12: str) -> str:
    """Calcula os dois dígitos verificadores reais (Módulo 11) para uma base de 12 dígitos."""
    digitos = [int(c) for c in base12]
    pesos1 = [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    r1 = sum(d * p for d, p in zip(digitos, pesos1)) % 11
    dv1 = 0 if r1 < 2 else 11 - r1
    digitos.append(dv1)
    pesos2 = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
    r2 = sum(d * p for d, p in zip(digitos, pesos2)) % 11
    dv2 = 0 if r2 < 2 else 11 - r2
    digitos.append(dv2)
    return "".join(str(d) for d in digitos)


def _meses_anteriores(ref: date, qtd_meses: int = 6) -> list[tuple[int, int]]:
    """Retorna lista cronológica [(ano, mes), ...] com `qtd_meses` encerrando no mês de `ref`."""
    resultado: list[tuple[int, int]] = []
    ano, mes = ref.year, ref.month
    for _ in range(qtd_meses):
        resultado.append((ano, mes))
        mes -= 1
        if mes == 0:
            mes = 12
            ano -= 1
    resultado.reverse()
    return resultado


def _dia_seguro(ano: int, mes: int, dia: int, limite_max: date) -> date:
    """Garante data válida no mês e estritamente `<= limite_max`."""
    ultimo_dia = (
        date(ano + 1, 1, 1) - timedelta(days=1)
        if mes == 12
        else date(ano, mes + 1, 1) - timedelta(days=1)
    ).day
    d = date(ano, mes, min(max(1, dia), ultimo_dia))
    if d > limite_max:
        return limite_max
    return d


def _dt_utc(d: date, hora: int = 10, minuto: int = 0) -> datetime:
    """Constrói datetime UTC realista (horário comercial BRT = UTC-3 -> +3h em UTC)."""
    return datetime.combine(d, time(hora, minuto), tzinfo=timezone.utc) + timedelta(hours=3)


class SeedHistoricoService:
    """
    Motor determinístico e idempotente de população operacional de 6 meses.
    Executa TODAS as operações transacionais através dos próprios serviços de domínio
    (`CompraService`, `EstoqueService`, `VendaService`, `OrdemServicoService`, `FinanceiroService`),
    assegurando conformidade integral com RN-* e preparação da base para a 1ª e 2ª VA.
    """

    def __init__(self) -> None:
        self.usr_svc = UsuarioService()
        self.cat_svc = CatalogoService()
        self.forn_svc = FornecedorService()
        self.cli_svc = ClienteService()
        self.cmp_svc = CompraService()
        self.est_svc = EstoqueService()
        self.ven_svc = VendaService()
        self.os_svc = OrdemServicoService()
        self.fin_svc = FinanceiroService()
        self.fin_repo = FinanceiroRepository()

    def executar_carga_completa(
        self,
        session: Session,
        *,
        referencia_hoje: Optional[date] = None,
        contas_admin: Optional[Sequence[tuple[str, str]]] = None,
    ) -> ResultadoSeedHistorico:
        hoje = referencia_hoje or date.today()
        rng = random.Random(20262)

        # 1. Sempre garante contas ADMIN informadas e equipe operacional
        equipe, admins_garantidos = self._garantir_equipe_e_admins(
            session, contas_admin=contas_admin
        )

        # 2. Proteção idempotente contra duplicação de carga histórica
        if self._carga_historica_ja_existe(session):
            return self._montar_resultado(
                session, ja_populado=True, usuarios_garantidos=admins_garantidos
            )

        admin = equipe["admin"]
        gerente = equipe["gerente"]
        atd_lucas = equipe["atd_lucas"]
        atd_camila = equipe["atd_camila"]
        mec_rafael = equipe["mec_rafael"]
        mec_diego = equipe["mec_diego"]

        meses = _meses_anteriores(hoje, qtd_meses=6)
        inicio_hist = date(meses[0][0], meses[0][1], 1)

        # 3. Cadastros Base (datados no início do semestre)
        with relogio_simulado(_dt_utc(inicio_hist, 8, 15)):
            cats_prod = self._garantir_categorias_produto(session, gerente)
            servicos = self._garantir_servicos(session, gerente)
            self.fin_repo.garantir_plano_contas_padrao(session)
            session.commit()
            cats_fin = {
                c.nome: c
                for c in self.fin_svc.listar_categorias(
                    session, gerente, apenas_ativas=False
                )
            }
            fornecedores = self._criar_fornecedores(session, gerente)
            produtos = self._criar_produtos_e_insumos(session, gerente, cats_prod)
            clientes, bikes_por_cliente = self._criar_clientes_e_bicicletas(
                session, atd_lucas
            )

        # 4. Execução cronológica mês a mês (M-5 até M0)
        for idx_mes, (ano, mes) in enumerate(meses):
            limite_mes = hoje if idx_mes == len(meses) - 1 else _dia_seguro(ano, mes, 28, hoje)

            # 4.1 Compras e abastecimento de estoque (com variação de custo médio)
            self._simular_compras_mes(
                session,
                idx_mes=idx_mes,
                ano=ano,
                mes=mes,
                limite_mes=limite_mes,
                gerente=gerente,
                fornecedores=fornecedores,
                produtos=produtos,
            )

            # Inativa o 5º fornecedor após a compra inicial do mês 0 (RN-CAD-01)
            if idx_mes == 1 and fornecedores["antigo"].ativo:
                with relogio_simulado(_dt_utc(_dia_seguro(ano, mes, 3, limite_mes), 9, 0)):
                    self.forn_svc.alterar_status_fornecedor(
                        session, gerente, fornecedores["antigo"].id, False
                    )

            # 4.2 Despesas operacionais mensais avulsas (MANUAL)
            self._simular_despesas_mensais(
                session,
                idx_mes=idx_mes,
                ano=ano,
                mes=mes,
                limite_mes=limite_mes,
                hoje=hoje,
                gerente=gerente,
                cats_fin=cats_fin,
                rng=rng,
            )

            # 4.3 Requisições de insumos fechados para bancada (CONSUMO_OFICINA)
            self._simular_consumo_bancada_mes(
                session,
                idx_mes=idx_mes,
                ano=ano,
                mes=mes,
                limite_mes=limite_mes,
                mecanicos=[mec_rafael, mec_diego],
                produtos=produtos,
            )

            # 4.4 Ajustes manuais auditados de inventário (meses ímpares)
            if idx_mes in (1, 3, 5):
                self._simular_ajuste_inventario(
                    session,
                    idx_mes=idx_mes,
                    ano=ano,
                    mes=mes,
                    limite_mes=limite_mes,
                    gerente=gerente,
                    produtos=produtos,
                )

            # 4.5 Vendas de Balcão e Orçamentos
            self._simular_vendas_mes(
                session,
                idx_mes=idx_mes,
                ano=ano,
                mes=mes,
                limite_mes=limite_mes,
                gerente=gerente,
                atendentes=[atd_lucas, atd_camila],
                clientes=clientes,
                produtos=produtos,
                rng=rng,
            )

            # 4.6 Ordens de Serviço da Oficina (com SLA cronológico e segregação de perfis)
            self._simular_os_mes(
                session,
                idx_mes=idx_mes,
                ano=ano,
                mes=mes,
                limite_mes=limite_mes,
                gerente=gerente,
                atendentes=[atd_lucas, atd_camila],
                mecanicos=[mec_rafael, mec_diego],
                clientes=clientes,
                bikes_por_cliente=bikes_por_cliente,
                servicos=servicos,
                produtos=produtos,
                rng=rng,
            )

            # 4.7 Liquidação de parcelas vencidas até o fechamento do mês
            self._liquidar_titulos_vencidos_ate(
                session,
                gerente=gerente,
                data_corte=min(limite_mes, hoje - timedelta(days=1)),
                hoje=hoje,
                deixar_atrasados=(idx_mes == len(meses) - 1),
                rng=rng,
            )

        # 5. Estado operacional vivo "hoje" para demonstração imediata ao vivo na 1ª VA
        self._criar_fila_viva_atual(
            session,
            hoje=hoje,
            admin=admin,
            gerente=gerente,
            atd_lucas=atd_lucas,
            atd_camila=atd_camila,
            mec_rafael=mec_rafael,
            mec_diego=mec_diego,
            fornecedores=fornecedores,
            clientes=clientes,
            bikes_por_cliente=bikes_por_cliente,
            servicos=servicos,
            produtos=produtos,
        )

        # 6. Calibragem final para garantir alertas reais de Estoque Crítico e Sem Saldo
        self._calibrar_alertas_estoque(
            session,
            hoje=hoje,
            gerente=gerente,
            produtos=produtos,
        )

        return self._montar_resultado(
            session, ja_populado=False, usuarios_garantidos=admins_garantidos
        )

    # =========================================================================
    # ETAPA 1 — EQUIPE, ADMINS E VERIFICAÇÃO DE IDEMPOTÊNCIA
    # =========================================================================

    def _carga_historica_ja_existe(self, session: Session) -> bool:
        prod_marcador = session.execute(
            select(Produto.id).where(Produto.sku == SKU_MARCADOR_CARGA)
        ).scalar_one_or_none()
        qtd_compras = session.execute(select(func.count(Compra.id))).scalar_one()
        return prod_marcador is not None and int(qtd_compras) > 0

    def _garantir_equipe_e_admins(
        self,
        session: Session,
        *,
        contas_admin: Optional[Sequence[tuple[str, str]]] = None,
    ) -> tuple[dict[str, Usuario], int]:
        garantidos = 0
        admin_principal: Optional[Usuario] = None

        # Primeiro garante eventuais contas ADMIN explicitamente solicitadas (aluno / professor)
        for nome_adm, email_adm in contas_admin or []:
            email_norm = email_adm.strip().lower()
            if not email_norm:
                continue
            existente = session.execute(
                select(Usuario).where(func.lower(Usuario.email) == email_norm)
            ).scalar_one_or_none()
            if existente is None:
                existente = Usuario(
                    nome=nome_adm.strip() or "Administrador",
                    email=email_norm,
                    perfil=PerfilUsuario.ADMIN.value,
                    ativo=True,
                )
                session.add(existente)
                session.flush()
            else:
                existente.perfil = PerfilUsuario.ADMIN.value
                existente.ativo = True
            garantidos += 1
            if admin_principal is None:
                admin_principal = existente

        # Se ainda não existe nenhum ADMIN ativo, cria o admin operacional padrão
        if admin_principal is None:
            admin_principal = session.execute(
                select(Usuario)
                .where(Usuario.perfil == PerfilUsuario.ADMIN.value, Usuario.ativo.is_(True))
                .order_by(Usuario.criado_em.asc())
            ).scalars().first()

        if admin_principal is None:
            admin_principal = Usuario(
                nome="Diretoria Horizonte Bikes",
                email="admin.horizonte@horizontebikes.local",
                perfil=PerfilUsuario.ADMIN.value,
                ativo=True,
            )
            session.add(admin_principal)
            session.flush()
            garantidos += 1

        session.commit()

        # Garante a equipe padrão dos 4 perfis usando UsuarioService (RBAC real)
        espec_equipe = [
            ("gerente", "Marina Alencar", "gerente@horizontebikes.local", PerfilUsuario.GERENTE, True),
            ("atd_lucas", "Lucas Peixoto", "atendente.lucas@horizontebikes.local", PerfilUsuario.ATENDENTE, True),
            ("atd_camila", "Camila Ferreira", "atendente.camila@horizontebikes.local", PerfilUsuario.ATENDENTE, True),
            ("mec_rafael", "Rafael Monteiro", "mecanico.rafael@horizontebikes.local", PerfilUsuario.MECANICO, True),
            ("mec_diego", "Diego Vasconcelos", "mecanico.diego@horizontebikes.local", PerfilUsuario.MECANICO, True),
            ("ex_colab", "Thiago Nogueira", "ex.atendente@horizontebikes.local", PerfilUsuario.ATENDENTE, False),
        ]

        equipe: dict[str, Usuario] = {"admin": admin_principal}
        for chave, nome, email, perfil, deve_ficar_ativo in espec_equipe:
            existente = session.execute(
                select(Usuario).where(func.lower(Usuario.email) == email.lower())
            ).scalar_one_or_none()
            if existente is None:
                existente = self.usr_svc.pre_cadastrar_colaborador(
                    session,
                    ator=admin_principal,
                    dados=UsuarioPreCadastro(nome=nome, email=email, perfil=perfil),
                )
                if not deve_ficar_ativo:
                    existente = self.usr_svc.alterar_status_ativo(
                        session,
                        ator=admin_principal,
                        dados=UsuarioAlterarStatus(
                            usuario_alvo_id=existente.id, ativo=False
                        ),
                    )
            equipe[chave] = existente

        return equipe, garantidos

    # =========================================================================
    # ETAPA 2 — CADASTROS MESTRES (VIA SERVICES)
    # =========================================================================

    def _garantir_categorias_produto(
        self, session: Session, gerente: Usuario
    ) -> dict[str, CategoriaProduto]:
        existentes = {
            c.nome: c
            for c in self.cat_svc.listar_categorias(session, gerente, apenas_ativas=False)
        }
        padroes = [
            ("Bicicletas", "Bicicletas completas urbanas, MTB, speed e infantis"),
            ("Pneus e Câmaras", "Pneus, câmaras de ar, fitas antifuro e válvulas tubeless"),
            ("Transmissão", "Correntes, cassetes, pedivelas, câmbios dianteiros e traseiros"),
            ("Freios", "Pastilhas, sapatas, discos/rotores, cabos e conduítes"),
            ("Suspensão e Direção", "Garfos, suspensões, caixas de direção e guidões"),
            ("Componentes", "Selins, canotes, pedais, rodas, cubos e movimentos centrais"),
            ("Acessórios", "Capacetes, iluminação, caramanholas, suportes, cadeados e bombas"),
            ("Insumos de Oficina", "Graxas, óleos minerais/DOT, desengraxantes e fluidos de bancada"),
        ]
        for nome, desc in padroes:
            if nome not in existentes:
                existentes[nome] = self.cat_svc.criar_categoria(
                    session, gerente, CategoriaProdutoWriteDTO(nome=nome, descricao=desc)
                )
        return existentes

    def _garantir_servicos(
        self, session: Session, gerente: Usuario
    ) -> dict[str, Servico]:
        existentes = {
            s.codigo: s
            for s in self.cat_svc.listar_servicos_paginado(
                session, gerente, apenas_ativos=False, pagina=1, tamanho_pagina=100
            ).itens
        }
        catalogo = [
            ("SRV-REV-001", "Revisão Simples / Lavagem Técnica", "Lavagem detalhada, desengraxe da relação, lubrificação e regulagem básica.", Decimal("95.00"), 60),
            ("SRV-REV-002", "Revisão Geral Completa", "Desmontagem completa, limpeza química, lubrificação de cubos, direção e movimento central.", Decimal("220.00"), 180),
            ("SRV-FRE-001", "Sangria de Freio Hidráulico (por freio)", "Substituição completa do fluido hidráulico, remoção de bolhas e alinhamento.", Decimal("75.00"), 40),
            ("SRV-FRE-002", "Troca e Regulagem de Pastilhas / Sapatas", "Substituição de pastilhas ou sapatas de freio e ajuste fino de curso.", Decimal("35.00"), 20),
            ("SRV-ROD-001", "Alinhamento / Centragem de Roda", "Ajuste de tensão dos raios no alinhador para correção lateral e radial.", Decimal("50.00"), 35),
            ("SRV-ROD-002", "Conversão / Reposição de Selante Tubeless", "Limpeza interna do pneu, revisão de válvula/fita e aplicação de selante.", Decimal("55.00"), 30),
            ("SRV-TRA-001", "Regulagem Completa de Câmbios", "Ajuste de limites H/L, tensão de cabo e alinhamento de gancheira.", Decimal("45.00"), 25),
            ("SRV-MON-001", "Montagem de Bicicleta na Caixa", "Montagem técnica completa, aperto com torquímetro e revisão de entrega.", Decimal("140.00"), 90),
        ]
        for cod, nome, desc, preco, tempo_min in catalogo:
            if cod not in existentes:
                existentes[cod] = self.cat_svc.criar_servico(
                    session,
                    gerente,
                    ServicoWriteDTO(
                        codigo=cod,
                        nome=nome,
                        descricao=desc,
                        preco_base=preco,
                        tempo_estimado_min=tempo_min,
                    ),
                )
        return existentes

    def _criar_fornecedores(
        self, session: Session, gerente: Usuario
    ) -> dict[str, Fornecedor]:
        especs = [
            ("bikes", "Sense & Caloi Distribuidora Nordeste Ltda", "Pedal Norte Bikes", _gerar_cnpj_valido("114447770001"), "Eduardo Lins", "(81) 3221-4400", "pedidos@pedalnorte.com.br"),
            ("pecas", "Shimano & Componentes Brasil Atacado S.A.", "CicloTech Atacado", _gerar_cnpj_valido("225558880001"), "Patrícia Gomes", "(81) 3445-9820", "comercial@ciclotech.com.br"),
            ("pneus", "Agreste Pneus e Acessórios Ciclísticos Ltda", "Roda Livre Distribuidora", _gerar_cnpj_valido("336669990001"), "Henrique Batista", "(87) 3761-2290", "vendas@rodalivre.com.br"),
            ("quimicos", "Algoo & Lubrificantes Técnicos do Brasil Ltda", "QuimiBike Oficina", _gerar_cnpj_valido("447771110001"), "Renata Melo", "(11) 3088-5510", "atendimento@quimibike.com.br"),
            ("antigo", "Ciclo Agreste Peças Antigas ME", "Ciclo Agreste (Inativo)", _gerar_cnpj_valido("558882220001"), "João Paulo", "(87) 3762-0190", "contato@cicloagreste.com.br"),
        ]
        mapa: dict[str, Fornecedor] = {}
        for chave, razao, fantasia, cnpj, contato, tel, email in especs:
            mapa[chave] = self.forn_svc.criar_fornecedor(
                session,
                gerente,
                FornecedorWriteDTO(
                    razao_social=razao,
                    nome_fantasia=fantasia,
                    cnpj_cpf=cnpj,
                    contato_nome=contato,
                    telefone=tel,
                    email=email,
                    observacoes="Fornecedor homologado para reposição da Horizonte Bikes.",
                ),
            )
        return mapa

    def _criar_produtos_e_insumos(
        self,
        session: Session,
        gerente: Usuario,
        cats: dict[str, CategoriaProduto],
    ) -> dict[str, Produto]:
        # (sku, nome, categoria, tipo, unidade, preco_venda, estoque_minimo, localizacao)
        itens = [
            # Bicicletas (REVENDA)
            ("BIKE-SNS-29", "Bicicleta Sense Impact Pro Aro 29 12v", "Bicicletas", TipoItem.REVENDA, "UN", Decimal("4890.00"), 2, "Showroom A1"),
            ("BIKE-CAL-29", "Bicicleta Caloi Explorer Comp Aro 29 18v", "Bicicletas", TipoItem.REVENDA, "UN", Decimal("3290.00"), 2, "Showroom A2"),
            ("BIKE-OGG-URB", "Bicicleta Oggi Lite Tour Urbana Aro 700", "Bicicletas", TipoItem.REVENDA, "UN", Decimal("2450.00"), 1, "Showroom A3"),
            # Pneus e Câmaras (REVENDA)
            ("PNEU-29-225", "Pneu Pirelli Scorpion MTB 29x2.25 Kevlar", "Pneus e Câmaras", TipoItem.REVENDA, "UN", Decimal("245.00"), 4, "Corredor B - Prat. 1"),
            ("PNEU-700-28", "Pneu Continental Ultra Sport 700x28c", "Pneus e Câmaras", TipoItem.REVENDA, "UN", Decimal("189.00"), 3, "Corredor B - Prat. 1"),
            ("CAM-29-PRST", "Câmara de Ar Aro 29 Válvula Presta 48mm", "Pneus e Câmaras", TipoItem.REVENDA, "UN", Decimal("42.00"), 10, "Corredor B - Prat. 2"),
            # Transmissão (REVENDA)
            ("COR-SHM-12V", "Corrente Shimano Deore CN-M6100 12v", "Transmissão", TipoItem.REVENDA, "UN", Decimal("239.00"), 4, "Gaveteiro C1"),
            ("COR-KMC-9V", "Corrente KMC X9 9 Velocidades", "Transmissão", TipoItem.REVENDA, "UN", Decimal("118.00"), 5, "Gaveteiro C1"),
            ("CAS-SHM-12V", "Cassete Shimano Deore 12v 10-51D", "Transmissão", TipoItem.REVENDA, "UN", Decimal("640.00"), 2, "Gaveteiro C2"),
            ("MOV-CEN-HII", "Movimento Central Shimano Hollowtech II", "Transmissão", TipoItem.REVENDA, "UN", Decimal("155.00"), 3, "Gaveteiro C3"),
            # Freios (REVENDA)
            ("PAS-SHM-RES", "Pastilha de Freio Shimano B05S Resina", "Freios", TipoItem.REVENDA, "PAR", Decimal("68.00"), 8, "Gaveteiro D1"),
            ("ROT-160-CL", "Rotor Disco de Freio Shimano 160mm Center Lock", "Freios", TipoItem.REVENDA, "UN", Decimal("115.00"), 3, "Gaveteiro D2"),
            ("CAB-CAM-INO", "Cabo de Aço Inox para Câmbio/Freio", "Freios", TipoItem.REVENDA, "UN", Decimal("24.00"), 12, "Gaveteiro D3"),
            # Suspensão e Componentes (REVENDA)
            ("SEL-GEL-MTB", "Selim Vazado Ergogel MTB Confort", "Componentes", TipoItem.REVENDA, "UN", Decimal("145.00"), 3, "Corredor E - Prat. 1"),
            ("PED-PLT-ALU", "Pedal Plataforma Alumínio Rolamentado", "Componentes", TipoItem.REVENDA, "PAR", Decimal("135.00"), 4, "Corredor E - Prat. 2"),
            ("MAN-SIL-PRE", "Manopla Silicone Pro Preta", "Suspensão e Direção", TipoItem.REVENDA, "PAR", Decimal("58.00"), 5, "Corredor E - Prat. 2"),
            # Acessórios (REVENDA)
            ("CAP-ABS-MIPS", "Capacete Absolute Prime com LED", "Acessórios", TipoItem.REVENDA, "UN", Decimal("265.00"), 3, "Vitrine F1"),
            ("FAR-USB-800", "Farol Dianteiro Recarregável USB 800 Lúmens", "Acessórios", TipoItem.REVENDA, "UN", Decimal("159.00"), 3, "Vitrine F2"),
            # Insumos de Oficina (INSUMO_OFICINA — embalagem fechada, preco_venda=None)
            ("INS-GRAX-500", "Graxa Náutica Teflonada p/ Rolamentos 500g", "Insumos de Oficina", TipoItem.INSUMO_OFICINA, "POTE", None, 2, "Bancada Químicos 01"),
            ("INS-OLEO-MIN", "Óleo Mineral Hidráulico Shimano 1L", "Insumos de Oficina", TipoItem.INSUMO_OFICINA, "FRASCO", None, 2, "Bancada Químicos 01"),
            ("INS-DESG-5L", "Desengraxante Biodegradável Concentrado 5L", "Insumos de Oficina", TipoItem.INSUMO_OFICINA, "GALAO", None, 2, "Bancada Químicos 02"),
            ("INS-SELA-1L", "Fluido Selante Tubeless Oficina 1L", "Insumos de Oficina", TipoItem.INSUMO_OFICINA, "FRASCO", None, 2, "Bancada Químicos 02"),
        ]

        mapa: dict[str, Produto] = {}
        for sku, nome, cat_nome, tipo, unid, preco, est_min, loc in itens:
            mapa[sku] = self.cat_svc.criar_produto(
                session,
                gerente,
                ProdutoWriteDTO(
                    categoria_id=cats[cat_nome].id,
                    sku=sku,
                    nome=nome,
                    tipo_item=tipo,
                    unidade=unid,
                    preco_venda=preco,
                    estoque_minimo=est_min,
                    localizacao=loc,
                ),
            )
        return mapa

    def _criar_clientes_e_bicicletas(
        self, session: Session, atendente: Usuario
    ) -> tuple[list[Cliente], dict[uuid.UUID, list[BicicletaCliente]]]:
        especs_clientes = [
            ("Ana Beatriz Cavalcanti", "104285931", "(87) 99911-2041", "ana.cavalcanti@email.com", "Rua Dom José, 145 - Heliópolis, Garanhuns"),
            ("Bruno Henrique Siqueira", "218493042", "(87) 99822-3310", "bruno.siqueira@email.com", "Av. Santo Antônio, 380 - Centro, Garanhuns"),
            ("Carla Eduarda Tenório", "329504153", "(87) 99633-4421", "carla.tenorio@email.com", "Rua Ernesto Dourado, 92 - Heliópolis, Garanhuns"),
            ("Daniel Augusto Barros", "430615264", "(87) 99944-5532", "daniel.barros@email.com", "Rua Melo Peixoto, 210 - Centro, Garanhuns"),
            ("Fernanda Lima Moraes", "541726375", "(87) 99755-6643", "fernanda.moraes@email.com", "Av. Rui Barbosa, 512 - Heliópolis, Garanhuns"),
            ("Gabriel Medeiros Costa", "652837486", "(87) 99866-7754", "gabriel.costa@email.com", "Rua Capitão Tomás Maia, 78 - São José, Garanhuns"),
            ("Helena Rocha Azevedo", "763948597", "(87) 99977-8865", "helena.azevedo@email.com", "Rua Dr. José Mariano, 304 - Centro, Garanhuns"),
            ("Igor Santana Albuquerque", "874059608", "(87) 99688-9976", "igor.albuquerque@email.com", "Av. Djalma Dutra, 188 - Heliópolis, Garanhuns"),
            ("Juliana Martins Duarte", "985160719", "(87) 99999-1087", "juliana.duarte@email.com", "Rua Simoa Gomes, 64 - Heliópolis, Garanhuns"),
            ("Leonardo Vieira Campos", "135792468", "(87) 99710-2198", "leonardo.campos@email.com", "Rua Treze de Maio, 412 - Boa Vista, Garanhuns"),
            ("Mariana Teles Furtado", "246813579", "(87) 99821-3209", "mariana.furtado@email.com", "Av. Caruaru, 290 - São José, Garanhuns"),
            ("Natália Bezerra Lemos", "357924680", "(87) 99932-4310", "natalia.lemos@email.com", "Rua Amaury de Medeiros, 115 - Heliópolis, Garanhuns"),
            ("Otávio Ribeiro Moura", "468035791", "(87) 99643-5421", "otavio.moura@email.com", "Rua Quinze de Novembro, 270 - Centro, Garanhuns"),
            ("Priscila Andrade Braga", "579146802", "(87) 99954-6532", "priscila.braga@email.com", "Rua Barão do Rio Branco, 85 - Centro, Garanhuns"),
            ("Ricardo Nóbrega Freitas", "680257913", "(87) 99765-7643", "ricardo.freitas@email.com", "Av. Júlio Brasileiro, 601 - Heliópolis, Garanhuns"),
            ("Sabrina Diniz Oliveira", "791368024", "(87) 99876-8754", "sabrina.oliveira@email.com", "Rua Coronel Antônio Souto, 44 - São José, Garanhuns"),
            ("Tiago Vasconcelos Melo", "802479135", "(87) 99987-9865", "tiago.melo@email.com", "Rua Manoel Clemente, 199 - Santo Antônio, Garanhuns"),
            ("Vanessa Pinheiro Sales", "913580246", "(87) 99698-0976", "vanessa.sales@email.com", "Rua Dom Manoel de Paiva, 330 - Heliópolis, Garanhuns"),
            ("Wagner Correia Pessoa", "147258369", "(87) 99809-1087", "wagner.pessoa@email.com", "Av. Agamenon Magalhães, 510 - Prado, Garanhuns"),
            ("Associação Pedal Agreste", None, "(87) 3761-8899", "diretoria@pedalagreste.org.br", "Praça Souto Filho, 12 - Heliópolis, Garanhuns"),
        ]

        modelos_bikes = [
            ("Sense", "Impact Pro", "29", "Grafite/Coral"),
            ("Caloi", "Explorer Comp", "29", "Azul Marinho"),
            ("Oggi", "Big Wheel 7.2", "29", "Preto Fosco"),
            ("Specialized", "Chisel Comp", "29", "Vermelho"),
            ("Trek", "Marlin 7", "29", "Verde Musgo"),
            ("TSW", "Yukon", "29", "Cinza/Laranja"),
            ("Soul", "SL 329", "29", "Branco/Preto"),
            ("Oggi", "Lite Tour", "700c", "Bege/Creme"),
            ("Caloi", "Strada Racing", "700c", "Preto/Branco"),
            ("Sense", "Activ Urban", "700c", "Grafite"),
        ]

        clientes: list[Cliente] = []
        bikes_por_cliente: dict[uuid.UUID, list[BicicletaCliente]] = {}

        for idx, (nome, base9, tel, email, end) in enumerate(especs_clientes):
            doc = (
                _gerar_cpf_valido(base9)
                if base9 is not None
                else _gerar_cnpj_valido("669993330001")
            )
            cli = self.cli_svc.criar_cliente(
                session,
                atendente,
                ClienteWriteDTO(
                    nome=nome,
                    cpf_cnpj=doc,
                    telefone=tel,
                    email=email,
                    endereco=end,
                ),
            )
            clientes.append(cli)
            bikes_por_cliente[cli.id] = []

            # Cada cliente recebe 1 bicicleta (e os 6 primeiros recebem uma 2ª bicicleta)
            qtd_bikes = 2 if idx < 6 else 1
            for b_i in range(qtd_bikes):
                marca, modelo, aro, cor = modelos_bikes[(idx + b_i * 3) % len(modelos_bikes)]
                serie = f"HB-{marca[:3].upper()}-{2024 + (idx % 3)}-{idx + 1:02d}{b_i + 1}"
                bike = self.cli_svc.criar_bicicleta(
                    session,
                    atendente,
                    BicicletaWriteDTO(
                        cliente_id=cli.id,
                        marca=marca,
                        modelo=modelo,
                        aro=aro,
                        cor=cor,
                        numero_serie=serie,
                        observacoes="Revisão preventiva cadastrada no histórico da oficina.",
                    ),
                )
                bikes_por_cliente[cli.id].append(bike)

        return clientes, bikes_por_cliente

    # =========================================================================
    # ETAPA 3 — SIMULAÇÃO MENSAL DE OPERAÇÕES INTEGRADAS
    # =========================================================================

    def _simular_compras_mes(
        self,
        session: Session,
        *,
        idx_mes: int,
        ano: int,
        mes: int,
        limite_mes: date,
        gerente: Usuario,
        fornecedores: dict[str, Fornecedor],
        produtos: dict[str, Produto],
    ) -> None:
        # Fator inflacionário suave mês a mês para demonstrar recálculo de custo médio ponderado
        fator = Decimal("1.00") + Decimal("0.015") * Decimal(idx_mes)

        def _c(valor: str) -> Decimal:
            return (Decimal(valor) * fator).quantize(Decimal("0.01"))

        if idx_mes == 0:
            # Carga inicial robusta no início do semestre (3 fornecedores + 1 do fornecedor antigo)
            dt1 = _dia_seguro(ano, mes, 2, limite_mes)
            with relogio_simulado(_dt_utc(dt1, 9, 30)):
                self.cmp_svc.criar_e_receber_compra(
                    session,
                    gerente,
                    CompraWriteDTO(
                        fornecedor_id=fornecedores["bikes"].id,
                        numero_nota=f"NF-e {ano}00101",
                        data_emissao=dt1,
                        observacoes="Lote inicial de bicicletas para showroom.",
                        itens=[
                            ItemCompraWriteDTO(produto_id=produtos["BIKE-SNS-29"].id, quantidade=4, custo_unitario=_c("3150.00")),
                            ItemCompraWriteDTO(produto_id=produtos["BIKE-CAL-29"].id, quantidade=5, custo_unitario=_c("2120.00")),
                            ItemCompraWriteDTO(produto_id=produtos["BIKE-OGG-URB"].id, quantidade=4, custo_unitario=_c("1580.00")),
                        ],
                    ),
                    RecebimentoCompraDTO(
                        numero_nota=f"NF-e {ano}00101",
                        condicao_pagamento=CondicaoPagamentoDTO(
                            total_parcelas=3,
                            primeiro_vencimento=dt1 + timedelta(days=25),
                            intervalo_dias=30,
                            forma_pagamento=FormaPagamento.BOLETO,
                        ),
                    ),
                )

            dt2 = _dia_seguro(ano, mes, 3, limite_mes)
            with relogio_simulado(_dt_utc(dt2, 10, 15)):
                self.cmp_svc.criar_e_receber_compra(
                    session,
                    gerente,
                    CompraWriteDTO(
                        fornecedor_id=fornecedores["pecas"].id,
                        numero_nota=f"NF-e {ano}00102",
                        data_emissao=dt2,
                        observacoes="Abastecimento inicial de transmissão, freios e componentes.",
                        itens=[
                            ItemCompraWriteDTO(produto_id=produtos["COR-SHM-12V"].id, quantidade=14, custo_unitario=_c("138.00")),
                            ItemCompraWriteDTO(produto_id=produtos["COR-KMC-9V"].id, quantidade=18, custo_unitario=_c("64.00")),
                            ItemCompraWriteDTO(produto_id=produtos["CAS-SHM-12V"].id, quantidade=8, custo_unitario=_c("395.00")),
                            ItemCompraWriteDTO(produto_id=produtos["MOV-CEN-HII"].id, quantidade=12, custo_unitario=_c("86.00")),
                            ItemCompraWriteDTO(produto_id=produtos["PAS-SHM-RES"].id, quantidade=32, custo_unitario=_c("32.00")),
                            ItemCompraWriteDTO(produto_id=produtos["ROT-160-CL"].id, quantidade=12, custo_unitario=_c("62.00")),
                            ItemCompraWriteDTO(produto_id=produtos["CAB-CAM-INO"].id, quantidade=45, custo_unitario=_c("9.50")),
                            ItemCompraWriteDTO(produto_id=produtos["SEL-GEL-MTB"].id, quantidade=10, custo_unitario=_c("76.00")),
                            ItemCompraWriteDTO(produto_id=produtos["PED-PLT-ALU"].id, quantidade=12, custo_unitario=_c("71.00")),
                            ItemCompraWriteDTO(produto_id=produtos["MAN-SIL-PRE"].id, quantidade=16, custo_unitario=_c("27.00")),
                        ],
                    ),
                    RecebimentoCompraDTO(
                        numero_nota=f"NF-e {ano}00102",
                        condicao_pagamento=CondicaoPagamentoDTO(
                            total_parcelas=2,
                            primeiro_vencimento=dt2 + timedelta(days=20),
                            intervalo_dias=30,
                            forma_pagamento=FormaPagamento.BOLETO,
                        ),
                    ),
                )

            dt3 = _dia_seguro(ano, mes, 4, limite_mes)
            with relogio_simulado(_dt_utc(dt3, 14, 0)):
                self.cmp_svc.criar_e_receber_compra(
                    session,
                    gerente,
                    CompraWriteDTO(
                        fornecedor_id=fornecedores["pneus"].id,
                        numero_nota=f"NF-e {ano}00103",
                        data_emissao=dt3,
                        observacoes="Pneus, câmaras e linha de acessórios.",
                        itens=[
                            ItemCompraWriteDTO(produto_id=produtos["PNEU-29-225"].id, quantidade=16, custo_unitario=_c("142.00")),
                            ItemCompraWriteDTO(produto_id=produtos["PNEU-700-28"].id, quantidade=10, custo_unitario=_c("108.00")),
                            ItemCompraWriteDTO(produto_id=produtos["CAM-29-PRST"].id, quantidade=40, custo_unitario=_c("19.50")),
                            ItemCompraWriteDTO(produto_id=produtos["CAP-ABS-MIPS"].id, quantidade=10, custo_unitario=_c("148.00")),
                            ItemCompraWriteDTO(produto_id=produtos["FAR-USB-800"].id, quantidade=10, custo_unitario=_c("84.00")),
                        ],
                    ),
                    RecebimentoCompraDTO(
                        numero_nota=f"NF-e {ano}00103",
                        condicao_pagamento=CondicaoPagamentoDTO(
                            total_parcelas=2,
                            primeiro_vencimento=dt3 + timedelta(days=25),
                            intervalo_dias=30,
                            forma_pagamento=FormaPagamento.TRANSFERENCIA,
                        ),
                    ),
                )

            dt4 = _dia_seguro(ano, mes, 5, limite_mes)
            with relogio_simulado(_dt_utc(dt4, 15, 20)):
                self.cmp_svc.criar_e_receber_compra(
                    session,
                    gerente,
                    CompraWriteDTO(
                        fornecedor_id=fornecedores["quimicos"].id,
                        numero_nota=f"NF-e {ano}00104",
                        data_emissao=dt4,
                        observacoes="Estoque inicial de insumos fechados da bancada.",
                        itens=[
                            ItemCompraWriteDTO(produto_id=produtos["INS-GRAX-500"].id, quantidade=6, custo_unitario=_c("54.00")),
                            ItemCompraWriteDTO(produto_id=produtos["INS-OLEO-MIN"].id, quantidade=5, custo_unitario=_c("112.00")),
                            ItemCompraWriteDTO(produto_id=produtos["INS-DESG-5L"].id, quantidade=6, custo_unitario=_c("89.00")),
                            ItemCompraWriteDTO(produto_id=produtos["INS-SELA-1L"].id, quantidade=6, custo_unitario=_c("118.00")),
                        ],
                    ),
                    RecebimentoCompraDTO(
                        numero_nota=f"NF-e {ano}00104",
                        condicao_pagamento=CondicaoPagamentoDTO(
                            total_parcelas=1,
                            primeiro_vencimento=dt4 + timedelta(days=15),
                            intervalo_dias=0,
                            forma_pagamento=FormaPagamento.PIX,
                        ),
                    ),
                )

            # Uma compra pequena do fornecedor antigo antes de inativá-lo no mês 1
            dt5 = _dia_seguro(ano, mes, 12, limite_mes)
            with relogio_simulado(_dt_utc(dt5, 11, 0)):
                self.cmp_svc.criar_e_receber_compra(
                    session,
                    gerente,
                    CompraWriteDTO(
                        fornecedor_id=fornecedores["antigo"].id,
                        numero_nota=f"NF-e {ano}00105",
                        data_emissao=dt5,
                        observacoes="Reposição pontual antes de migração de fornecedor.",
                        itens=[
                            ItemCompraWriteDTO(produto_id=produtos["CAM-29-PRST"].id, quantidade=8, custo_unitario=_c("21.00")),
                            ItemCompraWriteDTO(produto_id=produtos["CAB-CAM-INO"].id, quantidade=10, custo_unitario=_c("10.20")),
                        ],
                    ),
                    RecebimentoCompraDTO(
                        numero_nota=f"NF-e {ano}00105",
                        condicao_pagamento=CondicaoPagamentoDTO(
                            total_parcelas=1,
                            primeiro_vencimento=dt5 + timedelta(days=14),
                            intervalo_dias=0,
                            forma_pagamento=FormaPagamento.BOLETO,
                        ),
                    ),
                )
            return

        # Meses 1..5: reposições periódicas com custos atualizados
        dt_rep1 = _dia_seguro(ano, mes, 4, limite_mes)
        with relogio_simulado(_dt_utc(dt_rep1, 9, 45)):
            self.cmp_svc.criar_e_receber_compra(
                session,
                gerente,
                CompraWriteDTO(
                    fornecedor_id=fornecedores["pecas"].id,
                    numero_nota=f"NF-e {ano}{mes:02d}21",
                    data_emissao=dt_rep1,
                    observacoes="Reposição mensal de itens de giro da loja e oficina.",
                    itens=[
                        ItemCompraWriteDTO(produto_id=produtos["COR-SHM-12V"].id, quantidade=6, custo_unitario=_c("140.00")),
                        ItemCompraWriteDTO(produto_id=produtos["COR-KMC-9V"].id, quantidade=8, custo_unitario=_c("65.50")),
                        ItemCompraWriteDTO(produto_id=produtos["PAS-SHM-RES"].id, quantidade=14, custo_unitario=_c("33.00")),
                        ItemCompraWriteDTO(produto_id=produtos["CAB-CAM-INO"].id, quantidade=20, custo_unitario=_c("9.80")),
                        ItemCompraWriteDTO(produto_id=produtos["MOV-CEN-HII"].id, quantidade=4, custo_unitario=_c("88.00")),
                    ],
                ),
                RecebimentoCompraDTO(
                    numero_nota=f"NF-e {ano}{mes:02d}21",
                    condicao_pagamento=CondicaoPagamentoDTO(
                        total_parcelas=2,
                        primeiro_vencimento=dt_rep1 + timedelta(days=25),
                        intervalo_dias=30,
                        forma_pagamento=FormaPagamento.BOLETO,
                    ),
                ),
            )

        dt_rep2 = _dia_seguro(ano, mes, 11, limite_mes)
        with relogio_simulado(_dt_utc(dt_rep2, 13, 30)):
            itens_rep2 = [
                ItemCompraWriteDTO(produto_id=produtos["PNEU-29-225"].id, quantidade=6, custo_unitario=_c("145.00")),
                ItemCompraWriteDTO(produto_id=produtos["CAM-29-PRST"].id, quantidade=18, custo_unitario=_c("20.00")),
                ItemCompraWriteDTO(produto_id=produtos["CAP-ABS-MIPS"].id, quantidade=4, custo_unitario=_c("151.00")),
            ]
            if idx_mes in (2, 4):
                itens_rep2.append(
                    ItemCompraWriteDTO(produto_id=produtos["BIKE-CAL-29"].id, quantidade=2, custo_unitario=_c("2150.00"))
                )
            if idx_mes == 3:
                itens_rep2.append(
                    ItemCompraWriteDTO(produto_id=produtos["BIKE-SNS-29"].id, quantidade=2, custo_unitario=_c("3190.00"))
                )
            self.cmp_svc.criar_e_receber_compra(
                session,
                gerente,
                CompraWriteDTO(
                    fornecedor_id=fornecedores["pneus"].id,
                    numero_nota=f"NF-e {ano}{mes:02d}22",
                    data_emissao=dt_rep2,
                    observacoes="Reposição programada de pneus, câmaras e showroom.",
                    itens=itens_rep2,
                ),
                RecebimentoCompraDTO(
                    numero_nota=f"NF-e {ano}{mes:02d}22",
                    condicao_pagamento=CondicaoPagamentoDTO(
                        total_parcelas=2 if idx_mes % 2 == 0 else 1,
                        primeiro_vencimento=dt_rep2 + timedelta(days=20),
                        intervalo_dias=30,
                        forma_pagamento=FormaPagamento.TRANSFERENCIA,
                    ),
                ),
            )

        # Reposição de insumos químicos nos meses 2 e 4
        if idx_mes in (2, 4):
            dt_q = _dia_seguro(ano, mes, 14, limite_mes)
            with relogio_simulado(_dt_utc(dt_q, 11, 15)):
                self.cmp_svc.criar_e_receber_compra(
                    session,
                    gerente,
                    CompraWriteDTO(
                        fornecedor_id=fornecedores["quimicos"].id,
                        numero_nota=f"NF-e {ano}{mes:02d}23",
                        data_emissao=dt_q,
                        observacoes="Reposição de insumos fechados para bancada.",
                        itens=[
                            ItemCompraWriteDTO(produto_id=produtos["INS-GRAX-500"].id, quantidade=4, custo_unitario=_c("55.50")),
                            ItemCompraWriteDTO(produto_id=produtos["INS-DESG-5L"].id, quantidade=5, custo_unitario=_c("91.00")),
                            ItemCompraWriteDTO(produto_id=produtos["INS-SELA-1L"].id, quantidade=4, custo_unitario=_c("120.00")),
                        ],
                    ),
                    RecebimentoCompraDTO(
                        numero_nota=f"NF-e {ano}{mes:02d}23",
                        condicao_pagamento=CondicaoPagamentoDTO(
                            total_parcelas=1,
                            primeiro_vencimento=dt_q + timedelta(days=15),
                            intervalo_dias=0,
                            forma_pagamento=FormaPagamento.PIX,
                        ),
                    ),
                )

        # No mês 2: simula 1 compra recebida e estornada por divergência fiscal (RN-CMP-04)
        if idx_mes == 2:
            dt_est_c = _dia_seguro(ano, mes, 16, limite_mes)
            with relogio_simulado(_dt_utc(dt_est_c, 10, 0)):
                cmp_est = self.cmp_svc.criar_e_receber_compra(
                    session,
                    gerente,
                    CompraWriteDTO(
                        fornecedor_id=fornecedores["pecas"].id,
                        numero_nota=f"NF-e {ano}{mes:02d}99",
                        data_emissao=dt_est_c,
                        observacoes="Lote recebido com divergência de especificação.",
                        itens=[
                            ItemCompraWriteDTO(produto_id=produtos["ROT-160-CL"].id, quantidade=3, custo_unitario=_c("64.00")),
                        ],
                    ),
                    RecebimentoCompraDTO(
                        numero_nota=f"NF-e {ano}{mes:02d}99",
                        condicao_pagamento=CondicaoPagamentoDTO(
                            total_parcelas=1,
                            primeiro_vencimento=dt_est_c + timedelta(days=30),
                            intervalo_dias=0,
                            forma_pagamento=FormaPagamento.BOLETO,
                        ),
                    ),
                )
            with relogio_simulado(_dt_utc(_dia_seguro(ano, mes, 17, limite_mes), 15, 0)):
                self.cmp_svc.cancelar_ou_estornar_compra(
                    session,
                    gerente,
                    cmp_est.id,
                    CancelamentoCompraDTO(
                        motivo="Devolução ao fornecedor por divergência de modelo na conferência física."
                    ),
                )

    def _simular_despesas_mensais(
        self,
        session: Session,
        *,
        idx_mes: int,
        ano: int,
        mes: int,
        limite_mes: date,
        hoje: date,
        gerente: Usuario,
        cats_fin: dict[str, CategoriaFinanceira],
        rng: random.Random,
    ) -> None:
        ref_rotulo = f"{mes:02d}/{ano}"
        despesas = [
            ("Aluguel e Condomínio", f"Aluguel loja + oficina ({ref_rotulo})", Decimal("2850.00"), 10, FormaPagamento.TRANSFERENCIA),
            ("Energia, Água e Internet", f"Energia elétrica, água e fibra ({ref_rotulo})", Decimal(str(610 + rng.randint(25, 165))).quantize(Decimal("0.01")), 15, FormaPagamento.BOLETO),
            ("Pessoal e Pró-labore", f"Folha operacional e pró-labore ({ref_rotulo})", Decimal("5400.00"), 5, FormaPagamento.TRANSFERENCIA),
            ("Impostos e Taxas", f"Simples Nacional / DAS competência {ref_rotulo}", Decimal(str(960 + idx_mes * 75 + rng.randint(10, 90))).quantize(Decimal("0.01")), 20, FormaPagamento.BOLETO),
        ]
        if idx_mes in (1, 3, 5):
            despesas.append(
                ("Ferramentas e Manutenção da Oficina", f"Calibração torquímetro e ferramentas bancada ({ref_rotulo})", Decimal(str(360 + idx_mes * 40)).quantize(Decimal("0.01")), 18, FormaPagamento.PIX)
            )

        for cat_nome, desc, valor, dia_venc, forma in despesas:
            dt_comp = _dia_seguro(ano, mes, 1, limite_mes)
            dt_venc = _dia_seguro(ano, mes, dia_venc, date(ano, mes, 28))
            ja_pagar = dt_venc < hoje and not (idx_mes == 5 and dia_venc >= 15)

            with relogio_simulado(_dt_utc(dt_comp, 9, 0)):
                self.fin_svc.registrar_lancamento_manual(
                    session,
                    gerente,
                    LancamentoManualWriteDTO(
                        categoria_financeira_id=cats_fin[cat_nome].id,
                        tipo=TipoFinanceiro.DESPESA,
                        descricao=desc,
                        valor_total=valor,
                        data_competencia=dt_comp,
                        condicao_pagamento=CondicaoPagamentoDTO(
                            total_parcelas=1,
                            primeiro_vencimento=dt_venc,
                            intervalo_dias=0,
                            forma_pagamento=forma,
                        ),
                        liquidar_imediatamente=ja_pagar,
                        data_pagamento=dt_venc if ja_pagar else None,
                        observacoes="Despesa operacional recorrente da unidade.",
                    ),
                )

        # No mês atual, adiciona uma despesa parcelada a vencer (alimentando projeção +30/+60 dias)
        if idx_mes == 5:
            with relogio_simulado(_dt_utc(hoje, 9, 30)):
                self.fin_svc.registrar_lancamento_manual(
                    session,
                    gerente,
                    LancamentoManualWriteDTO(
                        categoria_financeira_id=cats_fin["Ferramentas e Manutenção da Oficina"].id,
                        tipo=TipoFinanceiro.DESPESA,
                        descricao="Aquisição de alinhador profissional de rodas (parcelado)",
                        valor_total=Decimal("1290.00"),
                        data_competencia=hoje,
                        condicao_pagamento=CondicaoPagamentoDTO(
                            total_parcelas=3,
                            primeiro_vencimento=hoje + timedelta(days=20),
                            intervalo_dias=30,
                            forma_pagamento=FormaPagamento.BOLETO,
                        ),
                        liquidar_imediatamente=False,
                        observacoes="Investimento previsto no orçamento da oficina.",
                    ),
                )

    def _simular_consumo_bancada_mes(
        self,
        session: Session,
        *,
        idx_mes: int,
        ano: int,
        mes: int,
        limite_mes: date,
        mecanicos: list[Usuario],
        produtos: dict[str, Produto],
    ) -> None:
        # Mês 4 apresenta pico de consumo de desengraxante/selante (útil para análise de desperdício na 2ª VA)
        requisicoes = [
            ("INS-DESG-5L", 2 if idx_mes == 4 else 1, 8, "Abertura de galão na Bancada 01"),
            ("INS-GRAX-500", 2 if idx_mes == 4 else 1, 14, "Reposição de pote de graxa Bancada 02"),
            ("INS-SELA-1L", 2 if idx_mes in (3, 4) else 1, 19, "Abertura de frasco de selante tubeless"),
        ]
        if idx_mes in (1, 3, 5):
            requisicoes.append(
                ("INS-OLEO-MIN", 1, 22, "Reposição de fluido hidráulico para sangria")
            )

        for i, (sku, qtd, dia, motivo) in enumerate(requisicoes):
            prod = session.get(Produto, produtos[sku].id)
            if prod is None or prod.estoque_atual < qtd:
                continue
            dt_ev = _dia_seguro(ano, mes, dia, limite_mes)
            with relogio_simulado(_dt_utc(dt_ev, 10 + i, 15)):
                self.est_svc.requisitar_insumo_oficina(
                    session,
                    mecanicos[i % len(mecanicos)],
                    ConsumoOficinaWriteDTO(
                        produto_id=prod.id,
                        quantidade=qtd,
                        motivo=motivo,
                    ),
                )

    def _simular_ajuste_inventario(
        self,
        session: Session,
        *,
        idx_mes: int,
        ano: int,
        mes: int,
        limite_mes: date,
        gerente: Usuario,
        produtos: dict[str, Produto],
    ) -> None:
        dt_aj = _dia_seguro(ano, mes, 24, limite_mes)
        with relogio_simulado(_dt_utc(dt_aj, 17, 10)):
            if idx_mes == 1:
                prod = session.get(Produto, produtos["CAM-29-PRST"].id)
                if prod and prod.estoque_atual >= 2:
                    self.est_svc.registrar_ajuste_inventario(
                        session,
                        gerente,
                        AjusteInventarioWriteDTO(
                            produto_id=prod.id,
                            tipo="AJUSTE_SAIDA",
                            quantidade=2,
                            motivo="Contagem cíclica: 2 câmaras com avaria na válvula.",
                        ),
                    )
            elif idx_mes == 3:
                prod = session.get(Produto, produtos["CAB-CAM-INO"].id)
                if prod:
                    self.est_svc.registrar_ajuste_inventario(
                        session,
                        gerente,
                        AjusteInventarioWriteDTO(
                            produto_id=prod.id,
                            tipo="AJUSTE_ENTRADA",
                            quantidade=3,
                            motivo="Sobra apurada na conferência física do gaveteiro D3.",
                            custo_unitario=prod.custo_medio or Decimal("10.00"),
                        ),
                    )
            elif idx_mes == 5:
                prod = session.get(Produto, produtos["MAN-SIL-PRE"].id)
                if prod and prod.estoque_atual >= 1:
                    self.est_svc.registrar_ajuste_inventario(
                        session,
                        gerente,
                        AjusteInventarioWriteDTO(
                            produto_id=prod.id,
                            tipo="AJUSTE_SAIDA",
                            quantidade=1,
                            motivo="Avaria em embalagem durante reorganização de vitrine.",
                        ),
                    )

    def _simular_vendas_mes(
        self,
        session: Session,
        *,
        idx_mes: int,
        ano: int,
        mes: int,
        limite_mes: date,
        gerente: Usuario,
        atendentes: list[Usuario],
        clientes: list[Cliente],
        produtos: dict[str, Produto],
        rng: random.Random,
    ) -> None:
        skus_balcao = [
            "PNEU-29-225", "PNEU-700-28", "CAM-29-PRST", "COR-SHM-12V",
            "COR-KMC-9V", "CAS-SHM-12V", "MOV-CEN-HII", "PAS-SHM-RES",
            "ROT-160-CL", "CAB-CAM-INO", "SEL-GEL-MTB", "PED-PLT-ALU",
            "MAN-SIL-PRE", "CAP-ABS-MIPS", "FAR-USB-800",
        ]
        skus_bikes = ["BIKE-SNS-29", "BIKE-CAL-29", "BIKE-OGG-URB"]

        # Crescimento progressivo no semestre (6 a 10 vendas concluídas/mês)
        qtd_vendas_mes = 6 + idx_mes
        formas_vista = [FormaPagamento.PIX, FormaPagamento.DINHEIRO, FormaPagamento.CARTAO_DEBITO]
        formas_prazo = [FormaPagamento.CARTAO_CREDITO, FormaPagamento.CREDIARIO, FormaPagamento.BOLETO]

        for v_i in range(qtd_vendas_mes):
            dia = 3 + int((v_i + 1) * (23 / max(1, qtd_vendas_mes)))
            dt_v = _dia_seguro(ano, mes, dia, limite_mes)
            atendente = atendentes[0] if (v_i + idx_mes) % 2 == 0 else atendentes[1]
            eh_bike = v_i == 0 and idx_mes in (0, 1, 2, 3, 4, 5)

            itens_dto: list[ItemVendaWriteDTO] = []
            subtotal_est = Decimal("0.00")

            if eh_bike:
                sku_b = skus_bikes[idx_mes % len(skus_bikes)]
                prod_b = session.get(Produto, produtos[sku_b].id)
                if prod_b and prod_b.estoque_atual >= 1:
                    itens_dto.append(ItemVendaWriteDTO(produto_id=prod_b.id, quantidade=1))
                    subtotal_est += prod_b.preco_venda or Decimal("0.00")

            # Completa com 1 a 3 itens de giro disponíveis
            candidatos = rng.sample(skus_balcao, k=4)
            for sku_c in candidatos:
                if len(itens_dto) >= (2 if eh_bike else rng.randint(1, 3)):
                    break
                prod_c = session.get(Produto, produtos[sku_c].id)
                if prod_c is None or prod_c.estoque_atual < 1:
                    continue
                qtd_c = 1 if prod_c.estoque_atual < 3 else rng.randint(1, 2)
                itens_dto.append(ItemVendaWriteDTO(produto_id=prod_c.id, quantidade=qtd_c))
                subtotal_est += (prod_c.preco_venda or Decimal("0.00")) * Decimal(qtd_c)

            if not itens_dto:
                continue

            # Modalidade de pagamento e cliente
            eh_a_vista = (v_i % 3 != 1) and not eh_bike
            if eh_a_vista:
                forma = formas_vista[(v_i + idx_mes) % len(formas_vista)]
                cliente_id = None if (v_i % 4 == 0) else clientes[(idx_mes * 3 + v_i) % len(clientes)].id
                condicao = CondicaoPagamentoDTO(
                    total_parcelas=1,
                    primeiro_vencimento=dt_v,
                    intervalo_dias=0,
                    forma_pagamento=forma,
                )
            else:
                forma = formas_prazo[(v_i + idx_mes) % len(formas_prazo)]
                cliente_id = clientes[(idx_mes * 3 + v_i) % len(clientes)].id
                n_parc = 3 if eh_bike else rng.choice([2, 3])
                condicao = CondicaoPagamentoDTO(
                    total_parcelas=n_parc,
                    primeiro_vencimento=dt_v + timedelta(days=28),
                    intervalo_dias=30,
                    forma_pagamento=forma,
                )

            # Política de desconto realista (Lucas dá menos desconto; Camila negocia mais; gerente em bikes)
            if eh_bike and idx_mes in (2, 4):
                ator_venda = gerente
                vendedor_id = atendente.id
                perc_desc = Decimal("0.15")
            else:
                ator_venda = atendente
                vendedor_id = atendente.id
                perc_desc = Decimal("0.03") if atendente == atendentes[0] else Decimal("0.07")
                if v_i % 3 == 0:
                    perc_desc = Decimal("0.00")

            desconto = (subtotal_est * perc_desc).quantize(Decimal("0.01"))

            with relogio_simulado(_dt_utc(dt_v, 9 + (v_i % 8), 15 + (v_i * 7) % 40)):
                venda_ok = self.ven_svc.criar_e_concluir_venda(
                    session,
                    ator_venda,
                    VendaOrcamentoWriteDTO(
                        cliente_id=cliente_id,
                        vendedor_id=vendedor_id,
                        desconto=desconto,
                        observacoes="Venda de balcão registrada no histórico operacional.",
                        itens=itens_dto,
                    ),
                    ConclusaoVendaDTO(
                        cliente_id=cliente_id,
                        desconto=desconto,
                        condicao_pagamento=condicao,
                    ),
                )

            # Nos meses 2 e 4, estorna a penúltima venda para demonstrar trilha ESTORNO_VENDA
            if idx_mes in (2, 4) and v_i == qtd_vendas_mes - 2:
                dt_est = _dia_seguro(ano, mes, min(28, dia + 1), limite_mes)
                with relogio_simulado(_dt_utc(dt_est, 16, 20)):
                    self.ven_svc.cancelar_ou_estornar_venda(
                        session,
                        gerente,
                        venda_ok.id,
                        CancelamentoVendaDTO(
                            motivo="Troca/devolução integral solicitada pelo cliente no prazo comercial."
                        ),
                    )

        # 1 orçamento cancelado por mês (alimenta taxa de conversão de orçamentos no BI)
        dt_orc = _dia_seguro(ano, mes, 18, limite_mes)
        prod_orc = session.get(Produto, produtos["CAP-ABS-MIPS"].id)
        if prod_orc:
            atd_orc = atendentes[idx_mes % len(atendentes)]
            with relogio_simulado(_dt_utc(dt_orc, 14, 10)):
                orc = self.ven_svc.criar_orcamento(
                    session,
                    atd_orc,
                    VendaOrcamentoWriteDTO(
                        cliente_id=clientes[(idx_mes + 5) % len(clientes)].id,
                        vendedor_id=atd_orc.id,
                        desconto=Decimal("0.00"),
                        observacoes="Cotação de acessórios para pedal de fim de semana.",
                        itens=[ItemVendaWriteDTO(produto_id=prod_orc.id, quantidade=1)],
                    ),
                )
            with relogio_simulado(_dt_utc(_dia_seguro(ano, mes, 21, limite_mes), 16, 0)):
                self.ven_svc.cancelar_ou_estornar_venda(
                    session,
                    atd_orc,
                    orc.id,
                    CancelamentoVendaDTO(
                        motivo="Cliente optou por adiar a compra após validade da cotação."
                    ),
                )

    def _simular_os_mes(
        self,
        session: Session,
        *,
        idx_mes: int,
        ano: int,
        mes: int,
        limite_mes: date,
        gerente: Usuario,
        atendentes: list[Usuario],
        mecanicos: list[Usuario],
        clientes: list[Cliente],
        bikes_por_cliente: dict[uuid.UUID, list[BicicletaCliente]],
        servicos: dict[str, Servico],
        produtos: dict[str, Produto],
        rng: random.Random,
    ) -> None:
        combos_os = [
            (
                "Marchas pulando sob carga e ruído na corrente.",
                "Corrente esticada acima de 0.75% e gancheira levemente desalinhada.",
                ["SRV-REV-001", "SRV-TRA-001"],
                [("COR-KMC-9V", 1), ("CAB-CAM-INO", 1)],
            ),
            (
                "Freio hidráulico borrachudo sem modulação na descida.",
                "Ar no circuito hidráulico e pastilhas contaminadas.",
                ["SRV-FRE-001", "SRV-FRE-002"],
                [("PAS-SHM-RES", 1)],
            ),
            (
                "Revisão completa pré-prova de MTB 60km.",
                "Desmontagem integral preventiva; lubrificação geral e troca de selante.",
                ["SRV-REV-002", "SRV-ROD-002"],
                [("COR-SHM-12V", 1), ("PAS-SHM-RES", 1)],
            ),
            (
                "Roda traseira empenada e pneu furando com frequência.",
                "Aro com desvio lateral de 4mm e pneu ressecado.",
                ["SRV-ROD-001", "SRV-REV-001"],
                [("PNEU-29-225", 1), ("CAM-29-PRST", 1)],
            ),
            (
                "Estalos no pedivela ao pedalar em pé.",
                "Rolamentos do movimento central com folga; substituído conjunto completo.",
                ["SRV-REV-001"],
                [("MOV-CEN-HII", 1)],
            ),
            (
                "Montagem completa de bicicleta nova adquirida em caixa.",
                "Montagem com torquímetro, regulagem de câmbios e sangria preventiva.",
                ["SRV-MON-001"],
                [],
            ),
        ]

        qtd_os_mes = 5 + (idx_mes // 2)  # 5 a 7 OS concluídas por mês
        for o_i in range(qtd_os_mes):
            dia_ab = 2 + int((o_i + 1) * (20 / max(1, qtd_os_mes)))
            dt_ab = _dia_seguro(ano, mes, dia_ab, limite_mes - timedelta(days=2) if idx_mes == 5 else limite_mes)
            t_abertura = _dt_utc(dt_ab, 9 + (o_i % 4), 10)

            atendente = atendentes[(idx_mes + o_i) % len(atendentes)]
            mecanico = mecanicos[0] if o_i % 2 == 0 else mecanicos[1]
            cliente = clientes[(idx_mes * 4 + o_i * 2) % len(clientes)]
            bike = bikes_por_cliente[cliente.id][o_i % len(bikes_por_cliente[cliente.id])]
            problema, diag, cods_srv, pecas_spec = combos_os[(idx_mes + o_i) % len(combos_os)]

            # 1. Recepção (ATENDENTE)
            with relogio_simulado(t_abertura):
                os_obj = self.os_svc.abrir_os(
                    session,
                    atendente,
                    AberturaOSDTO(
                        cliente_id=cliente.id,
                        bicicleta_id=bike.id,
                        mecanico_id=mecanico.id,
                        problema_relatado=problema,
                        previsao_entrega=t_abertura + timedelta(days=2),
                        observacoes="Recebida em bom estado visual na recepção.",
                    ),
                )

            # 2. Diagnóstico, serviços, peças orçadas e envio para aprovação (MECANICO)
            t_diag = t_abertura + timedelta(minutes=rng.randint(55, 160))
            tempo_est_total = 0
            with relogio_simulado(t_diag):
                self.os_svc.atualizar_dados_tecnicos(
                    session,
                    mecanico,
                    os_obj.id,
                    AtualizarDiagnosticoOSDTO(diagnostico_tecnico=diag),
                )
                for cod_s in cods_srv:
                    srv = servicos[cod_s]
                    tempo_est_total += srv.tempo_estimado_min or 45
                    self.os_svc.adicionar_servico(
                        session,
                        mecanico,
                        os_obj.id,
                        ItemServicoOSWriteDTO(servico_id=srv.id, quantidade=1),
                    )
                for sku_p, qtd_p in pecas_spec:
                    prod_p = session.get(Produto, produtos[sku_p].id)
                    if prod_p and prod_p.estoque_atual >= qtd_p:
                        self.os_svc.adicionar_peca(
                            session,
                            mecanico,
                            os_obj.id,
                            ItemPecaOSWriteDTO(produto_id=prod_p.id, quantidade=qtd_p),
                        )
                self.os_svc.enviar_para_aprovacao(
                    session,
                    mecanico,
                    os_obj.id,
                    TransicaoStatusOSDTO(observacao="Orçamento técnico encaminhado ao cliente."),
                )

            # 3. Aprovação do cliente e baixa de peças (ATENDENTE -> EM_MANUTENCAO)
            t_aprov = t_diag + timedelta(minutes=rng.randint(90, 420))
            if t_aprov.date() > limite_mes:
                t_aprov = _dt_utc(limite_mes, 11, 0)
            with relogio_simulado(t_aprov):
                self.os_svc.aprovar_e_iniciar_manutencao(
                    session,
                    atendente,
                    os_obj.id,
                    TransicaoStatusOSDTO(observacao="Aprovação confirmada via WhatsApp."),
                )

            # 4. Execução técnica (MECANICO -> PRONTA) — Rafael mais ágil; Diego mais demorado
            fator_mec = rng.uniform(0.84, 1.02) if mecanico == mecanicos[0] else rng.uniform(1.06, 1.28)
            duracao_real_min = max(25, int(tempo_est_total * fator_mec))
            t_pronta = t_aprov + timedelta(minutes=duracao_real_min)
            if t_pronta.date() > limite_mes:
                t_pronta = _dt_utc(limite_mes, 15, 0)
            with relogio_simulado(t_pronta):
                self.os_svc.concluir_manutencao(
                    session,
                    mecanico,
                    os_obj.id,
                    TransicaoStatusOSDTO(observacao="Serviço concluído e validado em teste de rodagem."),
                )

            # 5. Entrega e Faturamento (ATENDENTE -> ENTREGUE, segregação RN-OFI-05)
            t_entrega = t_pronta + timedelta(minutes=rng.randint(70, 360))
            if t_entrega.date() > limite_mes:
                t_entrega = _dt_utc(limite_mes, 17, 30)

            a_vista_os = (o_i % 3 != 2)
            if a_vista_os:
                cond_os = CondicaoPagamentoDTO(
                    total_parcelas=1,
                    primeiro_vencimento=t_entrega.date(),
                    intervalo_dias=0,
                    forma_pagamento=FormaPagamento.PIX if o_i % 2 == 0 else FormaPagamento.CARTAO_DEBITO,
                )
            else:
                cond_os = CondicaoPagamentoDTO(
                    total_parcelas=2,
                    primeiro_vencimento=t_entrega.date() + timedelta(days=25),
                    intervalo_dias=30,
                    forma_pagamento=FormaPagamento.CARTAO_CREDITO if o_i % 2 == 0 else FormaPagamento.CREDIARIO,
                )

            desc_os = Decimal("10.00") if o_i % 4 == 0 else Decimal("0.00")
            with relogio_simulado(t_entrega):
                os_entregue = self.os_svc.entregar_e_faturar_os(
                    session,
                    atendente,
                    os_obj.id,
                    EntregaOSDTO(
                        desconto=desc_os,
                        condicao_pagamento=cond_os,
                        observacoes_financeiras="Retirada conferida e assinada no balcão.",
                    ),
                )

            # No mês 3, demonstra estorno pós-entrega de 1 OS (ESTORNO_OS + recomposição financeira)
            if idx_mes == 3 and o_i == qtd_os_mes - 1:
                t_est = t_entrega + timedelta(hours=3)
                with relogio_simulado(t_est):
                    self.os_svc.cancelar_ou_estornar_os(
                        session,
                        gerente,
                        os_entregue.id,
                        CancelamentoOSDTO(
                            motivo="Estorno administrativo para reabertura sob garantia de peça."
                        ),
                    )

        # No mês 1, 1 OS recusada na aprovação (sem impacto de estoque/financeiro)
        if idx_mes == 1:
            dt_rec = _dia_seguro(ano, mes, 19, limite_mes)
            cli_r = clientes[11]
            bike_r = bikes_por_cliente[cli_r.id][0]
            with relogio_simulado(_dt_utc(dt_rec, 10, 0)):
                os_r = self.os_svc.abrir_os(
                    session,
                    atendentes[0],
                    AberturaOSDTO(
                        cliente_id=cli_r.id,
                        bicicleta_id=bike_r.id,
                        mecanico_id=mecanicos[0].id,
                        problema_relatado="Orçamento para revisão geral e troca de relação 12v.",
                    ),
                )
            with relogio_simulado(_dt_utc(dt_rec, 13, 0)):
                self.os_svc.adicionar_servico(
                    session,
                    mecanicos[0],
                    os_r.id,
                    ItemServicoOSWriteDTO(servico_id=servicos["SRV-REV-002"].id, quantidade=1),
                )
                self.os_svc.enviar_para_aprovacao(
                    session,
                    mecanicos[0],
                    os_r.id,
                    TransicaoStatusOSDTO(observacao="Orçamento enviado para avaliação do cliente."),
                )
            with relogio_simulado(_dt_utc(_dia_seguro(ano, mes, 20, limite_mes), 11, 30)):
                self.os_svc.cancelar_ou_estornar_os(
                    session,
                    atendentes[0],
                    os_r.id,
                    CancelamentoOSDTO(
                        motivo="Cliente não aprovou o orçamento e retirou a bicicleta sem execução."
                    ),
                )

    def _liquidar_titulos_vencidos_ate(
        self,
        session: Session,
        *,
        gerente: Usuario,
        data_corte: date,
        hoje: date,
        deixar_atrasados: bool,
        rng: random.Random,
    ) -> None:
        if data_corte < date(2020, 1, 1):
            return

        pendentes = list(
            session.execute(
                select(LancamentoFinanceiro)
                .where(
                    LancamentoFinanceiro.status == StatusFinanceiro.PENDENTE.value,
                    LancamentoFinanceiro.data_vencimento <= data_corte,
                )
                .order_by(LancamentoFinanceiro.data_vencimento.asc())
            ).scalars().all()
        )

        # No mês mais recente, mantém até 5 títulos vencidos em aberto para demonstrar inadimplência (RN-FIN-04)
        pular_ultimos = 5 if deixar_atrasados and len(pendentes) > 6 else 0
        alvo = pendentes[:-pular_ultimos] if pular_ultimos > 0 else pendentes

        for idx, lanc in enumerate(alvo):
            forma = (
                FormaPagamento(lanc.forma_pagamento)
                if lanc.forma_pagamento
                else FormaPagamento.PIX
            )
            dt_pag = min(lanc.data_vencimento, hoje)
            valor_pago = lanc.valor_original
            obs_liq = "Liquidado conforme vencimento."

            # Exercita RN-FIN-03 (juros por atraso e desconto por antecipação preservando valor_original)
            if idx % 11 == 2 and (lanc.data_vencimento + timedelta(days=3)) <= hoje:
                dt_pag = lanc.data_vencimento + timedelta(days=3)
                valor_pago = (lanc.valor_original * Decimal("1.02")).quantize(Decimal("0.01"))
                obs_liq = "Liquidado com 3 dias de atraso (acréscimo de 2% juros/multa)."
            elif idx % 13 == 4 and lanc.tipo == TipoFinanceiro.DESPESA.value:
                valor_pago = max(
                    Decimal("0.01"),
                    (lanc.valor_original * Decimal("0.98")).quantize(Decimal("0.01")),
                )
                obs_liq = "Desconto de 2% obtido por pagamento pontual ao fornecedor."

            with relogio_simulado(_dt_utc(dt_pag, 16, 0)):
                self.fin_svc.liquidar_titulo(
                    session,
                    gerente,
                    lanc.id,
                    LiquidacaoTituloDTO(
                        valor_pago=valor_pago,
                        data_pagamento=dt_pag,
                        forma_pagamento=forma,
                        observacoes=obs_liq,
                    ),
                )

    # =========================================================================
    # ETAPA 4 — FILA VIVA HOJE E CALIBRAGEM DE ALERTAS DE ESTOQUE
    # =========================================================================

    def _criar_fila_viva_atual(
        self,
        session: Session,
        *,
        hoje: date,
        admin: Usuario,
        gerente: Usuario,
        atd_lucas: Usuario,
        atd_camila: Usuario,
        mec_rafael: Usuario,
        mec_diego: Usuario,
        fornecedores: dict[str, Fornecedor],
        clientes: list[Cliente],
        bikes_por_cliente: dict[uuid.UUID, list[BicicletaCliente]],
        servicos: dict[str, Servico],
        produtos: dict[str, Produto],
    ) -> None:
        # 1. Duas compras ABERTA aguardando recebimento ao vivo
        with relogio_simulado(_dt_utc(hoje - timedelta(days=1), 11, 0)):
            self.cmp_svc.criar_pedido_compra(
                session,
                gerente,
                CompraWriteDTO(
                    fornecedor_id=fornecedores["pecas"].id,
                    numero_nota=None,
                    data_emissao=hoje - timedelta(days=1),
                    observacoes="Pedido de reposição de itens críticos aguardando transportadora.",
                    itens=[
                        ItemCompraWriteDTO(produto_id=produtos["CAS-SHM-12V"].id, quantidade=4, custo_unitario=Decimal("415.00")),
                        ItemCompraWriteDTO(produto_id=produtos["PAS-SHM-RES"].id, quantidade=12, custo_unitario=Decimal("34.50")),
                    ],
                ),
            )
            self.cmp_svc.criar_pedido_compra(
                session,
                gerente,
                CompraWriteDTO(
                    fornecedor_id=fornecedores["quimicos"].id,
                    numero_nota=None,
                    data_emissao=hoje - timedelta(days=1),
                    observacoes="Reposição programada de insumos da oficina.",
                    itens=[
                        ItemCompraWriteDTO(produto_id=produtos["INS-GRAX-500"].id, quantidade=4, custo_unitario=Decimal("57.00")),
                        ItemCompraWriteDTO(produto_id=produtos["INS-OLEO-MIN"].id, quantidade=3, custo_unitario=Decimal("116.00")),
                    ],
                ),
            )

        # 2. Três orçamentos de venda em aberto (prontos para faturar na apresentação)
        with relogio_simulado(_dt_utc(hoje, 9, 40)):
            for i, (atd, cli_idx, sku_orc) in enumerate(
                [
                    (atd_lucas, 0, "BIKE-CAL-29"),
                    (atd_camila, 2, "CAP-ABS-MIPS"),
                    (atd_lucas, 4, "PNEU-29-225"),
                ]
            ):
                prod = session.get(Produto, produtos[sku_orc].id)
                if prod is None:
                    continue
                self.ven_svc.criar_orcamento(
                    session,
                    atd,
                    VendaOrcamentoWriteDTO(
                        cliente_id=clientes[cli_idx].id,
                        vendedor_id=atd.id,
                        desconto=Decimal("0.00"),
                        observacoes=f"Orçamento #{i + 1} aguardando retorno do cliente no balcão.",
                        itens=[ItemVendaWriteDTO(produto_id=prod.id, quantidade=1)],
                    ),
                )

        # 3. Quatro Ordens de Serviço vivas (1 em cada estágio ativo: ABERTA, AGUARDANDO_APROVACAO, EM_MANUTENCAO, PRONTA)
        # 3a. ABERTA
        with relogio_simulado(_dt_utc(hoje, 8, 50)):
            c0 = clientes[14]
            self.os_svc.abrir_os(
                session,
                atd_lucas,
                AberturaOSDTO(
                    cliente_id=c0.id,
                    bicicleta_id=bikes_por_cliente[c0.id][0].id,
                    mecanico_id=mec_rafael.id,
                    problema_relatado="Barulho no cubo traseiro e regulagem geral de marchas.",
                    previsao_entrega=_dt_utc(hoje + timedelta(days=2), 18, 0),
                ),
            )

        # 3b. AGUARDANDO_APROVACAO
        with relogio_simulado(_dt_utc(hoje - timedelta(days=1), 14, 0)):
            c1 = clientes[15]
            os_ag = self.os_svc.abrir_os(
                session,
                atd_camila,
                AberturaOSDTO(
                    cliente_id=c1.id,
                    bicicleta_id=bikes_por_cliente[c1.id][0].id,
                    mecanico_id=mec_diego.id,
                    problema_relatado="Freio dianteiro falhando e folga na direção.",
                    previsao_entrega=_dt_utc(hoje + timedelta(days=1), 18, 0),
                ),
            )
        with relogio_simulado(_dt_utc(hoje - timedelta(days=1), 16, 15)):
            self.os_svc.atualizar_dados_tecnicos(
                session,
                mec_diego,
                os_ag.id,
                AtualizarDiagnosticoOSDTO(
                    diagnostico_tecnico="Necessária sangria completa e troca de pastilhas."
                ),
            )
            self.os_svc.adicionar_servico(
                session, mec_diego, os_ag.id,
                ItemServicoOSWriteDTO(servico_id=servicos["SRV-FRE-001"].id, quantidade=1),
            )
            self.os_svc.adicionar_peca(
                session, mec_diego, os_ag.id,
                ItemPecaOSWriteDTO(produto_id=produtos["PAS-SHM-RES"].id, quantidade=1),
            )
            self.os_svc.enviar_para_aprovacao(
                session, mec_diego, os_ag.id,
                TransicaoStatusOSDTO(observacao="Aguardando aprovação do cliente."),
            )

        # 3c. EM_MANUTENCAO (peças já baixadas!)
        with relogio_simulado(_dt_utc(hoje - timedelta(days=1), 10, 0)):
            c2 = clientes[16]
            os_man = self.os_svc.abrir_os(
                session,
                atd_lucas,
                AberturaOSDTO(
                    cliente_id=c2.id,
                    bicicleta_id=bikes_por_cliente[c2.id][0].id,
                    mecanico_id=mec_rafael.id,
                    problema_relatado="Revisão completa com troca de corrente 12v.",
                    previsao_entrega=_dt_utc(hoje, 18, 0),
                ),
            )
        with relogio_simulado(_dt_utc(hoje - timedelta(days=1), 11, 30)):
            self.os_svc.adicionar_servico(
                session, mec_rafael, os_man.id,
                ItemServicoOSWriteDTO(servico_id=servicos["SRV-REV-002"].id, quantidade=1),
            )
            prod_cor = session.get(Produto, produtos["COR-SHM-12V"].id)
            if prod_cor and prod_cor.estoque_atual >= 1:
                self.os_svc.adicionar_peca(
                    session, mec_rafael, os_man.id,
                    ItemPecaOSWriteDTO(produto_id=prod_cor.id, quantidade=1),
                )
            self.os_svc.enviar_para_aprovacao(
                session, mec_rafael, os_man.id, TransicaoStatusOSDTO()
            )
        with relogio_simulado(_dt_utc(hoje, 8, 30)):
            self.os_svc.aprovar_e_iniciar_manutencao(
                session, atd_lucas, os_man.id,
                TransicaoStatusOSDTO(observacao="Cliente aprovou na manhã de hoje; em bancada."),
            )

        # 3d. PRONTA (pronta para o atendente entregar, faturar e baixar PDF ao vivo!)
        with relogio_simulado(_dt_utc(hoje - timedelta(days=2), 9, 0)):
            c3 = clientes[17]
            os_pr = self.os_svc.abrir_os(
                session,
                atd_camila,
                AberturaOSDTO(
                    cliente_id=c3.id,
                    bicicleta_id=bikes_por_cliente[c3.id][0].id,
                    mecanico_id=mec_rafael.id,
                    problema_relatado="Alinhamento de roda e revisão preventiva completa.",
                    previsao_entrega=_dt_utc(hoje, 17, 0),
                ),
            )
        with relogio_simulado(_dt_utc(hoje - timedelta(days=2), 11, 0)):
            self.os_svc.atualizar_dados_tecnicos(
                session, mec_rafael, os_pr.id,
                AtualizarDiagnosticoOSDTO(
                    diagnostico_tecnico="Roda centrada no alinhador e revisão completa executada."
                ),
            )
            self.os_svc.adicionar_servico(
                session, mec_rafael, os_pr.id,
                ItemServicoOSWriteDTO(servico_id=servicos["SRV-REV-001"].id, quantidade=1),
            )
            self.os_svc.adicionar_servico(
                session, mec_rafael, os_pr.id,
                ItemServicoOSWriteDTO(servico_id=servicos["SRV-ROD-001"].id, quantidade=1),
            )
            prod_cam = session.get(Produto, produtos["CAM-29-PRST"].id)
            if prod_cam and prod_cam.estoque_atual >= 1:
                self.os_svc.adicionar_peca(
                    session, mec_rafael, os_pr.id,
                    ItemPecaOSWriteDTO(produto_id=prod_cam.id, quantidade=1),
                )
            self.os_svc.enviar_para_aprovacao(
                session, mec_rafael, os_pr.id, TransicaoStatusOSDTO()
            )
        with relogio_simulado(_dt_utc(hoje - timedelta(days=1), 9, 30)):
            self.os_svc.aprovar_e_iniciar_manutencao(
                session, atd_camila, os_pr.id, TransicaoStatusOSDTO()
            )
        with relogio_simulado(_dt_utc(hoje - timedelta(days=1), 14, 10)):
            self.os_svc.concluir_manutencao(
                session, mec_rafael, os_pr.id,
                TransicaoStatusOSDTO(observacao="Pronta e higienizada para retirada no balcão."),
            )

        # Garante uso do admin em 1 registro de auditoria (ajuste rápido se necessário)
        _ = admin

    def _calibrar_alertas_estoque(
        self,
        session: Session,
        *,
        hoje: date,
        gerente: Usuario,
        produtos: dict[str, Produto],
    ) -> None:
        """
        Garante que o catálogo possua ao menos 2 itens em Ponto de Reposição (<= mínimo)
        e 1 item com saldo zerado para validação imediata dos alertas de Estoque e Compras.
        """
        alvos = [
            ("FAR-USB-800", 0, "Transferência de unidade de vitrine para demonstração/garantia."),
            ("CAS-SHM-12V", 2, "Ajuste de contagem física — prateleira em ponto de reposição."),
            ("INS-OLEO-MIN", 1, "Separação de frasco aberto para uso técnico na bancada."),
        ]
        with relogio_simulado(_dt_utc(hoje, 10, 5)):
            for sku, saldo_alvo, motivo in alvos:
                prod = session.get(Produto, produtos[sku].id)
                if prod is None or prod.estoque_atual <= saldo_alvo:
                    continue
                diferenca = prod.estoque_atual - saldo_alvo
                self.est_svc.registrar_ajuste_inventario(
                    session,
                    gerente,
                    AjusteInventarioWriteDTO(
                        produto_id=prod.id,
                        tipo="AJUSTE_SAIDA",
                        quantidade=diferenca,
                        motivo=motivo,
                    ),
                )

    def _montar_resultado(
        self,
        session: Session,
        *,
        ja_populado: bool,
        usuarios_garantidos: int,
    ) -> ResultadoSeedHistorico:
        return ResultadoSeedHistorico(
            ja_populado=ja_populado,
            usuarios_garantidos=usuarios_garantidos,
            clientes=int(session.execute(select(func.count(Cliente.id))).scalar_one()),
            bicicletas=int(session.execute(select(func.count(BicicletaCliente.id))).scalar_one()),
            fornecedores=int(session.execute(select(func.count(Fornecedor.id))).scalar_one()),
            produtos=int(session.execute(select(func.count(Produto.id))).scalar_one()),
            servicos=int(session.execute(select(func.count(Servico.id))).scalar_one()),
            compras=int(session.execute(select(func.count(Compra.id))).scalar_one()),
            vendas=int(session.execute(select(func.count(Venda.id))).scalar_one()),
            ordens_servico=int(session.execute(select(func.count(OrdemServico.id))).scalar_one()),
            movimentacoes_estoque=int(
                session.execute(select(func.count(MovimentacaoEstoque.id))).scalar_one()
            ),
            lancamentos_financeiros=int(
                session.execute(select(func.count(LancamentoFinanceiro.id))).scalar_one()
            ),
        )
