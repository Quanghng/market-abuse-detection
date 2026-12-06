"""Fetch real 1-minute bars (yfinance by default, Alpaca if keys are set) into data/raw/ and market_bars."""
from __future__ import annotations

import os
import sys
import time
from datetime import date, timedelta
from typing import Any, Callable

import pandas as pd
import requests
from dotenv import load_dotenv

from src.common import get_conn, load_config, repo_path, setup_logging

log = setup_logging()
COLUMNS = ["symbol", "ts", "open", "high", "low", "close", "volume"]
ALPACA_URL = "https://data.alpaca.markets/v2/stocks/bars"


def normalise(df: pd.DataFrame, mcfg: dict[str, Any]) -> pd.DataFrame:
    """Convert tz-aware `ts` to naive exchange time and keep regular-session bars in the date range."""
    df = df.copy()
    df["ts"] = pd.to_datetime(df["ts"], utc=True).dt.tz_convert(mcfg["timezone"]).dt.tz_localize(None)
    t = df["ts"].dt.strftime("%H:%M")
    d = df["ts"].dt.strftime("%Y-%m-%d")
    keep = (t >= mcfg["session_start"]) & (t < mcfg["session_end"]) & (d >= mcfg["start_date"]) & (d <= mcfg["end_date"])
    df = df[keep].dropna(subset=["open", "high", "low", "close"])
    df["volume"] = df["volume"].fillna(0).astype("int64")
    prices = ["open", "high", "low", "close"]
    df[prices] = df[prices].round(4)  # yfinance returns float32 noise
    return df[COLUMNS].sort_values(["symbol", "ts"]).reset_index(drop=True)


def _end_exclusive(mcfg: dict[str, Any]) -> str:
    return (date.fromisoformat(mcfg["end_date"]) + timedelta(days=1)).isoformat()


def fetch_yfinance(mcfg: dict[str, Any]) -> pd.DataFrame:
    """Download 1-minute bars per symbol from Yahoo Finance."""
    import yfinance as yf

    frames = []
    for sym in mcfg["symbols"]:
        h = yf.Ticker(sym).history(start=mcfg["start_date"], end=_end_exclusive(mcfg), interval=mcfg["interval"],
                                   auto_adjust=False, prepost=False)
        if h.empty:  # yfinance logs instead of raising
            raise RuntimeError(f"yfinance returned no bars for {sym}")
        h = h.rename(columns=str.lower).rename_axis("ts").reset_index()
        frames.append(h.assign(symbol=sym))
    return pd.concat(frames, ignore_index=True)


def fetch_alpaca(mcfg: dict[str, Any], key: str, secret: str) -> pd.DataFrame:
    """Download 1-minute IEX bars from Alpaca's market data REST API (paginated)."""
    headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}
    params: dict[str, Any] = {"symbols": ",".join(mcfg["symbols"]), "timeframe": "1Min", "feed": "iex",
                              "start": mcfg["start_date"], "end": _end_exclusive(mcfg), "limit": 10000}
    rows = []
    while True:
        r = requests.get(ALPACA_URL, headers=headers, params=params, timeout=30)
        r.raise_for_status()
        body = r.json()
        for sym, bars in (body.get("bars") or {}).items():
            rows += [{"symbol": sym, "ts": b["t"], "open": b["o"], "high": b["h"], "low": b["l"],
                      "close": b["c"], "volume": b["v"]} for b in bars]
        if not body.get("next_page_token"):
            break
        params["page_token"] = body["next_page_token"]
    if not rows:
        raise RuntimeError("Alpaca returned no bars")
    return pd.DataFrame(rows)


def with_retry(fn: Callable[[], pd.DataFrame], retries: int, wait_s: float) -> pd.DataFrame:
    """Call fn, retrying `retries` times; exit the process with a clear message if all attempts fail."""
    for attempt in range(retries + 1):
        try:
            return fn()
        except Exception as e:  # network/API errors of any kind
            log.warning("Fetch attempt %d/%d failed: %s", attempt + 1, retries + 1, e)
            if attempt < retries:
                time.sleep(wait_s)
    log.error("Could not fetch market data. yfinance only serves 1-minute bars for the last ~30 days: "
              "check market.start_date/end_date in config.yaml, your network, or set Alpaca keys in .env.")
    sys.exit(1)


def main() -> None:
    """Fetch (or reuse the raw snapshot), save to data/raw/ and load into market_bars."""
    load_dotenv()
    cfg = load_config()
    mcfg = cfg["market"]
    raw = repo_path(cfg["paths"]["raw_dir"]) / mcfg["raw_file"]

    if raw.exists():
        log.info("Using existing snapshot %s (delete it to refetch)", raw)
        bars = pd.read_csv(raw, parse_dates=["ts"])
    else:
        key, secret = os.getenv("ALPACA_API_KEY_ID"), os.getenv("ALPACA_API_SECRET_KEY")
        source = "alpaca" if key and secret else "yfinance"
        log.info("Fetching %s %s bars for %s, %s to %s", source, mcfg["interval"], mcfg["symbols"],
                 mcfg["start_date"], mcfg["end_date"])
        fetch = (lambda: fetch_alpaca(mcfg, key, secret)) if source == "alpaca" else (lambda: fetch_yfinance(mcfg))
        bars = normalise(with_retry(fetch, mcfg["fetch_retries"], mcfg["retry_wait_seconds"]), mcfg)
        raw.parent.mkdir(parents=True, exist_ok=True)
        bars.to_csv(raw, index=False)
        log.info("Saved %d bars to %s", len(bars), raw)

    with get_conn() as con:
        con.execute("DELETE FROM market_bars")
        con.register("bars_df", bars)
        con.execute(f"INSERT INTO market_bars SELECT {', '.join(COLUMNS)} FROM bars_df")
        n = con.execute("SELECT count(*) FROM market_bars").fetchone()[0]
    log.info("Loaded %d rows into market_bars", n)


if __name__ == "__main__":
    main()
