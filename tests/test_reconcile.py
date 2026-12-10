"""Reconciliation: every planted break is found, nothing else is reported."""
import pandas as pd

from src.common import load_config
from src.make_recon_files import build_recon_files
from src.reconcile import reconcile


def small_trades(n: int = 200) -> pd.DataFrame:
    return pd.DataFrame({"trade_id": [f"TRD{i:07d}" for i in range(1, n + 1)],
                         "ts": pd.date_range("2026-11-30 09:30", periods=n, freq="min"),
                         "symbol": "AAPL", "qty": range(10, 10 + n), "price": 200.123456})


def test_planted_breaks_found_exactly():
    cfg = load_config()
    fo, bo, planted = build_recon_files(small_trades(), cfg)
    assert planted["trade_id"].is_unique
    assert planted["break_type"].value_counts().to_dict() == cfg["recon"]["breaks"]
    breaks = reconcile(fo, bo, cfg["recon"]["price_tolerance"])
    pd.testing.assert_frame_equal(breaks[["trade_id", "break_type"]], planted)


def test_clean_files_have_no_breaks_and_front_office_only_trade_is_reported():
    fo = small_trades(5)
    assert reconcile(fo, fo, 0.0001).empty
    breaks = reconcile(fo.iloc[:4], fo, 0.0001)
    assert breaks[["trade_id", "break_type"]].values.tolist() == [["TRD0000005", "missing_in_front_office"]]
