# Trade Surveillance Alert Engine

> Detecting market abuse by combining **rule-based trade surveillance** with **LLM-based communications surveillance**, linked into investigation-ready cases and reported in **Power BI**.

---

## 1. Why this project

Market abuse (insider dealing, spoofing, wash trading, ramping) damages market integrity and exposes banks to regulatory sanctions. Surveillance teams monitor two things:

1. **Trades and orders**: unusual patterns in what traders do.
2. **Communications**: what traders say in chats and emails.

Real investigations get strongest when both line up: *a trader received a tip, then traded before the price moved.*

This project rebuilds that workflow end to end, on a simulated trading desk:

| Layer | Tool | Why this tool |
|---|---|---|
| Trade surveillance | SQL rules (DuckDB) | Precise arithmetic over time windows, deterministic, auditable |
| Communications surveillance | LLM (gpt-4o-mini) | Understanding intent in free text, which rules handle poorly |
| Case linking | SQL | Joins comms alerts and trade alerts by account, symbol and time |
| Reporting | Power BI | Alert review, rule performance, daily/weekly KPIs |

> **Design principle:** the LLM never reads raw trade data. Numeric pattern detection stays in SQL, where it is reproducible and explainable; the LLM is used only where language understanding is needed.

---

## 2. Architecture

```mermaid
flowchart LR
    A[Real market prices<br/>1-min bars, Alpaca / yfinance] --> B[Synthetic desk generator<br/>accounts, orders, trades]
    B --> C[(DuckDB)]
    D[Synthetic trader chats<br/>normal + planted cases] --> C
    C --> E[Trade rules<br/>SQL]
    C --> F[Comms classifier<br/>LLM]
    E --> G[Trade alerts]
    F --> H[Comms alerts]
    G --> I[Case linking<br/>account + symbol + time]
    H --> I
    I --> J[Cases with priority score]
    G & H & J --> K[Evaluation<br/>precision / recall]
    G & H & J --> L[Power BI dashboard]
```

---

## 3. Market abuse covered

| Type | Plain-language definition | How it is detected here |
|---|---|---|
| **Wash trading** | Trading with yourself to fake activity or volume | Buyer and seller share the same beneficial owner, trade within *N* seconds at a near-identical price |
| **Spoofing** | Placing orders you never intend to execute, to move the price | Large order cancelled within *T* seconds, followed by an execution on the opposite side |
| **Ramping** | Pushing a price up (or down) through aggressive trading | One account takes over *X*% of volume in a window while the price moves more than *Y*% |
| **Insider dealing** | Trading on material non-public information | LLM flags a "tip" message, then the recipient trades that symbol before a price move |
| **Collusion** | Traders coordinating to manipulate a price | LLM flags coordination messages, linked to trades by the accounts involved |

---

## 4. Data

All trading activity and messages are **synthetic**. Prices come from **real 1-minute bars** (regular session only) so that the simulated orders sit around realistic price levels.

Bars come from yfinance by default, or from Alpaca (IEX feed) when `ALPACA_API_KEY_ID` and `ALPACA_API_SECRET_KEY` are set in `.env`. They are saved to `data/raw/market_bars.csv.gz` and reused on later runs (delete the file to refetch). The snapshot is not committed (Yahoo terms), and yfinance only serves 1-minute bars for the last ~30 days, so on a fresh clone set `market.start_date` / `end_date` in `config.yaml` to a recent week.

### Tables

| Table | Key columns |
|---|---|
| `market_bars` | symbol, ts, open, high, low, close, volume |
| `accounts` | account_id, beneficial_owner_id, trader_id, desk, client_type |
| `orders` | order_id, ts, account_id, symbol, side, qty, limit_price, status, cancel_ts |
| `trades` | trade_id, ts, symbol, buy_order_id, sell_order_id, qty, price |
| `messages` | message_id, ts, sender_trader_id, recipient_trader_id, channel, text (external contacts are `EXT...`) |
| `events` | symbol, ts, event_type (e.g. earnings), price_move_pct |
| `ground_truth` | entity_id, entity_type (order / trade / message), abuse_type, case_id |

Detection and linking outputs (same DB, schema in `sql/schema.sql`):

