# CLAUDE.md: handoff notes for agents working on this repo

`README.md` is the full specification. This file records how the user wants the work done, the decisions already made with them, the current status, and what remains. Read both before doing anything.

## Working agreement (from the user)

1. **Build phase by phase** (phases listed below). At the end of each phase: run the code, show the user the output (row counts, sample rows, metrics), then **stop for review** before starting the next phase.
2. **Keep README in sync.** If an implementation choice differs from the README, update the README in the same phase and tell the user what changed.
3. **Commit after each phase** with a clear message ending in the Co-Authored-By line. Before committing, tick the phase in the `PLAN.md` **Progress** checklist (`- [ ]` → `- [x]`) and include `PLAN.md` in the commit. Never commit `.env`, API keys or large data files.
4. **Push only when the user says so.** Remote: `origin` = https://github.com/Quanghng/market-abuse-detection (public; renamed from `market-abuse-detection-llm` 2026-12-10).
5. Quality bar: Python 3.11-compatible code, type hints, short functions, docstrings on public functions, `logging` (not print) in the pipeline, deterministic (same seed → same data and alerts), no magic numbers (everything in `config.yaml`). Keep it simple enough to finish in about a day; if something in the README would take much longer, propose a smaller version instead of silently cutting it.
6. Never invent or round up results. The README results table gets only numbers actually produced by a run.

## Environment quirks (Windows)

- Use the venv interpreter: `.venv/Scripts/python` (Python 3.12; 3.11 is not installed). Deps are pinned in `requirements.txt`.
- Do **not** run `pip install --upgrade pip` in the venv: a Windows file lock broke pip once and the venv had to be rebuilt.
- `make` is **not installed**. Run the module commands under each Makefile target directly, e.g. `.venv/Scripts/python -m src.generate_desk`. Tests: `.venv/Scripts/python -m pytest -q`.
- Printing DuckDB box tables needs `PYTHONIOENCODING=utf-8` (cp1252 console).
- DuckDB 2.0 treats some words as reserved in aliases (e.g. `days`): use `AS n_days` style aliases.
- `gh` CLI is not installed; plain `git` with HTTPS works for push.

## Conventions in the code

- `src/common.py`: `load_config()`, `repo_path()`, `get_conn()` (opens `data/surveillance.duckdb` and applies the idempotent `sql/schema.sql` on every connect), `setup_logging()`. Every script is run as `python -m src.<name>` and has a `main()`.
- Each script replaces its own tables (`DELETE` + `INSERT ... BY NAME`).
- IDs: `TR001` traders, `BO001` owners, `ACC0001` accounts, `ORD0000001` orders and `TRD0000001` trades (assigned in time order). Planted cases use `GT-WASH-001`, `GT-SPOOF-`, `GT-RAMP-`, `GT-INS-`. Alerts must use a different prefix (e.g. `A-000001`).
- Abuse type strings in `ground_truth` (also the rule names): `wash_trading`, `spoofing`, `ramping`, `marking_close`, `insider_dealing`.
- `generate_desk.py` works in integer **trading seconds** `g` since the first open (no overnight gaps); `Market.price(sym, g)` is the bar close of that minute.
- Tests use small synthetic fixtures (no network, no real DB). Generators expose a pure `build_*(cfg, ...)` function for this. The shared synthetic-bars desk fixture `setup` lives in `tests/conftest.py`.

## Decisions already agreed (do not re-litigate)

