"""Random Forest baseline: deterministic with the seed, and row metrics computed correctly."""
import numpy as np
import pandas as pd

from src.common import load_config
from src.train_model import compare, fit, row_metrics


def test_row_metrics():
    flag = pd.Series([True, True, False, False])
    label = pd.Series([True, False, True, False])
    m = row_metrics(flag, label)
    assert (m["flagged"], m["true_pos"], m["precision"], m["recall"], m["f1"]) == (2, 1, 0.5, 0.5, 0.5)


def test_same_seed_same_predictions():
    cfg = load_config()
    rng = np.random.default_rng(0)
    rows = pd.DataFrame({"a": rng.normal(size=200), "b": rng.normal(size=200)})
    rows["is_abuse"] = rows["a"] + rng.normal(scale=0.5, size=200) > 1
    p1 = fit(rows, ["a", "b"], cfg).predict_proba(rows[["a", "b"]])
    p2 = fit(rows, ["a", "b"], cfg).predict_proba(rows[["a", "b"]])
    assert (p1 == p2).all()


def test_compare_recall_per_type_counts_multi_label_rows():
    test = pd.DataFrame({"is_abuse": [True, True, False],
                         "abuse_type": ["spoofing,wash_trading", "wash_trading", None],
                         "model_flag": [True, False, False], "rules_flag": [False, True, True]})
    m = compare(test).set_index(["detector", "abuse_type"])
    assert m.loc[("Random Forest", "wash_trading"), "recall"] == 0.5
    assert m.loc[("Random Forest", "spoofing"), "recall"] == 1.0
    assert m.loc[("SQL rules (any rule)", "all"), "precision"] == 0.5
