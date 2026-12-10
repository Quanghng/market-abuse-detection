"""Feature table: hand-checked values, and proof that no feature reads ground_truth."""
import duckdb
import pandas as pd
import pytest

from src.common import load_config, repo_path
from src.features import build_features, build_labels
from src.generate_desk import write


def empty_db() -> duckdb.DuckDBPyConnection:
    db = duckdb.connect()
    db.execute(repo_path(load_config()["paths"]["schema"]).read_text(encoding="utf-8"))
    return db


@pytest.fixture(scope="module")
def desk_db(setup):
    cfg, _, tables = setup
    db = empty_db()
    write(db, tables)
    return cfg, db


def test_features_do_not_depend_on_ground_truth(desk_db):
    cfg, db = desk_db
    assert "ground_truth" not in repo_path(cfg["paths"]["features_sql"]).read_text(encoding="utf-8")
    with_truth = build_features(db, cfg)
    labels = build_labels(db, cfg)
    assert labels["is_abuse"].any() and not labels["is_abuse"].all()
    truth = db.execute("SELECT * FROM ground_truth").df()
    db.execute("DELETE FROM ground_truth")
    try:
        pd.testing.assert_frame_equal(with_truth, build_features(db, cfg))  # labels gone, features identical
        assert not build_labels(db, cfg)["is_abuse"].any()
    finally:
        db.register("t", truth)
        db.execute("INSERT INTO ground_truth SELECT * FROM t")
    keys = ["account_id", "symbol", "day"]
    pd.testing.assert_frame_equal(with_truth[keys], labels[keys])
    assert not {"is_abuse", "abuse_type", "split"} & set(with_truth.columns)


def test_hand_built_row():
    db = empty_db()
    for acc in ("A1", "A2"):
        db.execute("INSERT INTO accounts VALUES (?, 'O1', 'TR', 'd', 'c')", [acc])
    rows = [("O1", "10:00:00", "A1", "buy", 300, "filled", None),
            ("O2", "10:00:20", "A2", "sell", 300, "filled", None),       # same owner, opposite side, 20 s
            ("O3", "10:05:00", "A1", "buy", 8000, "cancelled", "10:05:04")]  # fast cancel
    for oid, ts, acc, side, qty, status, cancel in rows:
        db.execute("INSERT INTO orders VALUES (?, ?, ?, 'AAA', ?, ?, 100, ?, ?)",
                   [oid, f"2026-12-01 {ts}", acc, side, qty, status, cancel and f"2026-12-01 {cancel}"])
    db.execute("INSERT INTO trades VALUES ('T1', '2026-12-01 10:00:00', 'AAA', 'O1', NULL, 300, 100)")
    db.execute("INSERT INTO trades VALUES ('T2', '2026-12-01 10:00:20', 'AAA', NULL, 'O2', 300, 100)")
    a1 = build_features(db, load_config()).set_index("account_id").loc["A1"]
    assert (a1["n_orders"], a1["n_trades"], a1["fast_cancels"], a1["max_order_qty"]) == (2, 1, 1, 8000)
    assert (a1["net_qty"], a1["desk_volume_share_pct"], a1["same_owner_opposite_trades"]) == (300, 50, 1)
    assert a1["cancel_ratio"] == 0.5 and a1["hours_to_next_event"] == load_config()["features"]["event_lookahead_hours"]
