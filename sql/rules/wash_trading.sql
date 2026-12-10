-- Wash trading: two different accounts of one beneficial owner buy and sell the same stock
-- at nearly the same time and price, for the same number of shares (the legs cancel out, so the
-- owner's position does not change). One alert per owner, symbol and day.
-- score = number of matched buy/sell pairs.
WITH owned AS (
    SELECT l.*, a.beneficial_owner_id AS owner_id FROM legs l JOIN accounts a USING (account_id)
), pairs AS (
    SELECT b.owner_id, b.symbol, CAST(b.ts AS DATE) AS trade_date,
           b.account_id AS buyer, s.account_id AS seller,
           least(b.ts, s.ts) AS first_ts, greatest(b.ts, s.ts) AS last_ts,
           [b.trade_id, b.order_id, s.trade_id, s.order_id] AS ids
    FROM owned b JOIN owned s
      ON s.owner_id = b.owner_id AND s.symbol = b.symbol AND s.account_id <> b.account_id
    WHERE b.side = 'buy' AND s.side = 'sell'
      AND CAST(b.ts AS DATE) = CAST(s.ts AS DATE)
      AND abs(epoch(b.ts) - epoch(s.ts)) <= $max_seconds_between_legs
      AND abs(b.price - s.price) / s.price * 100 <= $max_price_diff_pct
      AND abs(b.qty - s.qty) / greatest(b.qty, s.qty) * 100 <= $max_qty_diff_pct
)
SELECT min(least(buyer, seller)) AS account_id, symbol,
       min(first_ts) AS ts_start, max(last_ts) AS ts_end,
       CAST(count(*) AS DOUBLE) AS score,
       list_sort(list_distinct(flatten(list(ids)))) AS evidence_ids
FROM pairs
GROUP BY owner_id, symbol, trade_date
