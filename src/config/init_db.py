from __future__ import annotations

from pathlib import Path

from src.config.database import PROJECT_ROOT, get_engine

SQL_DIR = PROJECT_ROOT / "sql"


def executar_script_sql(caminho_sql: Path) -> None:
    """Executa um arquivo .sql completo em uma transação no PostgreSQL configurado."""
    conteudo = caminho_sql.read_text(encoding="utf-8")
    engine = get_engine()
    with engine.raw_connection() as raw_conn:
        with raw_conn.cursor() as cur:
            cur.execute(conteudo)
        raw_conn.commit()


def inicializar_banco_remoto() -> None:
    """Aplica 001_schema.sql e 002_seed_base.sql no banco configurado em secrets.toml."""
    arquivos = [
        SQL_DIR / "001_schema.sql",
        SQL_DIR / "002_seed_base.sql",
    ]
    for arq in arquivos:
        print(f"Aplicando {arq.name}...")
        executar_script_sql(arq)
        print(f"Concluído: {arq.name}")


if __name__ == "__main__":
    inicializar_banco_remoto()
