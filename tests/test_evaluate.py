"""Scoring on hand-made alerts and planted cases."""
from datetime import date

import pandas as pd

from src.evaluate import score


def test_score_counts_alerts_by_split_and_cases_by_any_alert():
    truth = pd.DataFrame({"entity_id": ["T1", "T2", "T3"], "abuse_type": ["spoofing", "spoofing", "ramping"],
                          "case_id": ["C1", "C2", "C3"], "case_day": pd.to_datetime(["2026-12-02"] * 3)})
    alerts = pd.DataFrame({"evidence_ids": [["T1", "X"], ["T3"], ["T2"]],  # hit, wrong abuse type, earlier day
                           "ts_end": pd.to_datetime(["2026-12-02 10:00", "2026-12-02 11:00", "2026-12-01 15:00"])})
    got = score(alerts, truth, "spoofing", {date(2026, 12, 2)})
    assert (got["alerts"], got["true_alerts"], got["cases"], got["cases_found"]) == (2, 1, 2, 2)
    assert (got["precision"], got["recall"]) == (0.5, 1.0)
    empty = score(alerts.iloc[:0], truth, "spoofing", {date(2026, 12, 2)})
    assert empty["recall"] == 0 and empty["f1"] == 0
