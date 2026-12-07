"""Shared fixtures: a small desk built on synthetic bars (no network, no DB)."""
import copy

import numpy as np
import pandas as pd
import pytest

from src.common import load_config
from src.generate_desk import build_desk


@pytest.fixture(scope="session")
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
