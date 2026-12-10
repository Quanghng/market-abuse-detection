"""Run the SQL surveillance rules in sql/rules/ and write their hits to trade_alerts."""
from __future__ import annotations

from typing import Any

import duckdb
import pandas as pd

from src.common import get_conn, load_config, repo_path, setup_logging

log = setup_logging()


def run_rule(con: duckdb.DuckDBPyConnection, cfg: dict[str, Any], rule: str) -> pd.DataFrame:
    """Run one rule with its config thresholds bound as DuckDB parameters."""
    sql = (repo_path(cfg["paths"]["rules_dir"]) / f"{rule}.sql").read_text(encoding="utf-8")
    return con.execute(sql, cfg["rules"][rule]).df()


def rule_alerts(con: duckdb.DuckDBPyConnection, cfg: dict[str, Any], rule: str) -> pd.DataFrame:
    """Run one rule; ramping drops alerts that share evidence with a marking-the-close alert.

    A price push in the closing minutes trips both rules; the close alert names it more precisely.
    """
    alerts = run_rule(con, cfg, rule)
    if rule != "ramping" or "marking_close" not in cfg["rules"]:
        return alerts
    close_ids = set().union(*run_rule(con, cfg, "marking_close")["evidence_ids"])
    return alerts[alerts["evidence_ids"].map(close_ids.isdisjoint)]


def build_alerts(con: duckdb.DuckDBPyConnection, cfg: dict[str, Any]) -> pd.DataFrame:
    """Run every configured rule and number the alerts in time order."""
    frames = [rule_alerts(con, cfg, rule).assign(rule=rule) for rule in cfg["rules"]]
    alerts = pd.concat([f for f in frames if not f.empty] or frames[:1], ignore_index=True)
    alerts["first_id"] = alerts["evidence_ids"].map(lambda ids: ids[0])  # final tie-breaker
    alerts = alerts.sort_values(["ts_start", "rule", "account_id", "symbol", "ts_end", "first_id"])
    alerts.insert(0, "alert_id", [f"A-{i + 1:06d}" for i in range(len(alerts))])
    return alerts.drop(columns="first_id").assign(status="open").reset_index(drop=True)


def main() -> None:
    """Replace trade_alerts with the current rules' output."""
    cfg = load_config()
    with get_conn() as con:
        alerts = build_alerts(con, cfg)
        con.execute("DELETE FROM trade_alerts")
        con.register("df", alerts)
        con.execute("INSERT INTO trade_alerts BY NAME SELECT * FROM df")
    for rule in cfg["rules"]:
        log.info("%-16s %5d alerts", rule, (alerts["rule"] == rule).sum())
    log.info("total %d alerts", len(alerts))


if __name__ == "__main__":
    main()
