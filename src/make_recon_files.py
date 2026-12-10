"""Write a front-office and a back-office trade file from `trades`, with planted breaks in the back office."""
from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from src.common import get_conn, load_config, repo_path, setup_logging

log = setup_logging()

COLUMNS = ["trade_id", "ts", "symbol", "qty", "price"]


def _pct(rng: np.random.Generator, span: dict[str, float], n: int) -> np.ndarray:
    """n random changes of span% in size, half of them negative."""
    return rng.uniform(span["min"], span["max"], n) / 100 * rng.choice([-1, 1], n)


def build_recon_files(trades: pd.DataFrame, cfg: dict[str, Any]) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Front-office file (all trades), back-office file (with breaks) and the planted breaks (trade_id, break_type)."""
    rc = cfg["recon"]
    rng = np.random.default_rng(cfg["seed"])
    fo = trades[COLUMNS].sort_values("trade_id").reset_index(drop=True)
    fo["price"] = fo["price"].round(rc["price_decimals"])
    counts = rc["breaks"]
    picked = rng.choice(fo.index, sum(counts.values()), replace=False)
    planted = pd.DataFrame({"trade_id": fo.loc[picked, "trade_id"].to_numpy(),
                            "break_type": np.repeat(list(counts), list(counts.values()))})
    rows = {t: picked[planted["break_type"] == t] for t in counts}

    bo = fo.copy()
    qty = rows["qty_mismatch"]
    old = fo.loc[qty, "qty"].to_numpy()
    new = np.maximum(1, np.round(old * (1 + _pct(rng, rc["qty_change_pct"], len(qty))))).astype(old.dtype)
    bo.loc[qty, "qty"] = np.where(new == old, old + 1, new)  # a change that rounds away is still a change
    price = rows["price_mismatch"]
    bo.loc[price, "price"] = (bo.loc[price, "price"] * (1 + _pct(rng, rc["price_change_pct"], len(price)))
                              ).round(rc["price_decimals"])
    bo = pd.concat([bo.drop(rows["missing_in_back_office"]), bo.loc[rows["duplicate_in_back_office"]]])
    bo = bo.sort_values(["trade_id"], kind="stable").reset_index(drop=True)
    return fo, bo, planted.sort_values(["trade_id"]).reset_index(drop=True)


def write_csv(df: pd.DataFrame, name: str, cfg: dict[str, Any]) -> None:
    """Write a recon CSV with CRLF line ends, which VBA's Line Input reads line by line."""
    out = repo_path(cfg["recon"]["dir"])
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / name, index=False, lineterminator="\r\n", date_format="%Y-%m-%d %H:%M:%S")


def main() -> None:
    """Build the two trade files and the planted-break list from the DuckDB trades."""
    cfg = load_config()
    with get_conn() as con:
        trades = con.execute("SELECT trade_id, ts, symbol, qty, price FROM trades").df()
    fo, bo, planted = build_recon_files(trades, cfg)
    for df, name in [(fo, "front_office_trades.csv"), (bo, "back_office_trades.csv"), (planted, "planted_breaks.csv")]:
        write_csv(df, name, cfg)
    log.info("front office %d rows, back office %d rows, %d planted breaks in %s",
             len(fo), len(bo), len(planted), cfg["recon"]["dir"])


if __name__ == "__main__":
    main()
