"""Desk generator: deterministic, planted cases complete and internally consistent (synthetic bars, no DB)."""
import copy

import numpy as np
import pandas as pd
import pytest

from src.common import load_config
from src.generate_desk import build_desk


@pytest.fixture(scope="module")
def setup():
    cfg = copy.deepcopy(load_config())
    cfg["desk"]["n_orders"] = 6000
    days = pd.date_range("2026-11-30", periods=3, freq="D")
    rng = np.random.default_rng(0)
    rows = []
    for sym in ["AAA", "BBB", "CCC"]:
        ts = [d + pd.Timedelta(minutes=570 + k) for d in days for k in range(390)]
        close = 100 * np.exp(np.cumsum(rng.normal(0, 0.001, len(ts))))
        rows.append(pd.DataFrame({"symbol": sym, "ts": ts, "open": close, "high": close, "low": close,
                                  "close": close, "volume": 1000}))
    bars = pd.concat(rows, ignore_index=True)
    return cfg, bars, build_desk(cfg, bars)


def test_same_seed_same_data(setup):
    cfg, bars, out = setup
    again = build_desk(cfg, bars)
    for name in out:
        pd.testing.assert_frame_equal(out[name], again[name])


def test_planted_cases_match_config(setup):
    cfg, _, out = setup
    n_cases = out["ground_truth"].groupby("abuse_type")["case_id"].nunique().to_dict()
    p = cfg["planted"]
    assert n_cases == {"wash_trading": p["wash_trading"]["cases"], "spoofing": p["spoofing"]["cases"],
                       "ramping": p["ramping"]["cases"], "collusion": p["collusion"]["cases"],
                       "insider_dealing": p["insider"]["cases"]}
    assert len(out["orders"]) == cfg["desk"]["n_orders"]


def test_referential_integrity_and_statuses(setup):
    _, _, out = setup
    o, t, gt = out["orders"], out["trades"], out["ground_truth"]
    legs = pd.concat([t["buy_order_id"], t["sell_order_id"]]).dropna()
    assert legs.is_unique and set(legs) == set(o.loc[o["status"] == "filled", "order_id"])
    assert (o["cancel_ts"].notna() == (o["status"] == "cancelled")).all()
    assert (o.loc[o["status"] == "cancelled", "cancel_ts"] >= o.loc[o["status"] == "cancelled", "ts"]).all()
    ids = set(o["order_id"]) | set(t["trade_id"])
    assert set(gt["entity_id"]) <= ids


def test_insider_trades_precede_their_event_in_the_move_direction(setup):
    _, _, out = setup
    gt, t, ev, o = out["ground_truth"], out["trades"], out["events"], out["orders"]
    ins = t[t["trade_id"].isin(gt.loc[gt["abuse_type"] == "insider_dealing", "entity_id"])]
    assert len(ins) > 0
    for _, tr in ins.iterrows():
        later = ev[(ev["symbol"] == tr["symbol"]) & (ev["ts"] > tr["ts"])]
        sign = 1 if pd.notna(tr["buy_order_id"]) else -1
        assert (later["price_move_pct"] * sign > 0).any(), f"{tr['trade_id']} not ahead of a matching event"
