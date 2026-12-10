# PLAN.md: next phases

Phases 1–11 are done (see `CLAUDE.md`, Status). This plan covers what is left: the README §12 next steps and the two weakest rules in README §6. Each phase is sized for **one `/goal` run** and ends with a short human review.

## Progress

- [x] Phase 12: Insider rule, better precision
- [x] Phase 13: Wash rule, better precision
- [x] Phase 14: ML baseline, features and labels
- [x] Phase 15: ML baseline, model and comparison
- [ ] Phase 16: Trade reconciliation (Excel)
- [ ] Phase 17: Final check

## How to use this plan

1. Copy the phase's **Goal** line into `/goal`.
2. The agent works until the **Done when** list is all true, commits, then stops.
   **Max retries** is how many times it may re-attempt a failing Done-when check (a failing test, a number that does not match, a worse metric) before it stops and reports instead of looping. It is set by complexity: 2 for simple phases, 3 for medium, 4 for the ones with the most unknowns. It is written into each Goal line so `/goal` sees it.
3. You review with the **Review** checklist (about 5–10 minutes). Reply "OK" or ask for changes before starting the next phase.

Rules for every phase (from `CLAUDE.md`, repeated so each goal stands alone):

- Thresholds are chosen on the **tune days** (first 2) only. Test-day numbers are reported as they come out, never tuned on.
- No magic numbers: new thresholds go in `config.yaml`.
- README updated in the same phase if anything it says changes; README §6 gets only numbers a run produced.
- `.venv/Scripts/python -m pytest -q` passes; commit with the Co-Authored-By line; **no push**.
- Update the `CLAUDE.md` Status table and "Next session" section.
- Tick the phase in **Progress** above (`- [ ]` → `- [x]`) and include `PLAN.md` in the phase's commit.

---

## Phase 12: Insider rule, better precision

**Why:** insider dealing has test precision 0.06 (65 alerts, 4 of 10 cases). A lucky big position looks like an informed one.

**Approach:** add **one** explainable condition to `sql/rules/insider_dealing.sql`, e.g. the position was built in a short burst close to the event, or the account has rarely traded the symbol before. Measure 2–3 candidates on the tune days, keep the one with the best F2 there, and add its threshold to `rules.insider_dealing` and `evaluation.sweeps`.

**Goal:** `Phase 12 of PLAN.md: improve the insider_dealing rule with one extra condition chosen on the tune days, with a test that it must fire and one hard negative it must not, README §3/§5.1/§6 updated from a fresh run, tests passing, committed. If the Done when list still fails after 4 attempts, stop and report what is blocking.`

**Max retries:** 4 (several candidate conditions to try, and a new condition can easily lose recall).

**Done when:**
- New threshold in `config.yaml`; rule test for one must-fire case and one hard negative.
- `run_rules`, `evaluate`, `export_powerbi`, `feedback` re-run; README §6 and `POWER_BI_GUIDE.md` §5 alert count match `metrics.csv` / `alerts.csv`.
- Tune-day comparison of the candidates shown in the final message (alerts, precision, recall per candidate).

**Review:** Is the new condition easy to explain to a non-finance reader? Did test precision go up without recall collapsing? Was the choice made on tune numbers only?

---

## Phase 13: Wash rule, better precision

**Why:** wash trading has test precision 0.37 (43 alerts): many innocent buy/sell pairs between accounts of one owner. The 60 s window stays (decision of 2026-12-10).

**Approach:** same as Phase 12: one extra condition, e.g. a minimum number of matched pairs per owner/symbol/day, or near-identical quantity on both legs. Chosen on tune days.

**Goal:** `Phase 13 of PLAN.md: improve the wash_trading rule with one extra condition chosen on the tune days (keep max_seconds_between_legs at 60), with must-fire and hard-negative tests, README and guide numbers refreshed from a fresh run, tests passing, committed. If the Done when list still fails after 3 attempts, stop and report what is blocking.`

**Max retries:** 3 (same pattern as Phase 12, already proven by then).

**Done when:** as Phase 12, for wash trading.

**Review:** as Phase 12. Check that the planted shape (`planted:`) was not changed to suit the rule (decision 10).

---

## Phase 14: ML baseline, features and labels

**Why:** README §12, "an ML model on trade features to compare with the rules". Split in two phases so each stays small.

