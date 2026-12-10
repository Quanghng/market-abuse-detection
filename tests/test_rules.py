"""Each rule on a hand-built DB: one case that must fire, one hard negative that must not."""
import duckdb
import pytest

from src.common import load_config, repo_path
from src.run_rules import build_alerts, run_rule


@pytest.fixture
def con():
    cfg = load_config()
    db = duckdb.connect()
    db.execute(repo_path(cfg["paths"]["schema"]).read_text(encoding="utf-8"))
    for acc, owner in [("A1", "O1"), ("A2", "O1"), ("B1", "O2"), ("B2", "O3")]:
        db.execute("INSERT INTO accounts VALUES (?, ?, 'TR', 'd', 'c')", [acc, owner])
    return db


def order(db, oid, ts, acct, side, qty, status="filled", cancel=None):
    db.execute("INSERT INTO orders VALUES (?, ?, ?, 'AAA', ?, ?, 100, ?, ?)",
               [oid, f"2026-12-01 {ts}", acct, side, qty, status, cancel and f"2026-12-01 {cancel}"])


def fill(db, n, ts, acct, side, qty=100, price=100.0):
    """Filled order O<n> plus its trade T<n> against an outside counterparty."""
    order(db, f"O{n}", ts, acct, side, qty)
    legs = [f"O{n}", None] if side == "buy" else [None, f"O{n}"]
    db.execute("INSERT INTO trades VALUES (?, ?, 'AAA', ?, ?, ?, ?)", [f"T{n}", f"2026-12-01 {ts}", *legs, qty, price])


def alerts(db, rule):
    return run_rule(db, load_config(), rule)


def test_wash_fires_across_accounts_of_one_owner_only(con):
    fill(con, 1, "10:00:00", "A1", "buy")
    fill(con, 2, "10:00:20", "A2", "sell")
    fill(con, 3, "11:00:00", "B1", "buy")   # same account both ways: day trading
    fill(con, 4, "11:00:20", "B1", "sell")
    out = alerts(con, "wash_trading")
    assert list(out["account_id"]) == ["A1"]
    assert list(out["evidence_ids"][0]) == ["O1", "O2", "T1", "T2"]


def test_wash_needs_legs_of_the_same_size(con):
    fill(con, 1, "10:00:00", "A1", "buy", 500)
    fill(con, 2, "10:00:20", "A2", "sell", 500)   # position unchanged: wash
    fill(con, 3, "11:00:00", "A1", "buy", 500)
    fill(con, 4, "11:00:20", "A2", "sell", 1200)  # different sizes: ordinary trading
    out = alerts(con, "wash_trading")
    assert len(out) == 1 and list(out["evidence_ids"][0]) == ["O1", "O2", "T1", "T2"]


def test_spoofing_needs_an_opposite_side_fill(con):
    order(con, "S1", "10:00:00", "B1", "buy", 8000, "cancelled", "10:00:05")
    order(con, "S2", "10:00:01", "B1", "buy", 8000, "cancelled", "10:00:06")  # layered
    fill(con, 1, "10:00:30", "B1", "sell")
    order(con, "N1", "11:00:00", "B2", "buy", 8000, "cancelled", "11:00:05")  # cancel/replace
    fill(con, 2, "11:00:10", "B2", "buy", 8000)
    out = alerts(con, "spoofing")
    assert list(out["account_id"]) == ["B1"]
    assert list(out["evidence_ids"][0]) == ["O1", "S1", "S2", "T1"]


def test_ramping_needs_several_trades_and_a_price_move(con):
    for i, price in enumerate([100.0, 100.4, 100.8, 101.2]):
        fill(con, i, f"10:0{i}:00", "B1", "buy", 1000, price)
    for i in range(4):  # same volume share, flat price (TWAP-like)
        fill(con, 10 + i, f"12:0{i}:00", "B2", "buy", 1000, 100.0)
    fill(con, 20, "14:00:00", "A1", "sell", 100, 100.0)
    fill(con, 21, "14:01:00", "A2", "buy", 1000, 101.0)  # two trades only
    fill(con, 22, "14:02:00", "A2", "buy", 1000, 102.0)
    out = alerts(con, "ramping")
    assert list(out["account_id"]) == ["B1"]  # overlapping windows merged into one alert
    assert {"T0", "T3"} <= set(out["evidence_ids"][0])


