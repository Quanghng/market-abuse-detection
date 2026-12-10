"""Analyst feedback loop: from reviewed alerts, suggest a minimum score per rule that drops false alarms.

The reviews are the SIMULATED ones from export_powerbi.review (they read the planted answers), so this
shows the mechanism, not a real analyst's judgement. Nothing is written to config.yaml.
"""
from __future__ import annotations

from typing import Any

import pandas as pd

from src.common import get_conn, load_config, repo_path, setup_logging
from src.export_powerbi import review

log = setup_logging()


def suggest(alerts: pd.DataFrame, keep: float) -> pd.DataFrame:
    """Per rule: the highest minimum score that keeps at least `keep` of the escalated alerts."""
    rows = []
    done = alerts[alerts["status"].isin(["escalated", "closed"])]
    for rule, g in done.groupby("rule"):
        esc = g.loc[g["status"] == "escalated", "score"].sort_values().to_numpy()
        if len(esc) == 0:
            continue
        cut = float(esc[int((1 - keep) * len(esc))])  # may lose the lowest (1 - keep) share
        kept = g[g["score"] >= cut]
        rows.append({"rule": rule, "reviewed": len(g), "escalated": len(esc),
                     "precision_now": len(esc) / len(g), "min_score": cut, "alerts_kept": len(kept),
                     "escalated_kept": int((kept["status"] == "escalated").sum()),
                     "precision_after": float((kept["status"] == "escalated").mean())})
    return pd.DataFrame(rows)


def main() -> None:
    """Log and save the suggestions (data/output/feedback.csv)."""
    cfg: dict[str, Any] = load_config()
    with get_conn() as con:
        alerts = review(con, cfg)
    out = suggest(alerts, cfg["feedback"]["keep_escalated"])
    out.to_csv(repo_path(cfg["paths"]["output_dir"]) / "feedback.csv", index=False)
    log.info("suggestions from reviewed alerts (simulated review; config.yaml is not changed)\n%s",
             out.to_string(index=False, float_format="%.2f"))


if __name__ == "__main__":
    main()
