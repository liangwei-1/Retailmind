from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from urllib.parse import quote_plus


@dataclass(frozen=True)
class Settings:
    root_dir: Path
    data_dir: Path
    app_dir: Path
    host: str = "127.0.0.1"
    port: int = 8000
    llm_base_url: str = "https://api.deepseek.com/v1"
    llm_model: str = "deepseek-chat"
    vector_backend: str = "qdrant"
    chroma_dir: Path | None = None
    embedding_backend: str = "bge-m3"
    embedding_model: str = "BAAI/bge-m3"
    reranker_backend: str = "bge-reranker"
    reranker_model: str = "BAAI/bge-reranker-v2-m3"
    database_url: str = ""
    redis_url: str = ""
    orchestration_mode: str = "langgraph"


def get_settings() -> Settings:
    root_dir = Path(__file__).resolve().parents[2]
    chroma_dir = Path(os.environ.get("RETAILMIND_CHROMA_DIR", root_dir / ".retailmind" / "chroma"))
    app_dir = Path(os.environ.get("RETAILMIND_APP_DIR", root_dir / "frontend"))
    database_url = os.environ.get("RETAILMIND_DATABASE_URL", "").strip()
    if not database_url and _bool_env("RETAILMIND_MYSQL_ENABLED", False):
        mysql_user = quote_plus(os.environ.get("RETAILMIND_MYSQL_USER", "retailmind"))
        mysql_password = quote_plus(os.environ.get("RETAILMIND_MYSQL_PASSWORD", "retailmind123"))
        mysql_host = os.environ.get("RETAILMIND_MYSQL_HOST", "127.0.0.1")
        mysql_port = os.environ.get("RETAILMIND_MYSQL_PORT", "3306")
        mysql_database = os.environ.get("RETAILMIND_MYSQL_DATABASE", "retailmind")
        database_url = (
            f"mysql+pymysql://{mysql_user}:{mysql_password}@"
            f"{mysql_host}:{mysql_port}/{mysql_database}?charset=utf8mb4"
        )
    redis_url = os.environ.get("RETAILMIND_REDIS_URL", "").strip()
    if not redis_url and _bool_env("RETAILMIND_REDIS_ENABLED", False):
        redis_host = os.environ.get("RETAILMIND_REDIS_HOST", "127.0.0.1")
        redis_port = os.environ.get("RETAILMIND_REDIS_PORT", "6379")
        redis_db = os.environ.get("RETAILMIND_REDIS_DB", "0")
        redis_password = os.environ.get("RETAILMIND_REDIS_PASSWORD", "").strip()
        auth = f":{quote_plus(redis_password)}@" if redis_password else ""
        redis_url = f"redis://{auth}{redis_host}:{redis_port}/{redis_db}"
    return Settings(
        root_dir=root_dir,
        data_dir=root_dir / "data",
        app_dir=app_dir,
        llm_base_url=os.environ.get("RETAILMIND_LLM_BASE_URL", "https://api.deepseek.com/v1"),
        llm_model=os.environ.get("RETAILMIND_LLM_MODEL", "deepseek-chat"),
        vector_backend=os.environ.get("RETAILMIND_VECTOR_BACKEND", "qdrant"),
        chroma_dir=chroma_dir,
        embedding_backend=os.environ.get("RETAILMIND_EMBEDDING_BACKEND", "bge-m3"),
        embedding_model=os.environ.get("RETAILMIND_EMBEDDING_MODEL", "BAAI/bge-m3"),
        reranker_backend=os.environ.get("RETAILMIND_RERANKER_BACKEND", "bge-reranker"),
        reranker_model=os.environ.get("RETAILMIND_RERANKER_MODEL", "BAAI/bge-reranker-v2-m3"),
        database_url=database_url,
        redis_url=redis_url,
        orchestration_mode=os.environ.get("RETAILMIND_ORCHESTRATION_MODE", "langgraph").strip().lower()
        or "langgraph",
    )


def _bool_env(name: str, default: bool) -> bool:
    raw_value = os.environ.get(name)
    if raw_value is None:
        return default
    return raw_value.strip().lower() in {"1", "true", "yes", "on"}
