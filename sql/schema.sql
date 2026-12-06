-- Schema for data/surveillance.duckdb. Idempotent: safe to run on every connect.
-- Timestamps are naive America/New_York exchange time.

-- ---------- inputs (README section 4) ----------
CREATE TABLE IF NOT EXISTS market_bars (
    symbol      VARCHAR   NOT NULL,
    ts          TIMESTAMP NOT NULL,
    open        DOUBLE,
    high        DOUBLE,
    low         DOUBLE,
    close       DOUBLE,
    volume      BIGINT,
    PRIMARY KEY (symbol, ts)
);

CREATE TABLE IF NOT EXISTS accounts (
    account_id          VARCHAR PRIMARY KEY,
    beneficial_owner_id VARCHAR NOT NULL,
    trader_id           VARCHAR NOT NULL,
    desk                VARCHAR,
    client_type         VARCHAR
);

CREATE TABLE IF NOT EXISTS orders (
    order_id    VARCHAR PRIMARY KEY,
    ts          TIMESTAMP NOT NULL,
    account_id  VARCHAR NOT NULL,
    symbol      VARCHAR NOT NULL,
    side        VARCHAR NOT NULL CHECK (side IN ('buy', 'sell')),
    qty         INTEGER NOT NULL CHECK (qty > 0),
    limit_price DOUBLE,
    status      VARCHAR NOT NULL CHECK (status IN ('filled', 'cancelled', 'expired')),
    cancel_ts   TIMESTAMP
);

-- One side is NULL when the counterparty is outside the desk.
CREATE TABLE IF NOT EXISTS trades (
    trade_id      VARCHAR PRIMARY KEY,
    ts            TIMESTAMP NOT NULL,
    symbol        VARCHAR NOT NULL,
    buy_order_id  VARCHAR,
    sell_order_id VARCHAR,
    qty           INTEGER NOT NULL CHECK (qty > 0),
    price         DOUBLE NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
    message_id          VARCHAR PRIMARY KEY,
    ts                  TIMESTAMP NOT NULL,
    sender_trader_id    VARCHAR NOT NULL,
    recipient_trader_id VARCHAR NOT NULL,
    channel             VARCHAR,
    text                VARCHAR NOT NULL
);

CREATE TABLE IF NOT EXISTS events (
    symbol         VARCHAR   NOT NULL,
    ts             TIMESTAMP NOT NULL,
    event_type     VARCHAR   NOT NULL,
    price_move_pct DOUBLE
);

-- Planted abuse. case_id here is the planted case (GT-...), not a detected case.
CREATE TABLE IF NOT EXISTS ground_truth (
    entity_id   VARCHAR NOT NULL,
    entity_type VARCHAR NOT NULL CHECK (entity_type IN ('order', 'trade', 'message')),
    abuse_type  VARCHAR NOT NULL,
    case_id     VARCHAR NOT NULL,
    PRIMARY KEY (entity_type, entity_id)
);

-- ---------- detection outputs ----------
CREATE TABLE IF NOT EXISTS trade_alerts (
    alert_id     VARCHAR PRIMARY KEY,
    rule         VARCHAR NOT NULL,
    account_id   VARCHAR NOT NULL,
    symbol       VARCHAR NOT NULL,
    ts_start     TIMESTAMP NOT NULL,
    ts_end       TIMESTAMP NOT NULL,
    score        DOUBLE,
    evidence_ids VARCHAR[],
    status       VARCHAR NOT NULL DEFAULT 'open'
);

-- Every message x detector (llm | keyword); kept whole for precision/recall curves.
CREATE TABLE IF NOT EXISTS comms_classifications (
    message_id        VARCHAR NOT NULL,
    detector          VARCHAR NOT NULL CHECK (detector IN ('llm', 'keyword')),
    label             VARCHAR NOT NULL CHECK (label IN ('insider_info', 'collusion', 'suspicious_coordination', 'clean', 'error')),
    symbols_mentioned VARCHAR[],
    confidence        DOUBLE,
    reason            VARCHAR,
    PRIMARY KEY (message_id, detector)
);

-- Classifications whose label is not clean (README 5.2).
CREATE TABLE IF NOT EXISTS comms_alerts (
    alert_id          VARCHAR PRIMARY KEY,
    detector          VARCHAR NOT NULL,
    message_id        VARCHAR NOT NULL,
    label             VARCHAR NOT NULL,
    symbols_mentioned VARCHAR[],
    confidence        DOUBLE,
    reason            VARCHAR,
    status            VARCHAR NOT NULL DEFAULT 'open'
);

-- Raw LLM responses keyed by hash(prompt_version, model, message text + metadata).
CREATE TABLE IF NOT EXISTS llm_cache (
    msg_hash       VARCHAR PRIMARY KEY,
    prompt_version VARCHAR NOT NULL,
    model          VARCHAR NOT NULL,
    response_json  VARCHAR,
    input_tokens   INTEGER,
    output_tokens  INTEGER,
    created_at     TIMESTAMP DEFAULT current_timestamp
);

-- ---------- case linking ----------
CREATE TABLE IF NOT EXISTS cases (
    case_id        VARCHAR PRIMARY KEY,
    comms_alert_id VARCHAR NOT NULL,
    trader_id      VARCHAR NOT NULL,
    symbol         VARCHAR NOT NULL,
    ts_message     TIMESTAMP NOT NULL,
    ts_first_trade TIMESTAMP,
    ts_last_trade  TIMESTAMP,
    event_ts       TIMESTAMP,
    priority_score DOUBLE NOT NULL,
    status         VARCHAR NOT NULL DEFAULT 'open'
);

CREATE TABLE IF NOT EXISTS case_evidence (
    case_id     VARCHAR NOT NULL,
    entity_type VARCHAR NOT NULL CHECK (entity_type IN ('message', 'order', 'trade', 'trade_alert', 'comms_alert')),
    entity_id   VARCHAR NOT NULL,
    PRIMARY KEY (case_id, entity_type, entity_id)
);
