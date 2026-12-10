# Trade Surveillance Alert Engine

> Detecting market abuse on a simulated trading desk with **rule-based trade surveillance** in SQL, measured against planted cases and reported in **Power BI**.

---

## 1. Why this project

Market abuse (insider dealing, spoofing, wash trading, ramping, marking the close) damages market integrity and exposes banks to regulatory sanctions. Surveillance teams watch what traders do with their orders and trades, and look for patterns that suggest abuse.

This project rebuilds that workflow end to end, on a simulated trading desk:

| Layer | Tool | Why this tool |
|---|---|---|
| Data | Real 1-minute prices + synthetic desk (Python) | Realistic price levels; abuse planted with known answers |
| Trade surveillance | SQL rules (DuckDB) | Precise arithmetic over time windows, deterministic, auditable |
| Evaluation | Python | Precision / recall of every rule against the planted cases |
| Reporting | Power BI | Alert review, rule performance, daily/weekly KPIs |

> **Design principle:** every alert comes from a plain SQL rule whose thresholds live in `config.yaml`, so results are reproducible and an analyst can see exactly why an alert fired.

---

## 2. Architecture

```mermaid
flowchart LR
    A[Real market prices<br/>1-min bars, Alpaca / yfinance] --> B[Synthetic desk generator<br/>accounts, orders, trades,<br/>events, planted abuse]
    B --> C[(DuckDB)]
    C --> E[Trade rules<br/>SQL]
    E --> G[Trade alerts]
    G --> K[Evaluation<br/>precision / recall<br/>vs planted cases]
    C --> M[Random Forest baseline<br/>account x symbol x day] --> K
    G & K --> L[Power BI dashboard]
    C --> R[Front / back-office files<br/>reconciliation, Python + VBA]
```

---

## 3. Market abuse covered

| Type | Plain-language definition | How it is detected here |
|---|---|---|
| **Wash trading** | Trading with yourself to fake activity or volume | Two different accounts of one beneficial owner buy and sell the same number of shares of the same stock within *N* seconds at a near-identical price |
| **Spoofing** | Placing orders you never intend to execute, to move the price | Large order cancelled within *T* seconds, and the same account gets an execution on the opposite side within *W* seconds of placing it |
| **Ramping** | Pushing a price up (or down) through aggressive trading | With at least 3 trades on one side, an account makes up at least *X*% of the desk's volume in a window while the desk's trade price moves at least *Y*% in its direction |
| **Marking the close** | Trading right before the closing bell to push the closing price, which is used to value positions | In the last 10 minutes of the session (from 15:50), with at least 3 trades on one side, an account makes up at least *X*% of the desk's volume in the symbol while the desk's trade price moves at least *Y*% in its direction |
| **Insider dealing** | Trading on important news before it is public | In the 48 hours before a price-moving announcement, an account's net position on the side that profits is at least 3,000 shares and at least 2× its usual daily net position, and the trades that built it are on average at least 1.25× the account's usual trade size (a deliberate bet, not a position drifting up through routine trading) |

---

## 4. Data

All trading activity is **synthetic**. Prices come from **real 1-minute bars** (regular session only) so that the simulated orders sit around realistic price levels.

