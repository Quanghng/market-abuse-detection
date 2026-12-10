"""Random Forest baseline on the account x symbol x day features, compared with the rules at the same grain.

Fit on the tune days, scored on the test days. A row counts as flagged by the rules when an alert's
evidence holds an order of that account, symbol and day (a wash alert covers both accounts).
Labels come from feature_labels only.
"""
from __future__ import annotations

from typing import Any

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.inspection import permutation_importance

from src.common import get_conn, load_config, repo_path, setup_logging
from src.evaluate import f_score

log = setup_logging()
KEYS = ["account_id", "symbol", "day"]


def load_rows(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Features joined to labels, plus `rules_flag`: an alert's evidence holds an order of that row."""
    return con.execute("""
        WITH flagged AS (
            SELECT DISTINCT o.account_id, o.symbol, CAST(o.ts AS DATE) AS day
            FROM (SELECT unnest(evidence_ids) AS id FROM trade_alerts) e JOIN orders o ON o.order_id = e.id)
        SELECT f.*, l.split, l.is_abuse, l.abuse_type, r.day IS NOT NULL AS rules_flag
        FROM features f JOIN feature_labels l USING (account_id, symbol, day)
        LEFT JOIN flagged r USING (account_id, symbol, day)
        ORDER BY account_id, symbol, day
    """).df()


def feature_columns(rows: pd.DataFrame) -> list[str]:
    """Every column of `features` except the keys."""
    return [c for c in rows.columns if c not in KEYS + ["split", "is_abuse", "abuse_type", "rules_flag"]]


def fit(train: pd.DataFrame, cols: list[str], cfg: dict[str, Any]) -> RandomForestClassifier:
    """Random Forest on the given rows, seeded from config."""
    m = cfg["model"]
    model = RandomForestClassifier(n_estimators=m["n_estimators"], min_samples_leaf=m["min_samples_leaf"],
                                   class_weight=m["class_weight"], random_state=cfg["seed"])
    return model.fit(train[cols], train["is_abuse"])


def row_metrics(flag: pd.Series, label: pd.Series) -> dict[str, float]:
    """Precision, recall and F1 of boolean flags against boolean labels."""
    tp = int((flag & label).sum())
    precision = tp / flag.sum() if flag.sum() else float("nan")
    recall = tp / label.sum() if label.sum() else float("nan")
    return {"flagged": int(flag.sum()), "true_pos": tp, "precision": precision, "recall": recall,
            "f1": f_score(precision, recall)}


def compare(test: pd.DataFrame) -> pd.DataFrame:
    """Overall and per-abuse-type metrics of the model and the rules (recall only per type)."""
    out = []
    for name, col in [("Random Forest", "model_flag"), ("SQL rules (any rule)", "rules_flag")]:
        out.append({"detector": name, "abuse_type": "all", **row_metrics(test[col], test["is_abuse"])})
        for t in sorted(test["abuse_type"].dropna().str.split(",").explode().unique()):
            label = test["abuse_type"].fillna("").str.contains(t)
            out.append({"detector": name, "abuse_type": t, "positives": int(label.sum()),
                        "recall": (test[col] & label).sum() / label.sum()})
    return pd.DataFrame(out)


def plot_importance(imp: pd.DataFrame, path) -> None:
    """Horizontal bars: mean drop in average precision when a feature is shuffled, with std."""
    imp = imp.sort_values("mean")
    fig, ax = plt.subplots(figsize=(7, 5))
    ax.barh(imp["feature"], imp["mean"], xerr=imp["std"], color="#2a78d6", ecolor="#555555")
    ax.set_xlabel("drop in average precision when the feature is shuffled (test days)")
    ax.set_title("Random Forest: permutation importance", loc="left", fontsize=12)
    ax.grid(axis="x", alpha=0.25)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=120)
    plt.close(fig)


def main() -> None:
    """Train, score both detectors on the test days, write model_metrics.csv and feature_importance.png."""
    cfg = load_config()
    with get_conn() as con:
        rows = load_rows(con)
    if rows.empty:
        raise SystemExit("features is empty: run `python -m src.features` first")
    cols = feature_columns(rows)
    train, test = rows[rows["split"] == "tune"], rows[rows["split"] == "test"].copy()
    model = fit(train, cols, cfg)
    test["model_flag"] = model.predict_proba(test[cols])[:, 1] >= cfg["model"]["threshold"]
    metrics = compare(test)

    pi = permutation_importance(model, test[cols], test["is_abuse"], scoring="average_precision",
                                n_repeats=cfg["model"]["permutation_repeats"], random_state=cfg["seed"])
    imp = pd.DataFrame({"feature": cols, "mean": pi.importances_mean, "std": pi.importances_std})

    out, docs = repo_path(cfg["paths"]["output_dir"]), repo_path(cfg["paths"]["docs_dir"])
    metrics.to_csv(out / "model_metrics.csv", index=False)
    imp.sort_values("mean", ascending=False).to_csv(out / "feature_importance.csv", index=False)
    plot_importance(imp, docs / "feature_importance.png")
    log.info("train %d rows (%d positive), test %d rows (%d positive)", len(train), train["is_abuse"].sum(),
             len(test), test["is_abuse"].sum())
    log.info("test split, account x symbol x day grain\n%s", metrics.to_string(index=False, float_format="%.2f"))
    log.info("permutation importance (test split)\n%s",
             imp.sort_values("mean", ascending=False).to_string(index=False, float_format="%.4f"))


if __name__ == "__main__":
    main()