| Table | Key columns |
|---|---|
| `trade_alerts` | alert_id, rule, account_id, symbol, ts_start, ts_end, score, evidence_ids, status |
| `comms_classifications` | message_id, detector (llm / keyword), label, symbols_mentioned, confidence, reason |
| `comms_alerts` | alert_id, detector, message_id, label, confidence, status (non-`clean` classifications) |
| `llm_cache` | msg_hash, prompt_version, model, response_json, input/output tokens |
| `cases` | case_id, comms_alert_id, trader_id, symbol, ts_message, ts_first_trade, event_ts, priority_score, status |
| `case_evidence` | case_id, entity_type, entity_id |

Timestamps are naive New York exchange time. In `trades`, one order id is empty when the counterparty is outside the desk.

### Volumes (default config)

- ~50,000 orders and ~20,000 trades across 5–10 US stocks over 5 trading days
- ~3,000 chat messages
- ~1–2 % planted abuse, plus **realistic noise** (legitimate cancellations, large institutional orders, market chatter that sounds suspicious but isn't) so that detection is not trivial

### How the desk is simulated (`src/generate_desk.py`)

- **Accounts:** traders manage beneficial owners; about 40 % of owners hold 2–3 accounts (the precondition for wash trading). A few busy accounts trade heavily but are never used for abuse.
- **Events:** the most abnormal real 30-minute moves (relative to each symbol's own volatility, 2 per day) are labelled as fictional announcements (earnings, guidance, ...). Insider trades are placed before them, in the direction of the move.
- **Planted abuse** has its own shape parameters in `config.yaml` (`planted:`), independent of the rule thresholds (`rules:`), and deliberately straddling them: some planted cases fall outside the thresholds, as real abuse would.
- **Hard negatives:** large orders cancelled within seconds with no opposite-side fill (some re-entered on the same side), large institutional orders, TWAP programs with high volume share, same-owner accounts trading the same side within seconds or opposite sides far apart, and accounts buying and selling the same stock within a minute (day trading; the wash rule only pairs *different* accounts of one owner).
- Cases are spread round-robin across all days so both the tuning and the test split contain every abuse type. Same seed → identical tables.

### How the chats are simulated (`src/generate_messages.py`)

- **Normal chatter** (~94 %): market color, order handling, admin, small talk, and messages with brokers and clients outside the desk (`EXT001`...).
- **Planted messages** come from the desk's ground truth and carry the **same `case_id`** as the planted trades:
  - *Insider dealing:* one tip per case, sent to the trader of the insider account 10–240 minutes before the first trade. It names the symbol (ticker or company name), the coming event, its direction and its timing. The tip comes from an external contact or from another trader.
  - *Collusion:* 2–4 messages between the two traders of the case, starting before the first trade and continuing during the trading window.
- **Hard negatives** (120): talk about the events *after* they happened, jokes, gossip that is already public, and legitimate coordination (client programs, internal crosses). They use some of the same vocabulary as the planted messages.
- Templates with varied slots only, no LLM rephrasing. Same seed → identical messages.

---

## 5. How it works

### 5.1 Trade surveillance (SQL)
One SQL file per rule in `sql/rules/`. Thresholds live in `config.yaml` so they can be tuned without touching the logic. Each rule writes to a common `trade_alerts` table:

`alert_id, rule, account_id, symbol, ts_start, ts_end, score, evidence_ids, status`

### 5.2 Communications surveillance (LLM)
Each message is classified by `gpt-4o-mini` with a fixed JSON output:

```json
{
  "label": "insider_info | collusion | suspicious_coordination | clean",
  "symbols_mentioned": ["XYZ"],
  "confidence": 0.0,
  "reason": "one sentence explaining the decision"
}
```

- Temperature 0 and a fixed prompt version, for reproducibility
- Results cached by message hash, so re-runs cost nothing
- Messages labelled anything other than `clean` become `comms_alerts`

### 5.3 Case linking
A comms alert and a trade alert are linked into one **case** when:

- the trader in the message controls the account that traded, **and**
- the symbol matches, **and**
- the trade happens within a configurable window after the message (e.g. 48 h), ideally before a price-moving event.

Linked cases get a higher priority score than either alert alone, which mirrors how analysts escalate.

### 5.4 Evaluation
Every alert is compared with `ground_truth`:

- Precision, recall and F1 **per rule** and for the LLM classifier
- Precision/recall curve for each key threshold
- Case-level recall: how many planted insider/collusion cases are fully reconstructed

> Recall is prioritized: in surveillance, a missed case costs far more than a false alarm. Precision is still tracked, because too many false alarms overwhelm analysts.

---

## 6. Results

> *Fill in after running `make evaluate`.*

| Detector | Precision | Recall | F1 | Alerts |
|---|---|---|---|---|
| Wash trading (SQL) | – | – | – | – |
| Spoofing (SQL) | – | – | – | – |
| Ramping (SQL) | – | – | – | – |
| Comms classifier (LLM) | – | – | – | – |
| **Linked cases** | – | – | – | – |

---

## 7. Power BI dashboard

`dashboards/trade_surveillance.pbix`, connected to the CSV/Parquet exports in `data/output/`.

| Page | Content |
|---|---|
| **Overview** | Alerts per day and per type, open vs closed, top accounts and symbols |
| **Case review** | Select a case → messages, orders and trades on a price timeline |
| **Comms** | Flagged messages by label, confidence distribution, top senders |
| **Rule performance** | Precision / recall per detector vs alert volume |
| **Reporting** | Daily and weekly KPI tables (alerts raised, escalated, closed, linked cases) |

*Screenshots in `docs/screenshots/`.*

---

## 8. Project structure

```
market-abuse-detection-llm/
├── config.yaml                 # thresholds, symbols, dates, volumes, seed
├── data/
│   ├── surveillance.duckdb     # built by the pipeline (not committed)
│   ├── raw/                    # market bars
│   └── output/                 # alerts, cases, metrics (for Power BI)
├── sql/
│   ├── schema.sql
│   ├── rules/
│   │   ├── wash_trading.sql
│   │   ├── spoofing.sql
│   │   └── ramping.sql
│   └── link_cases.sql
├── src/
│   ├── common.py               # config, DuckDB connection (applies schema), logging
│   ├── fetch_market_data.py
│   ├── generate_desk.py        # accounts, orders, trades + planted cases
│   ├── generate_messages.py    # synthetic chats + planted cases
│   ├── run_rules.py
│   ├── classify_messages.py    # LLM comms surveillance
│   ├── link_cases.py
│   ├── evaluate.py
│   └── export_powerbi.py       # CSV/Parquet exports for Power BI
├── tests/                      # pytest: schema, rules on hand-built fixtures, ...
├── prompts/
│   └── comms_classifier_v1.md
├── dashboards/
│   └── trade_surveillance.pbix
├── docs/screenshots/
├── Makefile
├── requirements.txt
└── .env.example                # OPENAI_API_KEY, ALPACA keys (never commit .env)
```

---

## 9. Getting started

```bash
git clone https://github.com/Quanghng/market-abuse-detection-llm.git
cd market-abuse-detection-llm
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env            # add your API keys

make data        # fetch prices + generate desk and messages
make detect      # SQL rules + LLM classifier
make link        # build cases
make evaluate    # metrics + exports for Power BI
make test        # pytest
make all         # data + detect + link + evaluate
```

Requires Python 3.11+ (developed on 3.12) and GNU make (Windows: `choco install make`). Without make, run the commands listed under each target in the `Makefile`, e.g. `python -m src.run_rules`.

Open `dashboards/trade_surveillance.pbix` in Power BI Desktop and refresh.

Without an OpenAI key, `make detect` falls back to a keyword baseline for comms. This also gives a comparison point for the LLM.

---

## 10. Cost

| Item | Cost |
|---|---|
| Market data (Alpaca free plan / yfinance) | $0 |
| Power BI Desktop | $0 |
| LLM: classifying ~3,000 messages with gpt-4o-mini | < $1 per full run |

Results are cached, so re-running the pipeline does not call the API again. A $5 spending limit on the API account is more than enough.

---

## 11. Limitations

- **Synthetic data:** planted patterns are cleaner than real abuse; real-world precision would be lower.
- **Simplified market:** no full order book, no cross-venue activity; the bars (yfinance, or IEX via Alpaca, which covers only a small share of US volume) are used as reference prices only.
- **LLM risk:** classifications can be wrong or inconsistent; in this design the LLM **only raises alerts for human review** and never closes or escalates a case on its own.
- **Rules are illustrative**, not calibrated to any regulator's or bank's thresholds.

## 12. Next steps

- Add an ML model (e.g. Random Forest + SHAP) on trade features to compare with the rules
- Add a "marking the close" rule
- Add an analyst feedback loop: closed false positives used to tune thresholds
- Add a VBA/Excel reconciliation module between front-office and back-office trade files

---

## Disclaimer

Educational project. All accounts, traders, orders and messages are fictional. Not affiliated with any financial institution.