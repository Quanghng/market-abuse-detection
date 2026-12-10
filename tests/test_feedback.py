import pandas as pd

from src.feedback import suggest


def test_min_score_drops_low_scoring_false_alarms_but_keeps_escalated():
    scores = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    status = ["closed", "closed", "closed", "escalated", "escalated", "escalated", "escalated", "escalated",
              "escalated", "open"]
    out = suggest(pd.DataFrame({"rule": "r", "score": scores, "status": status}), keep=1.0)
    assert out.loc[0, "min_score"] == 4 and out.loc[0, "alerts_kept"] == 6   # open alert is not reviewed
    assert out.loc[0, "precision_now"] == 6 / 9 and out.loc[0, "precision_after"] == 1.0
