"""Match the front-office and back-office trade files on trade_id and list every break."""
from __future__ import annotations

from typing import Any

import pandas as pd

from src.common import load_config, repo_path, setup_logging
from src.make_recon_files import write_csv

log = setup_logging()

BREAK_COLUMNS = ["trade_id", "break_type", "front_office", "back_office"]


def reconcile(fo: pd.DataFrame, bo: pd.DataFrame, price_tolerance: float) -> pd.DataFrame:
    """Breaks between the two files: missing on either side, duplicate, quantity or price mismatch."""
    dup_counts = bo["trade_id"].value_counts()
    dups = dup_counts[dup_counts > 1]
    breaks = [pd.DataFrame({"trade_id": dups.index, "break_type": "duplicate_in_back_office",
                            "front_office": dups.index.isin(fo["trade_id"]).astype(int).astype(str),
                            "back_office": dups.astype(str).to_numpy()})]
    m = fo.merge(bo.drop_duplicates("trade_id"), on="trade_id", how="outer", suffixes=("_fo", "_bo"), indicator=True)
    for kind, side in [("missing_in_back_office", "left_only"), ("missing_in_front_office", "right_only")]:
        rows = m[m["_merge"] == side]
        breaks.append(pd.DataFrame({"trade_id": rows["trade_id"], "break_type": kind,
                                    "front_office": "1" if side == "left_only" else "0",
                                    "back_office": "0" if side == "left_only" else "1"}))
    both = m[m["_merge"] == "both"]
    for col, bad in [("qty", both["qty_fo"] != both["qty_bo"]),
                     ("price", (both["price_fo"] - both["price_bo"]).abs() > price_tolerance)]:
        rows = both[bad]
        breaks.append(pd.DataFrame({"trade_id": rows["trade_id"], "break_type": f"{col}_mismatch",
                                    "front_office": rows[f"{col}_fo"].astype(fo[col].dtype).astype(str),
                                    "back_office": rows[f"{col}_bo"].astype(fo[col].dtype).astype(str)}))
    out = pd.concat(breaks, ignore_index=True)[BREAK_COLUMNS]
    return out.sort_values(["trade_id", "break_type"]).reset_index(drop=True)


def main() -> None:
    """Reconcile the generated files, write breaks.csv and check every planted break was found."""
    cfg = load_config()
    rc = cfg["recon"]
    d = repo_path(rc["dir"])
    fo, bo = (pd.read_csv(d / f) for f in ("front_office_trades.csv", "back_office_trades.csv"))
    planted = pd.read_csv(d / "planted_breaks.csv")
    breaks = reconcile(fo, bo, rc["price_tolerance"])
    write_csv(breaks, "breaks.csv", cfg)
    found = breaks.merge(planted, on=["trade_id", "break_type"])
    for kind, n in planted["break_type"].value_counts().sort_index().items():
        log.info("%-26s planted %3d, found %3d, reported %3d", kind, n,
                 (found["break_type"] == kind).sum(), (breaks["break_type"] == kind).sum())
    log.info("%d breaks reported, %d of %d planted breaks found", len(breaks), len(found), len(planted))


if __name__ == "__main__":
    main()
