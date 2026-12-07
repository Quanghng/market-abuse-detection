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

CREATE TABLE IF NOT EXISTS events (
    symbol         VARCHAR   NOT NULL,
    ts             TIMESTAMP NOT NULL,
    event_type     VARCHAR   NOT NULL,
    price_move_pct DOUBLE
);

-- Planted abuse. case_id here is the planted case (GT-...), not a detected case.
CREATE TABLE IF NOT EXISTS ground_truth (
    entity_id   VARCHAR NOT NULL,
    entity_type VARCHAR NOT NULL CHECK (entity_type IN ('order', 'trade')),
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

-- One row per desk side of a trade (an internal cross gives two rows). Used by sql/rules/.
CREATE OR REPLACE VIEW legs AS
SELECT t.trade_id, t.ts, t.symbol, t.qty, t.price, o.order_id, o.account_id, o.side
FROM trades t JOIN orders o ON o.order_id = t.buy_order_id
UNION ALL
SELECT t.trade_id, t.ts, t.symbol, t.qty, t.price, o.order_id, o.account_id, o.side
FROM trades t JOIN orders o ON o.order_id = t.sell_order_id;