**Approach:** `sql/features.sql` + `src/features.py` build one row per **account × symbol × day** with plain features (orders, trades, cancel ratio, fast-cancel count, share of desk volume, net position, same-owner opposite trades, distance to next event, ...) and a label from `ground_truth` (any abuse type, plus the type). Labels are used only for training/evaluation, never as features.

**Goal:** `Phase 14 of PLAN.md: build an account x symbol x day feature table (features.sql + src/features.py) with ground-truth labels kept separate from the features, a unit test on a small fixture, row counts and label balance per split shown, README §5 updated, tests passing, committed. If the Done when list still fails after 2 attempts, stop and report what is blocking.`

**Max retries:** 2 (straightforward SQL feature table, little to go wrong).

**Done when:**
- Table `features` in DuckDB, every feature documented in one line in README.
- Test proves no feature column reads `ground_truth`.
- Final message shows rows, positive rows per split, and 5 sample rows.

**Review:** Do the features make sense in plain words? Is there any leak from the labels (e.g. a feature that only planted cases can have by construction)?

---

## Phase 15: ML baseline, model and comparison

**Approach:** add `scikit-learn` (pinned). `src/train_model.py` trains a Random Forest on tune days, predicts test days, and reports precision/recall/F1 at the account × symbol × day grain **next to the rules measured at the same grain**, so the comparison is fair. Feature importance: sklearn permutation importance (proposed instead of SHAP, which is a heavy extra dependency; say if you want SHAP).

**Goal:** `Phase 15 of PLAN.md: train a Random Forest on the tune days and evaluate it on the test days against the rules at the same account x symbol x day grain, deterministic with the config seed, permutation importance plot in docs/, a new README §6 table filled only from this run, tests passing, committed. If the Done when list still fails after 3 attempts, stop and report what is blocking.`

**Max retries:** 3 (new dependency, determinism and a fair comparison to check).

**Done when:**
- `scikit-learn` pinned in `requirements.txt`; `make evaluate` (Makefile) runs the model.
- Same seed → same metrics on two runs.
- README §6 has the comparison table and one plain-language paragraph; `docs/feature_importance.png` exists.

**Review:** Is the comparison fair (same grain, same split)? Are claims about the model kept modest given ~100 planted cases?

---

## Phase 16: Trade reconciliation (Excel)

**Why:** README §12, "a VBA/Excel reconciliation module between front-office and back-office trade files".

**Approach (smaller version, to propose before building):** `src/make_recon_files.py` writes a front-office and a back-office trade file from `trades`, with planted breaks (missing trade, wrong qty, wrong price, duplicate) in `config.yaml`. `src/reconcile.py` matches them and lists breaks, with tests. `excel/Reconcile.bas` is a VBA module doing the same match in Excel, plus a how-to in `excel/README.md`. The VBA cannot be run here, so the Python version is the tested reference and the VBA is reviewed by hand.

**Goal:** `Phase 16 of PLAN.md: generate front-office and back-office trade files with planted breaks, a tested Python reconciliation that finds them, a VBA module doing the same match with a short how-to, README updated, tests passing, committed. If the Done when list still fails after 4 attempts, stop and report what is blocking.`

**Max retries:** 4 (three parts (files, Python, VBA), the most new code of any phase).

**Done when:** every planted break is found by the Python version (break counts by type shown); `.bas` file and how-to exist.

**Review:** Run the VBA once in Excel on the generated files and compare the break list with the Python output.

---

## Phase 17: Final check

**Goal:** `Phase 17 of PLAN.md: from a clean clone, run the full pipeline and tests as the README says, confirm every README and guide number matches the outputs, update CLAUDE.md status, committed. If the Done when list still fails after 2 attempts, stop and report what is blocking.`

**Max retries:** 2 (only checks; failures mean an earlier phase needs fixing, not retrying).

**Done when:** clean clone reproduces the alert count and metrics; all tests pass; README commands work as written.

**Review:** Read the final summary; say when to push.

---

## Not in this plan

- **Communications surveillance** (README §12, first bullet): dropped by decision 0 (no comms, no LLM). Proposed: remove it from README §12 in Phase 12. Say if you want it kept.
- **Building the `.pbix`:** done by hand in Power BI Desktop from `dashboards/POWER_BI_GUIDE.md`; an agent cannot build or check it. Do it after Phase 17 so the numbers are final.