0. **Scope (2026-12-07, user's change of direction):** no LLM and no communications surveillance at all. The project is trade surveillance on orders, trades and market data only. Messages, comms tables, LLM/keyword config, prompts and case linking were removed; collusion was dropped (it is essentially two-person ramping and hard to explain); insider dealing is kept and gets its own **trade rule**. Audience: someone with no finance background should understand the project, so prefer simple, explainable rules and plain-language docs.
1. **Dates:** 8 symbols (AAPL MSFT NVDA AMZN META TSLA JPM AMD), 2026-11-30 to 2026-12-04, 1-minute bars, regular session. yfinance serves 1-minute data only for ~30 days. The bars snapshot `data/raw/market_bars.csv.gz` (yfinance, 15,600 bars) **is committed** since Phase 18 (user's request 2026-12-10, reversing the earlier Yahoo-terms choice) so a fresh clone reproduces the README numbers; fetch is skipped when the file exists.
2. **Timestamps:** naive America/New_York exchange time everywhere.
3. **Trades:** one side's order id is NULL when the counterparty is outside the desk; internal crosses have both. No partial fills; order status ∈ filled / cancelled / expired.
4. **Ramping rule:** volume share is a share of **desk** volume, and price move is measured on **desk trade prices** in a rolling window (real market volume dwarfs the desk).
5. **Events:** created by `generate_desk.py`: the most abnormal real 30-min moves relative to each symbol's own volatility, 2 per day, labelled as fictional announcements. Insider trades are placed before them in the move's direction; the insider rule reads `events`.
6. **Evaluation:** an alert is a true positive if any of its `evidence_ids` belongs to a planted case of the same abuse type. Precision = TP alerts / alerts; recall = planted cases hit / planted cases.
7. **Split:** tune thresholds on the first `evaluation.tune_days` (2) days, report final metrics on days 3–5. `evaluate.py` may print a suggested threshold but never rewrites `config.yaml`. Always state which split a number comes from.
8. **Alert status:** rules write `open`. Any `closed` / `escalated` comes only from a clearly labelled **simulated analyst review** in the Power BI export (uses ground truth, export only, never seen by the rules). **Confirmed by the user 2026-12-10** (keep it; `export.simulated_review: false` turns it off).
9. **Wash rule:** buyer and seller must be **different accounts** of the same beneficial owner. The same account buying and selling within a minute is day trading (229 such innocent pairs exist).
10. **Planted shapes are independent of rule thresholds** (`planted:` vs `rules:` in config) and deliberately straddle them, so recall < 100 % is expected and fine.
11. **Insider rule concept** (user said "OK", 2026-12-07): flag an account that, in a look-back window before an event, builds a net position in that symbol on the side that profits from the move, **and** that position is much larger than the account's usual activity. Rejected alternative: a fixed size limit (simpler, but drowns in lucky trades, see hard-negative counts below). Exact thresholds (look-back, size multiple, minimum size) are not chosen yet: propose them with the SQL in Phase 5.

## Status

| Phase | State | Commit |
|---|---|---|
| 1 Scaffolding (config, schema, Makefile, common.py) | done | `e50a251` |
| 2 Market data (`src/fetch_market_data.py`): 15,600 bars | done | `e5af4a3` |
| 3 Synthetic desk (`src/generate_desk.py`) | done | `a348a33` |
| 4 (was: synthetic chats, `db9e7ed`) replaced by the scope change: comms/LLM/collusion removed, pre-event hard negatives added | done | `5bc0cf1` |
| 5 Trade surveillance rules (`sql/rules/`, `src/run_rules.py`, `legs` view) | done | `64fe6bf` |
| 6 Evaluation (`src/evaluate.py`), plus ramping `min_trades: 3` (user approved) | done | `d3a1e01` |
| 7 Power BI exports (`src/export_powerbi.py`, `dashboards/POWER_BI_GUIDE.md`) | done (decision 8 confirmed) | `e362bf6` |
| 8 Final check: clean clone reproduces 212 alerts, 16 tests pass, README §6 numbers match `metrics.csv` | done | `f3d49ec` |
| 9 Extra rule "marking the close" (README §12 item; user chose it 2026-12-10): `sql/rules/marking_close.sql`, planter `GT-CLOSE-`, hard negative `closing_twap`. Changes the desk and all numbers | done | `565f8bf` |
| 10 Analyst feedback loop (`src/feedback.py`, README §5.3, second §12 item), added to `make evaluate` | done | `7dce3c4` |
| 11 Ramping alerts at the close left to marking_close (user chose it 2026-12-10) | done | `25c1557` |
| 12 Insider rule: profitable-side trades must average ≥ 1.25× the account's usual trade size (`min_trade_size_multiple`, best tune F2 of 5 candidates). Insider test alerts 65 → 37, precision 0.06 → 0.11, recall 0.40 kept; total alerts 217 → 182 | done | `ba3f681` |
| 13 Wash rule: both legs must be the same size (`max_qty_diff_pct: 0`, best tune F2 of 3 candidates). Wash test alerts 43 → 16, precision 0.37 → 1.00, recall 0.89 kept; total alerts 182 → 138 | done | `4fc5c55` |
| 14 ML features: `sql/features.sql` + `src/features.py` → `features` (14 features, 3,520 account × symbol × day rows) and separate `feature_labels` (tune 1,408 rows / 67 positive, test 2,112 / 84). Run by `make data`. Test: features identical with `ground_truth` emptied | done | `9100578` |
| 15 ML baseline: `src/train_model.py` (Random Forest, `model:` in config, threshold 0.5 fixed), run by `make evaluate`; rules scored at the same grain via alert evidence orders. Test rows: rules P 0.56 / R 0.80 / F1 0.66 (119 flagged), RF P 0.61 / R 0.71 / F1 0.66 (98). Permutation importance (not SHAP) → `docs/feature_importance.png`. Two runs byte-identical. scikit-learn 1.10.0 pinned | done | `ca8fc00` |
| 16 Trade reconciliation: `src/make_recon_files.py` writes front-office / back-office CSVs from `trades` into `data/output/recon/` with 8 breaks of each type planted (`recon:` in config); `src/reconcile.py` finds all 32, reports nothing else; `excel/Reconcile.bas` + `excel/README.md` (VBA not run: no Excel here). `make recon`, in `make all`. `.gitattributes` keeps `.bas` CRLF | done (VBA still to be run by the user) | `803c5e1` |
| 17 Final check (2026-12-10): clean clone + fresh venv from `requirements.txt` + bars snapshot copied in; all 10 pipeline modules exit 0; 138 alerts; 28 tests pass; `metrics.csv`, `model_metrics.csv`, `alerts.csv`, `alert_evidence.csv`, `feedback.csv`, `recon/breaks.csv` byte-identical to the working repo; README §5–6, Power BI guide and `excel/README.md` numbers match. No doc changes needed. `make` itself not run (not installed) | done | `601fca3` |
| 18 Commit the bars snapshot: un-ignored in `.gitignore`, README §4/§8/§11 and decision 1 updated; fresh clone with nothing copied in reproduces 138 alerts, §6 metrics, 28 tests | done | see git log |

Current desk (seed 42, after phase 9): 88 accounts, 50,000 orders, 20,384 trades, 10 events, 1,432 ground-truth rows (1.54 % of orders planted), 138 alerts since phase 13 (182 after phase 12, 217 before), 28 tests since phase 16. Cases: wash 30, spoofing 30, ramping 15, marking_close 20, insider 20. The hard-negative counts below were measured before phase 9 and are approximate now. Marking-close threshold (share 20 %) chosen on tune days; planted close cases also trip the ramping rule; since phase 11 a ramping alert sharing evidence with a marking-close alert is dropped (`rule_alerts` in `run_rules.py`, ramping test precision 0.60 → 0.75). Phase 11 also found README §6 wash/insider rows stale (46/73 alerts) vs a clean rebuild (43/65); corrected. Hard negatives, counted on this desk:
- spoofing: 300 innocent large (≥ 5,000) orders cancelled within 10 s vs 39 planted;
- wash: 139 innocent different-account same-owner buy/sell pairs within 60 s vs 93 planted;
- insider: 1,119 innocent trades of ≥ 500 shares on the profitable side within 10 calendar hours before an event vs 22 planted (of 50 planted insider trades; the rest are further ahead). A per-trade size rule will drown; the insider rule needs per-account aggregation and/or comparison with the account's usual activity.

Insider thresholds (48 h, 3,000 shares, 2×) were chosen on the tune days only: 4 of 8 tune cases found by 31 alerts. The user accepted them (moved on to Phase 6).

Phase 6 results are in README §6. `evaluate.py` suggests wash `max_seconds_between_legs` 5 instead of 60 (tune split); the user chose to keep 60 (2026-12-10).

To rebuild the DB from scratch: `python -m src.fetch_market_data && python -m src.generate_desk` (bars come from the local snapshot). Delete `data/surveillance.duckdb` first if it still holds the old comms tables.

## Next session: start here

All `PLAN.md` phases are done (Phase 17 final check passed). Still open with the user: run `excel/Reconcile.bas` once in Excel and compare with `data/output/recon/breaks.csv`; say when to push; build the .pbix. PLAN.md also proposes dropping the comms bullet from README §12: not done, waiting for the user's answer. Build the .pbix after Phase 17. Rebuild with `python -m src.features`, `python -m src.run_rules`, `python -m src.evaluate`, `python -m src.export_powerbi`, `python -m src.feedback`, `python -m src.train_model`, `python -m src.make_recon_files`, `python -m src.reconcile`. Pushed up to `25c1557` (plus the rename commit); push again only when the user says so.

## Remaining phases (user's requirements + agreed approach)

**Phase 5: Trade surveillance rules**
- One SQL file per rule in `sql/rules/` (`wash_trading.sql`, `spoofing.sql`, `ramping.sql`, `insider_dealing.sql`), thresholds from `config.yaml` (`rules:`) passed as **DuckDB parameters** (`$name`), no string-built SQL with user input.
- Insider rule: follow decision 11. Add `rules.insider_dealing` thresholds and an `evaluation.sweeps` entry; "usual activity" must be measured without looking at ground truth (e.g. the account's own average traded quantity in the symbol, or across symbols, over the whole week).
- `src/run_rules.py` runs them and writes `trade_alerts` with `evidence_ids` and a `score`.
- pytest for each rule on small hand-built fixtures: one case that must fire, one hard negative that must not.

**Phase 6: Evaluation** (`src/evaluate.py`): precision, recall and F1 per rule; precision/recall curves for the thresholds in `evaluation.sweeps`, saved as PNG in `docs/`. Tune on the first days, report on the rest (decision 7). Fill README §6 only with numbers this run produced.

**Phase 7: Power BI exports** (`src/export_powerbi.py`, run by `make evaluate`): tidy CSV + Parquet in `data/output/`: alerts, orders/trades linked to alerts, events, daily and weekly KPI tables, metrics. The `.pbix` cannot be built, so write `dashboards/POWER_BI_GUIDE.md`: data model (tables and relationships), DAX measures with code (alert counts, escalation rate, precision/recall, week-over-week change), and a page-by-page build guide matching README §7. Update README §7/§8 accordingly. Ask about decision 8 first.

**Phase 8: Final check**: run the full pipeline from a clean clone, run the tests, check that the README commands work as written, and give the user a summary: what was built, final metrics, and anything left to do.
