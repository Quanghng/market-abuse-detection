"""Exports: simulated review statuses, evidence rows and KPI totals on a tiny DB."""
import duckdb

from src.common import load_config, repo_path
from src.export_powerbi import build_exports


def test_review_evidence_and_kpis():
    cfg = load_config()
    con = duckdb.connect()
    con.execute(repo_path(cfg["paths"]["schema"]).read_text(encoding="utf-8"))
    for day in (1, 2):  # day 2 is the newest: stays open
        ts = f"2026-12-0{day} 10:00:30"
        con.execute("INSERT INTO orders VALUES (?, ?, 'A1', 'AAA', 'buy', 5, 100, 'filled', NULL)", [f"O{day}", ts])
        con.execute("INSERT INTO trades VALUES (?, ?, 'AAA', ?, NULL, 5, 100)", [f"T{day}", ts, f"O{day}"])
    for alert, day, order in [("A-1", 1, "O1"), ("A-2", 1, "O9"), ("A-3", 2, "O2")]:
        ids = [order, order.replace("O", "T")]
        ts = f"2026-12-0{day} 10:00:30"
        con.execute("INSERT INTO trade_alerts VALUES (?, 'spoofing', 'A1', 'AAA', ?, ?, 1, ?, 'open')",
                    [alert, ts, ts, ids])
    con.execute("INSERT INTO ground_truth VALUES ('O1', 'order', 'spoofing', 'GT-1')")
    out = build_exports(con, cfg)

    assert list(out["alerts"]["status"]) == ["escalated", "closed", "open"]
    assert list(out["alerts"]["review_source"] == "not reviewed") == [False, False, True]
    assert list(out["alert_evidence"].query("alert_id == 'A-1'")["entity_type"]) == ["order", "trade"]
    daily = out["kpi_daily"].query("rule == 'spoofing'")
    assert list(daily["raised"]) == [2, 1] and list(daily["escalated"]) == [1, 0]
    assert out["kpi_weekly"]["raised"].sum() == 3
    assert con.execute("SELECT DISTINCT status FROM trade_alerts").fetchall() == [("open",)]  # DB untouched
