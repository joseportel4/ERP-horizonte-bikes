#!/usr/bin/env python3
"""
CLI de Bootstrap e População Histórica (6 meses) — ERP Horizonte Bikes (Fase 7 / 1ª VA).

Executa de forma idempotente contra o banco configurado (DATABASE_URL ou .streamlit/secrets.toml):
1. Garante a criação das 18 tabelas do esquema relacional (`Base.metadata.create_all`).
2. Pré-cadastra/atualiza as contas Google ADMIN informadas (ex.: aluno e professor avaliador).
3. Executa a carga histórica de 6 meses passando 100% pelos serviços de domínio (`src/services/`).

Uso:
    python scripts/popular_ambiente.py --admin-email seu-email@gmail.com --professor-email prof@ufape.edu.br
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

RAIZ_PROJETO = Path(__file__).resolve().parents[1]
if str(RAIZ_PROJETO) not in sys.path:
    sys.path.insert(0, str(RAIZ_PROJETO))

from src.config.database import get_engine, get_session_factory, verificar_conexao
from src.models import Base
from src.services.seed_historico_service import SeedHistoricoService


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Prepara o banco PostgreSQL/Supabase e popula 6 meses de histórico operacional via services."
    )
    parser.add_argument(
        "--database-url",
        default=None,
        help="URL SQLAlchemy opcional (padrão: DATABASE_URL ou .streamlit/secrets.toml).",
    )
    parser.add_argument(
        "--admin-email",
        default=os.getenv("HB_ADMIN_EMAIL"),
        help="E-mail Google do proprietário/aluno a garantir com perfil ADMIN.",
    )
    parser.add_argument(
        "--admin-nome",
        default=os.getenv("HB_ADMIN_NOME", "Administrador Horizonte Bikes"),
        help="Nome de exibição da conta ADMIN principal.",
    )
    parser.add_argument(
        "--professor-email",
        default=os.getenv("HB_PROFESSOR_EMAIL"),
        help="E-mail Google/institucional do professor avaliador (perfil ADMIN para inspeção e simulação de perfis).",
    )
    parser.add_argument(
        "--professor-nome",
        default=os.getenv("HB_PROFESSOR_NOME", "Prof. Assuero Fonseca Ximenes"),
        help="Nome de exibição da conta do professor avaliador.",
    )
    parser.add_argument(
        "--somente-schema",
        action="store_true",
        help="Apenas valida conexão e garante as 18 tabelas, sem rodar a carga histórica.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    print("[1/3] Validando conectividade com o banco de dados...")
    if not verificar_conexao(args.database_url):
        print("ERRO: Falha ao executar SELECT 1 no banco configurado.")
        return 1

    print("[2/3] Garantindo esquema relacional (18 tabelas + constraints)...")
    engine = get_engine(args.database_url)
    Base.metadata.create_all(engine)

    if args.somente_schema:
        print("Concluído (--somente-schema ativo).")
        return 0

    contas_admin: list[tuple[str, str]] = []
    if args.admin_email:
        contas_admin.append((args.admin_nome, args.admin_email))
    if args.professor_email:
        contas_admin.append((args.professor_nome, args.professor_email))

    print("[3/3] Executando bootstrap de contas e carga histórica de 6 meses via services...")
    SessionLocal = get_session_factory(args.database_url)
    svc = SeedHistoricoService()
    with SessionLocal() as session:
        res = svc.executar_carga_completa(session, contas_admin=contas_admin)

    status_carga = (
        "Carga histórica já existente (idempotente; apenas contas ADMIN sincronizadas)."
        if res.ja_populado
        else "Carga histórica de 6 meses concluída com sucesso!"
    )
    print(f"\n{status_carga}")
    print("-" * 56)
    print(f"  Contas ADMIN garantidas   : {res.usuarios_garantidos}")
    print(f"  Clientes / Bicicletas     : {res.clientes} / {res.bicicletas}")
    print(f"  Fornecedores              : {res.fornecedores}")
    print(f"  Produtos & Insumos        : {res.produtos}")
    print(f"  Serviços da Oficina       : {res.servicos}")
    print(f"  Compras                   : {res.compras}")
    print(f"  Vendas & Orçamentos       : {res.vendas}")
    print(f"  Ordens de Serviço (OS)    : {res.ordens_servico}")
    print(f"  Movimentações de Estoque  : {res.movimentacoes_estoque}")
    print(f"  Lançamentos Financeiros   : {res.lancamentos_financeiros}")
    print("-" * 56)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
