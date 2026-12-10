"""Build the account x symbol x day feature table and, separately, its ground-truth labels."""
from __future__ import annotations

from typing import Any

import duckdb
import pandas as pd

from src.common import get_conn, load_config, repo_path, setup_logging
from src.evaluate import split_days

log = setup_logging()


def _sql(cfg: dict[str, Any], key: str) -> str:
    return repo_path(cfg["paths"][key]).read_text(encoding="utf-8")


def build_features(con: duckdb.DuckDBPyConnection, cfg: dict[str, Any]) -> pd.DataFrame:
    """Behaviour features per account, symbol and day (sql/features.sql never reads ground_truth)."""
    return con.execute(_sql(cfg, "features_sql"), cfg["features"]).df()


def build_labels(con: duckdb.DuckDBPyConnection, cfg: dict[str, Any]) -> pd.DataFrame:
    """Planted-abuse label and tune/test split for the same keys as the features."""
    labels = con.execute(_sql(cfg, "labels_sql")).df()
    tune = split_days(con, cfg["evaluation"]["tune_days"])["tune"]
    labels.insert(3, "split", ["tune" if d in tune else "test" for d in labels["day"].dt.date])
    return labels


def replace(con: duckdb.DuckDBPyConnection, table: str, df: pd.DataFrame) -> None:
    """Replace a table's rows with df."""
    con.execute(f"DELETE FROM {table}")
    con.register("df", df)
    con.execute(f"INSERT INTO {table} BY NAME SELECT * FROM df")


def main() -> None:
    """Rebuild features and feature_labels; log row counts and label balance per split."""
    cfg = load_config()
    with get_conn() as con:
        replace(con, "features", build_features(con, cfg))
        replace(con, "feature_labels", build_labels(con, cfg))
        balance = con.execute("""
            SELECT split, count(*) AS n_rows, sum(CAST(is_abuse AS INT)) AS positives
            FROM feature_labels GROUP BY split ORDER BY split DESC
        """).fetchall()
    for split, rows, pos in balance:
        log.info("%-4s %6d rows, %4d positive (%.2f %%)", split, rows, pos, 100 * pos / rows)


if __name__ == "__main__":
    main()