def test_marking_close_needs_the_closing_window_and_a_price_push(con):
    for i, price in enumerate([100.0, 100.2, 100.4, 100.6]):
        fill(con, i, f"15:5{i}:00", "B1", "buy", 1000, price)   # bunched at the close, price pushed up
    for i in range(4):
        fill(con, 10 + i, f"15:5{i}:30", "B2", "buy", 1000, 100.0)   # closing TWAP: flat price
    for i, price in enumerate([100.0, 100.4, 100.8, 101.2]):
        fill(con, 20 + i, f"11:0{i}:00", "A1", "buy", 1000, price)   # same push, mid-session: ramping
    out = alerts(con, "marking_close")
    assert list(out["account_id"]) == ["B1"]
    assert list(out["evidence_ids"][0]) == ["O0", "O1", "O2", "O3", "T0", "T1", "T2", "T3"]


def test_insider_needs_an_unusually_large_position_on_the_winning_side(con):
    con.execute("INSERT INTO events VALUES ('AAA', '2026-12-02 12:00:00', 'earnings', 2.0)")
    n = 0
    for day in range(20, 26):  # quiet history: both accounts usually net 100 shares a day
        for acct in ("B1", "B2"):
            fill(con, n, "10:00:00", acct, "buy")
            con.execute("UPDATE trades SET ts = ? WHERE trade_id = ?", [f"2026-11-{day} 10:00:00", f"T{n}"])
            n += 1
    fill(con, 100, "15:00:00", "B1", "buy", 6000)   # the day before the event
    fill(con, 101, "15:00:00", "B2", "buy", 6000)   # large but sold back: no net position
    fill(con, 102, "15:30:00", "B2", "sell", 6000)
    out = alerts(con, "insider_dealing")
    assert list(out["account_id"]) == ["B1"]
    assert list(out["evidence_ids"][0]) == ["O100", "T100"]


def test_insider_needs_trades_bigger_than_the_accounts_usual_trade(con):
    con.execute("INSERT INTO events VALUES ('AAA', '2026-12-02 12:00:00', 'earnings', 2.0)")
    n = 0
    for day in range(20, 26):  # routine history: trades of ~1,000 shares, net 100 a day
        for acct in ("B1", "B2"):
            for side, qty in (("buy", 1000), ("sell", 900)):
                fill(con, n, "10:00:00", acct, side, qty)
                con.execute("UPDATE trades SET ts = ? WHERE trade_id = ?", [f"2026-11-{day} 10:00:00", f"T{n}"])
                n += 1
    fill(con, 100, "14:00:00", "B1", "buy", 3000)  # the bet: two big trades
    fill(con, 101, "15:00:00", "B1", "buy", 3000)
    for k in range(6):  # same 6,000-share position, but in routine-size trades
        fill(con, 200 + k, f"1{k}:00:00", "B2", "buy", 1000)
    out = alerts(con, "insider_dealing")
    assert list(out["account_id"]) == ["B1"]


def test_alert_ids_and_empty_run(con):
    assert build_alerts(con, load_config()).empty
    fill(con, 1, "10:00:00", "A1", "buy")
    fill(con, 2, "10:00:20", "A2", "sell")
    assert list(build_alerts(con, load_config())["alert_id"]) == ["A-000001"]


def test_ramping_at_the_close_is_left_to_marking_close(con):
    for n, (ts, price) in enumerate([("15:51:00", 100.0), ("15:53:00", 100.5), ("15:55:00", 101.0)], 1):
        fill(con, n, ts, "A1", "buy", 1000, price)
    assert not alerts(con, "ramping").empty   # the push alone trips ramping too
    assert list(build_alerts(con, load_config())["rule"]) == ["marking_close"]
