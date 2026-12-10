"""Write tidy tables for Power BI to data/output/ (run `python -m src.evaluate` first).

Alert statuses in the export come from a SIMULATED analyst review that reads the planted answers:
a correct alert is `escalated`, a false one `closed`, and the newest days stay `open` (not reviewed yet).
The database is not changed and the rules never see these statuses.
"""
from __future__ import annotations

from typing import Any

import duckdb
import pandas as pd

from src.common import get_conn, load_config, repo_path, setup_logging

log = setup_logging()
REVIEW_LABEL = "simulated review (uses planted answers)"
STATUSES = ["escalated", "closed", "open"]


def review(con: duckdb.DuckDBPyConnection, cfg: dict[str, Any]) -> pd.DataFrame:
    """Alerts with their day and, if enabled, the simulated analyst status."""
    alerts = con.execute("""
        SELECT a.alert_id, a.rule, a.account_id, a.symbol, a.ts_start, a.ts_end, CAST(a.ts_end AS DATE) AS date,
               a.score, len(a.evidence_ids) AS n_evidence, a.status,
               EXISTS (SELECT 1 FROM ground_truth g WHERE g.abuse_type = a.rule
                       AND list_contains(a.evidence_ids, g.entity_id)) AS is_planted
        FROM trade_alerts a ORDER BY a.alert_id""").df()
    planted = alerts.pop("is_planted")
    alerts["review_source"] = "not reviewed"
    if cfg["export"]["simulated_review"]:
        days = [r[0] for r in con.execute("SELECT DISTINCT CAST(ts AS DATE) AS d FROM trades ORDER BY d").fetchall()]
        reviewed_days = days[:max(len(days) - cfg["export"]["review_open_days"], 0)]
        reviewed = alerts["date"].dt.date.isin(reviewed_days)
        alerts.loc[reviewed, "status"] = planted[reviewed].map({True: "escalated", False: "closed"})
        alerts.loc[reviewed, "review_source"] = REVIEW_LABEL
    return alerts


def evidence(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """One row per order, and per desk side of a trade, behind each alert."""
    return con.execute("""
        WITH e AS (SELECT alert_id, unnest(evidence_ids) AS id, evidence_ids FROM trade_alerts),
        rows AS (
            SELECT e.alert_id, 'order' AS entity_type, o.order_id AS entity_id, o.ts, o.account_id, o.symbol,
                   o.side, o.qty, o.limit_price AS price, o.status AS order_status, o.cancel_ts
            FROM e JOIN orders o ON o.order_id = e.id
            UNION ALL
            SELECT e.alert_id, 'trade', l.trade_id, l.ts, l.account_id, l.symbol,
                   l.side, l.qty, l.price, NULL, NULL
            FROM e JOIN legs l ON l.trade_id = e.id AND list_contains(e.evidence_ids, l.order_id)
        )
        SELECT *, date_trunc('minute', ts) AS minute_ts FROM rows
        ORDER BY alert_id, ts, entity_type, entity_id""").df()


def kpis(alerts: pd.DataFrame, period: str, periods: list, rules: list[str]) -> pd.DataFrame:
    """Alerts raised, escalated, closed and open per period and rule, zeros included."""
    index = pd.MultiIndex.from_product([periods, rules], names=[period, "rule"])
    counts = (alerts.groupby([period, "rule", "status"]).size().unstack("status")
              .reindex(index=index, columns=STATUSES).fillna(0).astype(int))
    counts.insert(0, "raised", counts.sum(axis=1))
    return counts.reset_index().rename_axis(columns=None)


def calendar(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """One row per trading day, with the Monday of its week."""
    return con.execute("""
        SELECT DISTINCT CAST(ts AS DATE) AS date, CAST(date_trunc('week', ts) AS DATE) AS week_start,
               dayname(ts) AS weekday
        FROM trades ORDER BY date""").df()


def build_exports(con: duckdb.DuckDBPyConnection, cfg: dict[str, Any]) -> dict[str, pd.DataFrame]:
    """All dashboard tables built from the database."""
    alerts, days, rules = review(con, cfg), calendar(con), list(cfg["rules"])
    weekly = alerts.merge(days[["date", "week_start"]], on="date")
    prices = con.execute("SELECT symbol, ts, CAST(ts AS DATE) AS date, close, volume FROM market_bars "
                         "ORDER BY symbol, ts").df()
    return {
        "alerts": alerts,
        "alert_evidence": evidence(con),
        "events": con.execute("SELECT symbol, ts, CAST(ts AS DATE) AS date, event_type, price_move_pct "
                              "FROM events ORDER BY ts, symbol").df(),
        "prices": prices,
        "accounts": con.execute("SELECT * FROM accounts ORDER BY account_id").df(),
        "dim_date": days,
        "dim_symbol": pd.DataFrame({"symbol": sorted(prices["symbol"].unique())}),
        "dim_rule": pd.DataFrame({"rule": rules, "rule_name": [r.replace("_", " ").capitalize() for r in rules]}),
        "kpi_daily": kpis(alerts, "date", list(days["date"]), rules),
        "kpi_weekly": kpis(weekly, "week_start", list(days["week_start"].unique()), rules),
    }


def main() -> None:
    """Export the database tables and the evaluation results."""
    cfg = load_config()
    out = repo_path(cfg["paths"]["output_dir"])
    results = {name: out / f"{name}.csv" for name in ("metrics", "threshold_sweeps")}
    if not all(p.exists() for p in results.values()):
        raise SystemExit("evaluation results missing: run `python -m src.evaluate` first")
    with get_conn() as con:
        tables = build_exports(con, cfg)
    if tables["alerts"].empty:
        raise SystemExit("trade_alerts is empty: run `python -m src.run_rules` first")
    tables |= {name: pd.read_csv(path) for name, path in results.items()}
    for name, df in tables.items():
        for col in ("date", "week_start"):  # plain dates, so Power BI types them as Date
            if col in df:
                df[col] = pd.to_datetime(df[col]).dt.date
        if "csv" in cfg["export"]["formats"]:
            df.to_csv(out / f"{name}.csv", index=False)
        if "parquet" in cfg["export"]["formats"]:
            df.to_parquet(out / f"{name}.parquet", index=False)
        log.info("%-17s %6d rows", name, len(df))
    log.info("alert status: %s", tables["alerts"]["status"].value_counts().to_dict())


if __name__ == "__main__":
    main()
