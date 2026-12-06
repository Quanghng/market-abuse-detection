"""Offline checks for market data normalisation and retry behaviour (no network)."""
import pandas as pd
import pytest

from src.fetch_market_data import normalise, with_retry

MCFG = {"timezone": "America/New_York", "session_start": "09:30", "session_end": "16:00",
        "start_date": "2026-11-30", "end_date": "2026-12-04"}


def test_normalise_converts_utc_to_naive_ny_and_keeps_session_only():
    df = pd.DataFrame({
        "symbol": ["AAPL"] * 4,
        # 14:30Z = 09:30 NY (kept), 14:29Z = pre-open, 21:00Z = 16:00 close (dropped), next-week day dropped
        "ts": ["2026-11-30T14:30:00Z", "2026-11-30T14:29:00Z", "2026-11-30T21:00:00Z", "2026-12-07T15:00:00Z"],
        "open": [1.0] * 4, "high": [1.0] * 4, "low": [1.0] * 4, "close": [1.0] * 4, "volume": [10] * 4,
    })
    out = normalise(df, MCFG)
    assert list(out["ts"]) == [pd.Timestamp("2026-11-30 09:30")]
    assert out["ts"].dt.tz is None


def test_with_retry_retries_once_then_exits():
    calls = []

    def boom():
        calls.append(1)
        raise RuntimeError("down")

    with pytest.raises(SystemExit):
        with_retry(boom, retries=1, wait_s=0)
    assert len(calls) == 2
