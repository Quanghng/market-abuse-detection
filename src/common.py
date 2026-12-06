"""Shared helpers: config loading, DuckDB connection with schema applied, logging."""
from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Any

import duckdb
import yaml

ROOT = Path(__file__).resolve().parent.parent


@lru_cache(maxsize=1)
def load_config(path: Path = ROOT / "config.yaml") -> dict[str, Any]:
    """Load config.yaml (cached; treat the result as read-only)."""
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def repo_path(relative: str) -> Path:
    """Resolve a config path relative to the repository root."""
    return ROOT / relative


def get_conn(db_path: Path | None = None) -> duckdb.DuckDBPyConnection:
    """Open the surveillance DB (default from config) and apply the idempotent schema."""
    cfg = load_config()
    db_path = db_path or repo_path(cfg["paths"]["db"])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(db_path))
    conn.execute(repo_path(cfg["paths"]["schema"]).read_text(encoding="utf-8"))
    return conn


def setup_logging() -> logging.Logger:
    """Configure root logging once and return the pipeline logger."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return logging.getLogger("surveillance")


if __name__ == "__main__":
    log = setup_logging()
    with get_conn() as con:
        tables = [r[0] for r in con.execute("SELECT table_name FROM information_schema.tables ORDER BY 1").fetchall()]
    log.info("DB %s ready with %d tables: %s", load_config()["paths"]["db"], len(tables), ", ".join(tables))
