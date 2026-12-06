"""Phase 1 checks: schema matches README section 4, config and Makefile are complete."""
import re

from src.common import ROOT, get_conn, load_config

# README section 4 key columns, plus the detection/linking tables.
EXPECTED = {
    "market_bars": {"symbol", "ts", "open", "high", "low", "close", "volume"},
    "accounts": {"account_id", "beneficial_owner_id", "trader_id", "desk", "client_type"},
    "orders": {"order_id", "ts", "account_id", "symbol", "side", "qty", "limit_price", "status", "cancel_ts"},
    "trades": {"trade_id", "ts", "symbol", "buy_order_id", "sell_order_id", "qty", "price"},
    "messages": {"message_id", "ts", "sender_trader_id", "recipient_trader_id", "channel", "text"},
    "events": {"symbol", "ts", "event_type", "price_move_pct"},
    "ground_truth": {"entity_id", "entity_type", "abuse_type", "case_id"},
    "trade_alerts": {"alert_id", "rule", "account_id", "symbol", "ts_start", "ts_end", "score", "evidence_ids", "status"},
    "comms_classifications": {"message_id", "detector", "label", "symbols_mentioned", "confidence", "reason"},
    "comms_alerts": {"alert_id", "detector", "message_id", "label", "confidence", "status"},
    "llm_cache": {"msg_hash", "prompt_version", "model", "response_json"},
    "cases": {"case_id", "comms_alert_id", "trader_id", "symbol", "priority_score", "status"},
    "case_evidence": {"case_id", "entity_type", "entity_id"},
}


def test_schema_creates_all_tables_and_is_idempotent(tmp_path):
    db = tmp_path / "t.duckdb"
    get_conn(db).close()
    with get_conn(db) as con:  # second run must not fail
        cols = con.execute("SELECT table_name, column_name FROM information_schema.columns").fetchall()
    found: dict[str, set[str]] = {}
    for table, col in cols:
        found.setdefault(table, set()).add(col)
    for table, expected_cols in EXPECTED.items():
        assert table in found, f"missing table {table}"
        assert expected_cols <= found[table], f"{table} missing {expected_cols - found[table]}"


def test_config_has_every_section_and_rule_threshold():
    cfg = load_config()
    for key in ["seed", "paths", "market", "desk", "planted", "hard_negatives", "messages",
                "rules", "llm", "keyword_baseline", "linking", "evaluation", "export"]:
        assert key in cfg, f"config missing {key}"
    assert set(cfg["rules"]) == {"wash_trading", "spoofing", "ramping"}
    assert cfg["llm"]["temperature"] == 0
    assert 0 < cfg["evaluation"]["tune_days"] < 5


def test_makefile_has_required_targets():
    targets = set(re.findall(r"^([a-z]+):", (ROOT / "Makefile").read_text(), re.M))
    assert {"data", "detect", "link", "evaluate", "test", "all"} <= targets
