"""Message generator: deterministic, and planted messages tie to the planted trades of the same case."""
import pandas as pd
import pytest

from src.generate_messages import build_messages, case_facts


@pytest.fixture(scope="module")
def msgs(setup):
    cfg, _, desk = setup
    return cfg, desk, build_messages(cfg, desk)


def test_same_seed_same_messages(msgs):
    cfg, desk, out = msgs
    again = build_messages(cfg, desk)
    for name in out:
        pd.testing.assert_frame_equal(out[name], again[name])


def test_counts_and_ids(msgs):
    cfg, _, out = msgs
    m = out["messages"]
    assert len(m) == cfg["messages"]["n_messages"] and m["message_id"].is_unique
    assert m["ts"].is_monotonic_increasing
    assert set(out["ground_truth"]["entity_id"]) <= set(m["message_id"])


def test_planted_messages_link_to_their_case(msgs):
    cfg, desk, out = msgs
    facts = case_facts(desk).set_index("case_id")
    planted = out["ground_truth"].merge(out["messages"], left_on="entity_id", right_on="message_id")
    assert set(planted["case_id"]) == set(facts.index)  # every insider/collusion case has messages
    names = cfg["market"]["company_names"]
    for case_id, g in planted.groupby("case_id"):
        f = facts.loc[case_id]
        assert g["text"].str.contains(f["symbol"]).all() or g["text"].str.contains(names.get(f["symbol"], f["symbol"])).all()
        if case_id.startswith("GT-INS-"):
            assert (g["abuse_type"] == "insider_dealing").all()
            assert (g["recipient_trader_id"] == f["trader"]).all() and (g["ts"] < f["first_ts"]).all()
        else:
            assert (g["abuse_type"] == "collusion").all() and len(f["traders"]) == 2
            pairs = g.apply(lambda r: {r["sender_trader_id"], r["recipient_trader_id"]}, axis=1)
            assert (pairs == set(f["traders"])).all()
            assert g["ts"].min() < f["first_ts"] and (g["ts"] <= f["last_ts"]).all()