Bars come from yfinance by default, or from Alpaca (IEX feed) when `ALPACA_API_KEY_ID` and `ALPACA_API_SECRET_KEY` are set in `.env`. They are saved to `data/raw/market_bars.csv.gz` and reused on later runs (delete the file to refetch). The snapshot used for §6 is included in the repo: `data/raw/market_bars.csv.gz`, 15,600 regular-session bars from yfinance (Yahoo Finance), 2026-11-30 to 2026-12-04, so a fresh clone reproduces §6 without fetching. yfinance only serves 1-minute bars for the last ~30 days; to use another week, delete the file and set `market.start_date` / `end_date` in `config.yaml` to a recent week. A fresh fetch (another week, or Alpaca's IEX feed) gives different bars and therefore different numbers from §6.

### Tables

| Table | Key columns |
|---|---|
| `market_bars` | symbol, ts, open, high, low, close, volume |
| `accounts` | account_id, beneficial_owner_id, trader_id, desk, client_type |
| `orders` | order_id, ts, account_id, symbol, side, qty, limit_price, status, cancel_ts |
| `trades` | trade_id, ts, symbol, buy_order_id, sell_order_id, qty, price |
| `events` | symbol, ts, event_type (e.g. earnings), price_move_pct |
| `ground_truth` | entity_id, entity_type (order / trade), abuse_type, case_id |

Detection output (same DB, schema in `sql/schema.sql`):

| Table | Key columns |
|---|---|
| `trade_alerts` | alert_id, rule, account_id, symbol, ts_start, ts_end, score, evidence_ids, status |
| `features` | account_id, symbol, day + the features in §5.4 |
| `feature_labels` | account_id, symbol, day, split, is_abuse, abuse_type |

Timestamps are naive New York exchange time. In `trades`, one order id is empty when the counterparty is outside the desk.

### Volumes (default config)

- ~50,000 orders and ~20,000 trades across 5–10 US stocks over 5 trading days
- ~1–2 % planted abuse, plus **realistic noise** (legitimate cancellations, large institutional orders, large trades before news that are just luck) so that detection is not trivial

### How the desk is simulated (`src/generate_desk.py`)

- **Accounts:** traders manage beneficial owners; about 40 % of owners hold 2–3 accounts (the precondition for wash trading). A few busy accounts trade heavily but are never used for abuse.
- **Events:** the most abnormal real 30-minute moves (relative to each symbol's own volatility, 2 per day) are labelled as fictional announcements (earnings, guidance, ...). Insider trades are placed before them, in the direction of the move.
- **Planted abuse** has its own shape parameters in `config.yaml` (`planted:`), independent of the rule thresholds (`rules:`), and deliberately straddling them: some planted cases fall outside the thresholds, as real abuse would.
- **Hard negatives:** large orders cancelled within seconds with no opposite-side fill (some re-entered on the same side), large institutional orders, TWAP programs with high volume share (also ones finishing at the closing bell), same-owner accounts trading the same side within seconds or opposite sides far apart, large trades shortly before events (half of them on the profitable side by luck), and accounts buying and selling the same stock within a minute (day trading; the wash rule only pairs *different* accounts of one owner).
- Cases are spread round-robin across all days so both the tuning and the test split contain every abuse type. Same seed → identical tables.


---

## 5. How it works

### 5.1 Trade surveillance (SQL)
One SQL file per rule in `sql/rules/` (wash trading, spoofing, ramping, marking the close, insider dealing). Thresholds live in `config.yaml` and are passed to DuckDB as query parameters, so they can be tuned without touching the logic. Each rule writes to a common `trade_alerts` table:

`alert_id, rule, account_id, symbol, ts_start, ts_end, score, evidence_ids, status`

The rules read a `legs` view (one row per desk side of a trade). `evidence_ids` holds the order and trade ids behind the alert, and every alert starts as `open`. A price push in the last minutes of the session looks like both ramping and marking the close, so a ramping alert that shares any order or trade with a marking-the-close alert is dropped: the close alert describes it better.

| Rule | One alert per | `score` |
|---|---|---|
| Wash trading | beneficial owner, symbol and day (`account_id` is the lowest of the accounts involved) | matched buy/sell pairs |
| Spoofing | opposite-side fill (layered orders share it) | cancelled quantity / minimum order size |
| Ramping | run of overlapping flagged windows | highest volume share, % |
| Marking the close | account, symbol, side and day | volume share in the closing window, % |
| Insider dealing | account and event | position / usual daily net position |

"Usual daily net position" is the average, over every symbol and day the account traded, of the absolute difference between shares bought and sold. "Usual trade size" is the account's average trade quantity over the whole week. Both use the whole week and never the planted answers. The look-back counts calendar hours, so on a Monday it would not reach back to Friday (the simulated week has one Monday, its first day).

### 5.2 Evaluation
Every alert is compared with `ground_truth`:

- Precision, recall and F1 **per rule**: an alert is correct if its evidence contains a planted order or trade of the same abuse type; a planted case is found if at least one alert hits it
- Precision and recall for each value of the key thresholds, on the tuning days only
- Thresholds are tuned on the first 2 days; final metrics are reported on the last 3. An alert belongs to the day of its last trade or cancel, a planted case to the day of its last order or trade; a case counts as found even if the alert falls in the other split
- `src/evaluate.py` writes `data/output/metrics.csv`, `data/output/threshold_sweeps.csv` and `docs/threshold_curves.png`, and logs a suggested value per threshold (best F2, which favours recall). It never edits `config.yaml`

### 5.3 Analyst feedback loop
`src/feedback.py` takes the reviewed alerts (closed = false alarm, escalated = real), and for each rule suggests the highest minimum `score` that still keeps at least 90 % of the escalated alerts (`feedback.keep_escalated`). It prints the precision before and after and writes `data/output/feedback.csv`; it never edits `config.yaml`. The reviews are the simulated ones from the Power BI export (they read the planted answers), so this demonstrates the mechanism rather than a real analyst's judgement. Example from the current run: ramping precision 0.86 → 0.92 for the loss of one escalated alert; wash trading and spoofing gain nothing.

### 5.4 Features for an ML baseline
`src/features.py` (run by `make data`) builds table `features` from `sql/features.sql`: one row per account, symbol and day on which the account placed an order. The features use only orders, trades, accounts and events. The planted answers go into a separate table, `feature_labels`, with the same keys plus `split` (tune / test), `is_abuse` and `abuse_type`. These labels are for training and scoring a model only. A test checks that the features stay identical when `ground_truth` is emptied. Settings are under `features:` in `config.yaml`.

| Feature | Meaning |
|---|---|
| `n_orders` | orders placed |
| `n_trades` | orders that were filled |
| `cancel_ratio` | share of orders cancelled |
| `fast_cancels` | orders cancelled within 10 s of being placed |
| `max_order_qty` | largest order, in shares |
| `traded_qty` | shares bought plus shares sold |
| `desk_volume_share_pct` | the account's share of all desk trading in the symbol that day, % |
| `net_qty` | shares bought minus shares sold |
| `price_move_with_side_pct` | price change from the account's first to last trade, % (positive when it moved in the direction the account traded) |
| `close_window_share_pct` | share of the account's traded shares done from 15:50 to the close, % |
| `same_owner_opposite_trades` | fills matched by an opposite-side fill of another account of the same owner within 60 s |
| `trade_size_vs_usual` | average trade size that day ÷ the account's average trade size over the week |
| `hours_to_next_event` | hours from the account's last order to the next announcement in the symbol (48 if none within 48 h) |
| `net_qty_toward_event` | `net_qty` signed by that announcement's price move (positive = positioned to profit; 0 if none within 48 h) |

### 5.5 ML baseline (Random Forest)
`src/train_model.py` (run by `make evaluate`) trains a scikit-learn Random Forest on the tune-day rows of `features` (labels from `feature_labels`) and scores the test-day rows. A row is flagged when the predicted probability is at least 0.5; that cut-off is fixed, not tuned. To compare like with like, the rules are scored at the same grain: a row counts as flagged by the rules when an alert's evidence holds one of that account's orders in that symbol that day (so a wash alert covers both accounts of the owner). Feature importance is sklearn's permutation importance on the test days, chosen instead of SHAP to avoid a heavy extra dependency. The model is seeded from `seed`, so two runs give the same numbers. Settings are under `model:` in `config.yaml`; results go to `data/output/model_metrics.csv`, `data/output/feature_importance.csv` and `docs/feature_importance.png`.

### 5.6 Trade reconciliation (Python + Excel VBA)
A bank books every trade twice, in the front office (the desk) and the back office (settlement), and checks that both agree. `src/make_recon_files.py` writes both files from `trades` into `data/output/recon/` and plants breaks in the back-office copy, each on a different trade: 8 missing trades, 8 wrong quantities, 8 wrong prices and 8 duplicates (`recon:` in `config.yaml`). `src/reconcile.py` matches the two files on `trade_id` and writes every difference to `breaks.csv`; on the current desk it reports 32 breaks and finds all 32 planted ones, nothing else. `excel/Reconcile.bas` is the same match as an Excel macro; `excel/README.md` explains how to run it. The Python version is the tested reference: the macro could not be run here (no Excel) and was checked by reading it.

> Recall is prioritized: in surveillance, a missed case costs far more than a false alarm. Precision is still tracked, because too many false alarms overwhelm analysts.

---

## 6. Results

Test split (2026-12-02 to 2026-12-04), seed 42, thresholds as in `config.yaml`:

| Detector | Precision | Recall | F1 | Alerts | Cases found |
|---|---|---|---|---|---|
| Wash trading (SQL) | 1.00 | 0.89 | 0.94 | 16 | 16 of 18 |
| Spoofing (SQL) | 0.92 | 0.61 | 0.73 | 12 | 11 of 18 |
| Ramping (SQL) | 0.75 | 1.00 | 0.86 | 12 | 9 of 9 |
| Marking the close (SQL) | 0.78 | 0.58 | 0.67 | 9 | 7 of 12 |
| Insider dealing (SQL) | 0.11 | 0.40 | 0.17 | 37 | 4 of 10 |

How to read this:

- **Wash trading** finds most cases. Innocent buy/sell pairs between accounts of one owner used to make up about two alerts in three; requiring both legs to be the same number of shares (so the owner's position does not change) removed them: test alerts 43 → 16, precision 0.37 → 1.00, no case lost. It was chosen on the tune days, where it beat "at least 2 matched pairs a day" and "both accounts buy and sell" on F2. Caveat: the simulator always plants wash legs of exactly equal size, so a real wash trader who varies sizes a little would slip through at 0 %; the sweep shows the cost of allowing a tolerance.
- **Spoofing** alerts are nearly always right, but the rule misses cases that fall outside its limits.
- **Ramping** finds every case. A bunch of trades that pushes the price at the close also looks like ramping; those alerts are left to the marking-the-close rule (§5.1), which lifted ramping precision from 0.60 to 0.75 without losing a case.
- **Marking the close** is accurate when it fires; it misses planted cases whose price push or volume share falls under the thresholds. Its volume-share threshold was lowered from 30 % to 20 % on the tune days (the best F2 there), not on the test days.
- **Insider dealing** is still the weakest rule: from trades alone, a lucky large position looks like an informed one. Requiring the position to be built with bigger-than-usual trades (chosen on the tune days, where it beat "one-sided trading", "close to the event" and "rarely traded the symbol before" on F2) cut test alerts from 65 to 37 (precision 0.06 → 0.11) without losing a case.

![Precision and recall by threshold on the tuning days](docs/threshold_curves.png)

### Rules vs a Random Forest (§5.5)

Test split, one row per account × symbol × day (2,112 rows, 84 with planted abuse). The model was trained on the 1,408 tune-day rows (67 positive).

| Detector | Rows flagged | Correct | Precision | Recall | F1 |
|---|---|---|---|---|---|
| SQL rules (any rule) | 119 | 67 | 0.56 | 0.80 | 0.66 |
| Random Forest | 98 | 60 | 0.61 | 0.71 | 0.66 |

Recall by abuse type (a row with two planted types counts for both):

| Abuse type | Positive rows | SQL rules | Random Forest |
|---|---|---|---|
| Wash trading | 36 | 0.89 | 0.75 |
| Spoofing | 18 | 0.78 | 0.56 |
| Ramping | 9 | 1.00 | 1.00 |
| Marking the close | 12 | 0.67 | 0.92 |
| Insider dealing | 13 | 0.62 | 0.54 |

In plain words: a model that only saw two days of labelled examples does about as well overall as the hand-written rules (same F1, 0.66). It raises fewer flags and finds fewer cases: it does better on marking the close and worse on wash trading and spoofing. These are small samples (9 to 36 positive rows per type, all planted by our own simulator), so a difference of one or two rows moves a number a lot, and the comparison says little about real data. The model also cannot say *why* it flagged a row, which the rules can. The two features it leans on most are same-owner opposite trades and the largest order size (below); shuffling most other features hardly changes its results.

![Permutation importance of the Random Forest features on the test days](docs/feature_importance.png)

---

## 7. Power BI dashboard

`python -m src.export_powerbi` writes tidy CSV and Parquet tables to `data/output/` (alerts, alert evidence, events, prices, accounts, date/symbol/rule dimensions, daily and weekly KPIs, metrics, threshold sweeps). The `.pbix` is not in the repo: [`dashboards/POWER_BI_GUIDE.md`](dashboards/POWER_BI_GUIDE.md) gives the data model, the DAX measures and the page layout to build it in Power BI Desktop.

**Alert status is simulated.** The rules only write `open`. In the export, alerts before the newest trading day are labelled `escalated` (hits a planted case) or `closed` (does not) by a script that reads the planted answers; the newest day stays `open`. Every alert row says so in `review_source`. Set `export.simulated_review: false` to keep everything `open`.

| Page | Content |
|---|---|
| **Overview** | Alerts per day and per type, open vs closed, top accounts and symbols |
| **Alert review** | Select an alert → its orders and trades on the price timeline, with events |
| **Rule performance** | Precision / recall per detector vs alert volume |
| **Reporting** | Daily and weekly KPI tables (alerts raised, escalated, closed) |

---

## 8. Project structure

```
market-abuse-detection/
├── config.yaml                 # thresholds, symbols, dates, volumes, seed
├── data/
│   ├── surveillance.duckdb     # built by the pipeline (not committed)
│   ├── raw/                    # market bars snapshot (committed, 2026-11-30 to 2026-12-04)
│   └── output/                 # CSV/Parquet tables for Power BI (not committed)
├── sql/
│   ├── schema.sql
│   ├── features.sql            # account x symbol x day features (ML baseline)
│   ├── labels.sql              # their labels, from ground_truth
│   ├── rules/
│   │   ├── wash_trading.sql
│   │   ├── spoofing.sql
│   │   ├── ramping.sql
│   │   ├── marking_close.sql
│   │   └── insider_dealing.sql
├── src/
│   ├── common.py               # config, DuckDB connection (applies schema), logging
│   ├── fetch_market_data.py
│   ├── generate_desk.py        # accounts, orders, trades + planted cases
│   ├── features.py             # builds features + feature_labels
│   ├── run_rules.py
│   ├── feedback.py             # suggested minimum scores from reviewed alerts
│   ├── evaluate.py             # precision/recall per rule, threshold curves
│   ├── train_model.py          # Random Forest baseline vs the rules
│   ├── export_powerbi.py       # CSV/Parquet exports for Power BI
│   ├── make_recon_files.py     # front/back-office trade files with planted breaks
│   └── reconcile.py            # matches them and lists the breaks
├── excel/
│   ├── Reconcile.bas           # the same reconciliation as an Excel VBA macro
│   └── README.md               # how to run it
├── tests/                      # pytest: schema, rules on hand-built fixtures, ...
├── dashboards/
│   └── POWER_BI_GUIDE.md       # data model, DAX, pages (the .pbix is built by hand)
├── docs/                       # threshold_curves.png, feature_importance.png
├── Makefile
├── requirements.txt
└── .env.example                # optional ALPACA keys (never commit .env)
```

---

## 9. Getting started

```bash
git clone https://github.com/Quanghng/market-abuse-detection.git
cd market-abuse-detection
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # optional: Alpaca keys

make data        # fetch prices + generate the desk + ML features
make detect      # SQL rules
make evaluate    # metrics + exports for Power BI + ML baseline
make recon       # front/back-office trade files + reconciliation
make test        # pytest
make all         # data + detect + evaluate + recon
```

Requires Python 3.11+ (developed on 3.12) and GNU make (Windows: `choco install make`). Without make, run the commands listed under each target in the `Makefile`, e.g. `python -m src.run_rules`.

Then follow `dashboards/POWER_BI_GUIDE.md` to build the report on `data/output/`.

---

## 10. Cost

| Item | Cost |
|---|---|
| Market data (Alpaca free plan / yfinance) | $0 |
| Power BI Desktop | $0 |

Everything runs locally; no paid API is needed.

---

## 11. Limitations

- **Synthetic data:** planted patterns are cleaner than real abuse; real-world precision would be lower.
- **Simplified market:** no full order book, no cross-venue activity; the bars (yfinance, or IEX via Alpaca, which covers only a small share of US volume) are used as reference prices only. The committed snapshot (yfinance, 2026-11-30 to 2026-12-04) fixes the §6 numbers; a fresh fetch may give different bars and different numbers.
- **Trades only:** real surveillance also reviews chats and emails; here insider dealing is inferred from trading behaviour alone, which is much harder to separate from lucky trades.
- **Rules are illustrative**, not calibrated to any regulator's or bank's thresholds.

## 12. Next steps

- Add communications surveillance (e.g. a classifier on trader chats) and link flagged messages to trade alerts
- Grow the ML baseline (§5.5): more labelled days, a tuned probability cut-off, SHAP explanations per flagged row

---

## Disclaimer

Educational project. All accounts, traders, orders and trades are fictional. Not affiliated with any financial institution.