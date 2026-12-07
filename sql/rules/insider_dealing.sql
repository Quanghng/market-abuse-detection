-- Insider dealing: before an announcement, an account builds a net position on the side that
-- profits from the move, much larger than its usual daily net position.
-- One alert per account and event. score = position / usual position.
WITH signed AS (
    SELECT *, CASE side WHEN 'buy' THEN qty ELSE -qty END AS signed_qty FROM legs
), usual AS (  -- mean absolute net position per symbol and day traded, over all data
    SELECT account_id, avg(abs(net_qty)) AS usual_qty
    FROM (SELECT account_id, symbol, CAST(ts AS DATE) AS trade_date, sum(signed_qty) AS net_qty
          FROM signed GROUP BY ALL)
    GROUP BY account_id
), before_event AS (
    -- shortcut: calendar hours, so a Monday look-back misses Friday; count trading time if weeks are added
    SELECT s.account_id, s.symbol, e.ts AS event_ts,
           sum(s.signed_qty * sign(e.price_move_pct)) AS position_qty,
           min(s.ts) AS ts_start, max(s.ts) AS ts_end,
           -- only the trades on the profitable side are evidence
           flatten(list([s.trade_id, s.order_id]) FILTER (WHERE s.signed_qty * e.price_move_pct > 0)) AS ids
    FROM events e JOIN signed s
      ON s.symbol = e.symbol AND s.ts < e.ts AND s.ts >= e.ts - to_hours($lookback_hours)
    GROUP BY s.account_id, s.symbol, e.ts
)
SELECT b.account_id, b.symbol, b.ts_start, b.ts_end,
       b.position_qty / u.usual_qty AS score,
       list_sort(list_distinct(b.ids)) AS evidence_ids
FROM before_event b JOIN usual u USING (account_id)
WHERE b.position_qty >= $min_position_qty
  AND b.position_qty >= $min_size_multiple * u.usual_qty
