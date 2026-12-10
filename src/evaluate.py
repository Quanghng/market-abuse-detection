"""Score trade_alerts against the planted cases and plot precision/recall for key thresholds.

Split by day: the first evaluation.tune_days days are for tuning, the rest give the reported metrics.
An alert belongs to the day of its last trade or cancel, a planted case to the day of its last entity.
"""
from __future__ import annotations

import copy
from datetime import date
from typing import Any

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

from src.common import get_conn, load_config, repo_path, setup_logging
from src.run_rules import rule_alerts

log = setup_logging()
CURVES = {"precision": ("#2a78d6", "o"), "recall": ("#eb6834", "s")}  # marker too: not colour alone


def load_truth(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Planted entities with the day their case ends."""
    return con.execute("""
        SELECT g.entity_id, g.abuse_type, g.case_id,
               CAST(max(e.ts) OVER (PARTITION BY g.case_id) AS DATE) AS case_day
        FROM ground_truth g
        JOIN (SELECT order_id AS id, ts FROM orders UNION ALL SELECT trade_id, ts FROM trades) e
          ON e.id = g.entity_id
    """).df()


def split_days(con: duckdb.DuckDBPyConnection, tune_days: int) -> dict[str, set[date]]:
    """Trading days of the tune and test splits."""
    days = [r[0] for r in con.execute("SELECT DISTINCT CAST(ts AS DATE) AS d FROM trades ORDER BY d").fetchall()]
    return {"tune": set(days[:tune_days]), "test": set(days[tune_days:])}


def f_score(precision: float, recall: float, beta: float = 1.0) -> float:
    """F-beta; 0 when nothing was found (or there were no alerts)."""
    if not precision > 0 or not recall > 0:
        return 0.0
    return (1 + beta**2) * precision * recall / (beta**2 * precision + recall)


def score(alerts: pd.DataFrame, truth: pd.DataFrame, rule: str, days: set[date]) -> dict[str, float]:
    """Precision over the split's alerts; recall over the split's cases (hit by any alert of the rule)."""
    planted = truth[truth["abuse_type"] == rule]
    case_of = dict(zip(planted["entity_id"], planted["case_id"]))
    hits = [{case_of[i] for i in ids if i in case_of} for ids in alerts["evidence_ids"]]
    in_split = [h for h, end in zip(hits, alerts["ts_end"]) if end.date() in days]
    cases = set(planted.loc[planted["case_day"].map(lambda d: d.date() in days), "case_id"])
    found = cases & set().union(*hits)
    tp = sum(bool(h) for h in in_split)
    precision = tp / len(in_split) if in_split else float("nan")
    recall = len(found) / len(cases) if cases else float("nan")
    return {"alerts": len(in_split), "true_alerts": tp, "cases": len(cases), "cases_found": len(found),
            "precision": precision, "recall": recall, "f1": f_score(precision, recall)}


def sweep(con: duckdb.DuckDBPyConnection, cfg: dict[str, Any], truth: pd.DataFrame, days: set[date]) -> pd.DataFrame:
    """Re-run a rule for each value of each swept threshold, scored on `days`."""
    rows = []
    for key, values in cfg["evaluation"]["sweeps"].items():
        rule, param = key.split(".")
        for value in values:
            trial = copy.deepcopy(cfg)
            trial["rules"][rule][param] = value
            rows.append({"rule": rule, "param": param, "value": value,
                         **score(rule_alerts(con, trial, rule), truth, rule, days)})
    return pd.DataFrame(rows)


def plot(sweeps: pd.DataFrame, cfg: dict[str, Any], path) -> None:
    """One small panel per swept threshold, with the configured value marked."""
    groups = list(sweeps.groupby(["rule", "param"], sort=False))
    ncols = 3
    nrows = -(-len(groups) // ncols)
    fig, axes = plt.subplots(nrows, ncols, figsize=(4 * ncols, 3.2 * nrows), squeeze=False, sharey=True)
    for ax, ((rule, param), g) in zip(axes.flat, groups):
        x = range(len(g))  # evenly spaced: the tested values are not
        for metric, (colour, marker) in CURVES.items():
            ax.plot(x, g[metric], color=colour, marker=marker, linewidth=2, label=metric)
        ax.set_xticks(x, [f"{v:g}" for v in g["value"]])
        ax.axvline(list(g["value"]).index(cfg["rules"][rule][param]), color="#888888", linestyle="--", linewidth=1)
        ax.set_title(rule.replace("_", " "), fontsize=11)
        ax.set_xlabel(param)
        ax.set_ylim(-0.05, 1.05)
        ax.grid(axis="y", alpha=0.25)
        ax.spines[["top", "right"]].set_visible(False)
    for ax in list(axes.flat)[len(groups):]:
        ax.set_visible(False)
    fig.legend(*axes[0, 0].get_legend_handles_labels(), loc="upper right", ncols=2, frameon=False)
    fig.suptitle("Precision and recall by threshold, tuning days only (dashed line = value in config.yaml)",
                 x=0.01, ha="left", fontsize=12)
    fig.tight_layout(rect=(0, 0, 1, 0.95))
    fig.savefig(path, dpi=120)
    plt.close(fig)


def main() -> None:
    """Write metrics.csv, threshold_sweeps.csv and threshold_curves.png, and log the results."""
    cfg = load_config()
    with get_conn() as con:
        alerts = con.execute("SELECT * FROM trade_alerts").df()
        if alerts.empty:
            raise SystemExit("trade_alerts is empty: run `python -m src.run_rules` first")
        truth = load_truth(con)
        splits = split_days(con, cfg["evaluation"]["tune_days"])
        metrics = pd.DataFrame([
            {"split": split, "rule": rule, **score(alerts[alerts["rule"] == rule], truth, rule, days)}
            for split, days in splits.items() for rule in cfg["rules"]])
        sweeps = sweep(con, cfg, truth, splits["tune"])

    out, docs = repo_path(cfg["paths"]["output_dir"]), repo_path(cfg["paths"]["docs_dir"])
    metrics.to_csv(out / "metrics.csv", index=False)
    sweeps.to_csv(out / "threshold_sweeps.csv", index=False)
    plot(sweeps, cfg, docs / "threshold_curves.png")
    for split, days in splits.items():
        log.info("%s split (%s to %s)\n%s", split, min(days), max(days),
                 metrics[metrics["split"] == split].drop(columns="split").to_string(index=False, float_format="%.2f"))
    log.info("sweeps (tune split)\n%s", sweeps.to_string(index=False, float_format="%.2f"))
    beta = cfg["evaluation"]["suggest_beta"]
    for (rule, param), g in sweeps.groupby(["rule", "param"], sort=False):
        fb = g.apply(lambda r: f_score(r["precision"], r["recall"], beta), axis=1)
        log.info("suggestion (config.yaml is not changed): %s.%s best F%g at %g, configured %g",
                 rule, param, beta, g.loc[fb.idxmax(), "value"], cfg["rules"][rule][param])


if __name__ == "__main__":
    main()
