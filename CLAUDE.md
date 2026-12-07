# CLAUDE.md: handoff notes for agents working on this repo

`README.md` is the full specification. This file records how the user wants the work done, the decisions already made with them, the current status, and what remains. Read both before doing anything.

## Working agreement (from the user)

1. **Build phase by phase** (phases listed below). At the end of each phase: run the code, show the user the output (row counts, sample rows, metrics), then **stop for review** before starting the next phase.
2. **Keep README in sync.** If an implementation choice differs from the README, update the README in the same phase and tell the user what changed.
3. **Commit after each phase** with a clear message ending in the Co-Authored-By line. Never commit `.env`, API keys or large data files.
4. **Push only when the user says so.** Remote: `origin` = https://github.com/Quanghng/market-abuse-detection-llm (public).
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
- Each script replaces its own tables (`DELETE` + `INSERT ... BY NAME`). `generate_desk` deletes only `ground_truth` rows of type order/trade, so message ground truth belongs to `generate_messages`.
- IDs: `TR001` traders, `BO001` owners, `ACC0001` accounts, `ORD0000001` orders and `TRD0000001` trades (assigned in time order). Planted cases use `GT-WASH-001`, `GT-SPOOF-`, `GT-RAMP-`, `GT-INS-`, `GT-COL-`. Detected cases must use a different prefix (e.g. `C-0001`).
- Abuse type strings in `ground_truth`: `wash_trading`, `spoofing`, `ramping`, `insider_dealing`, `collusion`.
- `generate_desk.py` works in integer **trading seconds** `g` since the first open (no overnight gaps); `Market.price(sym, g)` is the bar close of that minute.
- Tests use small synthetic fixtures (no network, no real DB). Generators expose a pure `build_*(cfg, ...)` function for this. The shared synthetic-bars desk fixture `setup` lives in `tests/conftest.py`.
- Messages: `MSG000001` ids in time order; external contacts `EXT001`... (not in `accounts`). `generate_messages` reads the desk tables and replaces only `messages` + message `ground_truth`.

## Decisions already agreed (do not re-litigate)

1. **Dates:** 8 symbols (AAPL MSFT NVDA AMZN META TSLA JPM AMD), 2026-11-30 to 2026-12-04, 1-minute bars, regular session. yfinance serves 1-minute data only for ~30 days. The bars snapshot `data/raw/market_bars.csv.gz` is **not committed** (public repo, Yahoo terms); fetch is skipped when the file exists.
2. **Timestamps:** naive America/New_York exchange time everywhere.
3. **Trades:** one side's order id is NULL when the counterparty is outside the desk; internal crosses have both. No partial fills; order status ∈ filled / cancelled / expired.
4. **Ramping rule:** volume share is a share of **desk** volume, and price move is measured on **desk trade prices** in a rolling window (real market volume dwarfs the desk).
5. **Case linking:** insider dealing has no trade rule, so a comms alert links to the **trades** of accounts controlled by the sender or recipient (same symbol, within `linking.window_hours` after the message); overlapping trade alerts are added as extra evidence. Priority = `1 − (1−conf)(1−trade_alert_score)(1−link_bonus)(1−event_bonus)`, which is always above either alert alone.
6. **Events:** created by `generate_desk.py` (not by the messages step): the most abnormal real 30-min moves relative to each symbol's own volatility, 2 per day, labelled as fictional announcements. Insider trades are placed before them in the move's direction.
7. **Evaluation:** a rule alert is a true positive if any of its `evidence_ids` belongs to a planted case of the same abuse type. Precision = TP alerts / alerts; recall = planted cases hit / planted cases. Comms is scored per message (LLM and keyword scored the same way). A linked case is correct if it contains a planted message and a planted trade with the same `case_id`.
8. **Split:** tune thresholds on the first `evaluation.tune_days` (2) days, report final metrics on days 3–5. `evaluate.py` may print a suggested threshold but never rewrites `config.yaml`. Always state which split a number comes from.
9. **Alert status:** `escalated` if the alert is part of a case, else `open`. `closed` comes only from a clearly labelled **simulated analyst review** in the Power BI export (uses ground truth, export only, never seen by detectors). The user has **not confirmed** this yet: ask before implementing Phase 9 (the alternative is dropping `closed`).
10. **No LLM rephrasing** of generated messages: templates with varied slots only. When Phase 4 is done, change README §10's cost line to "classifying" only.
11. **Wash rule:** buyer and seller must be **different accounts** of the same beneficial owner. The same account buying and selling within a minute is day trading (566 such innocent pairs exist).
12. **Planted shapes are independent of rule thresholds** (`planted:` vs `rules:` in config) and deliberately straddle them, so recall < 100 % is expected and fine.
13. Model name `gpt-4o-mini` lives in config (`llm.model`) in case it has been retired.

## Status

