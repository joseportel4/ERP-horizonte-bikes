from __future__ import annotations

import os
import tomllib
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Iterator, Optional

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

PROJECT_ROOT = Path(__file__).resolve().parents[2]
SECRETS_FILE = PROJECT_ROOT / ".streamlit" / "secrets.toml"


def normalizar_database_url(url: str) -> str:
    """Garante o uso do driver psycopg v3 em URLs PostgreSQL coladas do Supabase."""
    url_limpa = url.strip()
    if url_limpa.startswith("postgres://"):
        return "postgresql+psycopg://" + url_limpa[len("postgres://") :]
    if url_limpa.startswith("postgresql://"):
        return "postgresql+psycopg://" + url_limpa[len("postgresql://") :]
    return url_limpa


def obter_database_url() -> str:
    """
    Resolve a URL do banco na seguinte ordem de prioridade:
    1. Variável de ambiente DATABASE_URL (útil em testes/CI/scripts)
    2. Arquivo local .streamlit/secrets.toml ([database].url)
    3. st.secrets no ambiente Streamlit Community Cloud
    """
    env_url = os.getenv("DATABASE_URL")
    if env_url:
        return normalizar_database_url(env_url)

    if SECRETS_FILE.exists():
        with SECRETS_FILE.open("rb") as f:
            dados = tomllib.load(f)
        url_toml = dados.get("database", {}).get("url")
        if url_toml:
            return normalizar_database_url(url_toml)

    try:
        import streamlit as st

        url_st = st.secrets["database"]["url"]
        if url_st:
            return normalizar_database_url(str(url_st))
    except Exception:
        pass

    raise RuntimeError(
        "URL do banco de dados não configurada. Defina DATABASE_URL ou configure "
        "[database].url em .streamlit/secrets.toml."
    )


def _construir_engine(database_url: str) -> Engine:
    """
    Constrói o Engine SQLAlchemy.
    Para PostgreSQL/Supabase Pooler (porta 6543 - Transaction Mode), desativa
    prepared statements automáticos do psycopg3 (prepare_threshold=None) e
    mantém pool enxuto para não esgotar conexões no Streamlit Community Cloud.
    """
    url_normalizada = normalizar_database_url(database_url)

    if url_normalizada.startswith("postgresql"):
        return create_engine(
            url_normalizada,
            pool_pre_ping=True,
            pool_size=4,
            max_overflow=4,
            pool_recycle=1800,
            connect_args={"prepare_threshold": None},
        )

    return create_engine(url_normalizada, future=True)


@lru_cache(maxsize=2)
def _criar_engine_lru(database_url: str) -> Engine:
    return _construir_engine(database_url)


_ST_CACHE_ENGINE_FN = None


def _obter_engine_streamlit(database_url: str) -> Optional[Engine]:
    """
    Quando executando dentro do servidor Streamlit, gerencia o Engine via
    `st.cache_resource` (conforme diretriz de arquitetura para evitar vazamento
    de conexões entre reruns no Streamlit Community Cloud).
    """
    global _ST_CACHE_ENGINE_FN
    try:
        import streamlit as st
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        if get_script_run_ctx() is None:
            return None

        if _ST_CACHE_ENGINE_FN is None:

            @st.cache_resource(show_spinner=False)
            def _cache_engine_st(url_cache: str) -> Engine:
                return _construir_engine(url_cache)

            _ST_CACHE_ENGINE_FN = _cache_engine_st

        return _ST_CACHE_ENGINE_FN(database_url)
    except Exception:
        return None


def criar_engine_cacheado(database_url: str) -> Engine:
    """
    Cria e reutiliza o Engine SQLAlchemy via `st.cache_resource` no runtime
    Streamlit ou `lru_cache` em scripts CLI e suíte pytest.
    """
    url_normalizada = normalizar_database_url(database_url)
    engine_st = _obter_engine_streamlit(url_normalizada)
    if engine_st is not None:
        return engine_st
    return _criar_engine_lru(url_normalizada)


def get_engine(database_url: Optional[str] = None) -> Engine:
    """Retorna o Engine ativo para a URL informada ou configurada no ambiente."""
    url = normalizar_database_url(database_url) if database_url else obter_database_url()
    return criar_engine_cacheado(url)


def get_session_factory(database_url: Optional[str] = None) -> sessionmaker[Session]:
    """Retorna uma fábrica de sessões (expire_on_commit=False para uso limpo entre camadas)."""
    engine = get_engine(database_url)
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


@contextmanager
def transacao_atomica(session: Session) -> Iterator[Session]:
    """
    Garante execução atômica (COMMIT em sucesso / ROLLBACK em erro), mesmo quando
    consultas prévias na mesma Session já tiverem acionado o autobegin do SQLAlchemy 2.0.
    """
    if not session.in_transaction():
        with session.begin():
            yield session
    else:
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise


def verificar_conexao(database_url: Optional[str] = None) -> bool:
    """Executa um SELECT 1 rápido para validar conectividade com o banco."""
    engine = get_engine(database_url)
    with engine.connect() as conn:
        resultado = conn.execute(text("SELECT 1")).scalar_one()
    return resultado == 1