| Phase | State | Commit |
|---|---|---|
| 1 Scaffolding (config, schema, Makefile, common.py) | done | `e50a251` |
| 2 Market data (`src/fetch_market_data.py`): 15,600 bars | done | `e5af4a3` |
| 3 Synthetic desk (`src/generate_desk.py`) | done | `a348a33` |
| 4 Synthetic communications (`src/generate_messages.py`) | done | see `git log` |
| 5 Trade surveillance rules | **next** | |
| 6–10 | to do | |

Current desk (seed 42): 88 accounts, 50,000 orders, 20,378 trades, 10 events, 1,652 ground-truth rows (1.76 % of orders planted). Cases: wash 30, spoofing 30, ramping 15, insider 20, collusion 15. Hard negatives: 300 innocent large fast cancels vs 39 planted; 136 innocent different-account same-owner buy/sell pairs within 60 s vs 91 planted. 9 tests pass.

Messages (seed 42): 3,000 = 67 planted (insider 20 messages / 20 cases, collusion 47 / 15 cases) + 120 suspicious-sounding innocent + 2,813 normal. All 67 planted messages are linkable (sender or recipient controls a case account trading the symbol within 48 h after). The current `keyword_baseline` lists hit **0** planted messages and 16 hard negatives: revisit them in Phase 6 (user to decide how). 12 tests pass.

To rebuild the DB from scratch: `python -m src.fetch_market_data && python -m src.generate_desk && python -m src.generate_messages` (bars come from the local snapshot).

## Remaining phases (user's requirements + agreed approach)

**Phase 4: Synthetic communications** (`src/generate_messages.py`)
- ~3,000 trader chat messages over the same days (`messages:` in config); mostly normal desk chatter.
- Planted insider tips and collusion messages tied to specific traders, symbols and times, and to `events`. Derive them from `ground_truth`: for each `GT-INS-*` case, the trades → account → `trader_id` is the **recipient**; the tip comes `tip_before_trade_minutes` before the case's first trade (the sender can be an external contact id, not in `accounts`). For each `GT-COL-*` case, the two traders of the two accounts message each other before or during the window. Planted messages are written to `ground_truth` (entity_type `message`) with the **same case_id** as the trades, so linking is possible.
- Hard negatives: suspicious-sounding but innocent messages (public news, jokes, gossip already public, discussion of the events *after* they happened).
- Varied templates. Avoid giveaway keywords that make classification trivial, and don't write templates around the keyword baseline's lists. The classifier must never see labels or generator details.
- Add a determinism and linkage test.

**Phase 5: Trade surveillance rules**
- One SQL file per rule in `sql/rules/` (`wash_trading.sql`, `spoofing.sql`, `ramping.sql`), thresholds from `config.yaml` passed as **DuckDB parameters** (`$name`), no string-built SQL with user input.
- `src/run_rules.py` runs them and writes `trade_alerts` with `evidence_ids` and a `score`.
- pytest for each rule on small hand-built fixtures: one case that must fire, one hard negative that must not.

**Phase 6: LLM communications surveillance** (`src/classify_messages.py`, `prompts/comms_classifier_v1.md`)
- `gpt-4o-mini`, temperature 0, strict JSON as in README 5.2, validated with Pydantic; invalid responses retried once, then logged and marked `error`.
- Cache by message hash in `llm_cache` (hash includes prompt version and model) so re-runs make no API calls. Small concurrency limit (`llm.max_concurrency`). Print token usage and estimated cost at the end.
- Keyword baseline used when there is no `OPENAI_API_KEY`, and **always** computed for comparison. Results go to `comms_classifications` (both detectors); non-clean ones go to `comms_alerts`.
- **The LLM must never receive trade or order data**: only message text and metadata. Add a test for this.
- **Before calling the API on the full dataset, run on 20 messages (`llm.sample_size`) and show the user the results and cost estimate; wait for approval.**

**Phase 7: Case linking**: `sql/link_cases.sql` + `src/link_cases.py` following README 5.3 and decision 5, producing `cases` and `case_evidence`, priority above either alert alone.

**Phase 8: Evaluation** (`src/evaluate.py`): precision, recall and F1 per rule, for the LLM, for the keyword baseline and at case level; precision/recall curves for the thresholds in `evaluation.sweeps`, saved as PNG in `docs/`. Tune on the first days, report on the rest (decision 8). Fill README §6 only with numbers this run produced.

**Phase 9: Power BI exports** (`src/export_powerbi.py`, run by `make evaluate`): tidy CSV + Parquet in `data/output/`: alerts, cases, messages with labels, orders/trades linked to cases, daily and weekly KPI tables, metrics. The `.pbix` cannot be built, so write `dashboards/POWER_BI_GUIDE.md`: data model (tables and relationships), DAX measures with code (alert counts, escalation rate, precision/recall, week-over-week change), and a page-by-page build guide matching README §7. Update README §7/§8 accordingly.

**Phase 10: Final check**: run the full pipeline from a clean clone with no API key (keyword fallback) and once with a key; both must succeed. Run the tests, check that the README commands work as written, and give the user a summary: what was built, final metrics, total API cost, and anything left to do.
