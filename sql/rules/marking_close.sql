-- Marking the close: in the closing window of a session (from $window_start to the bell), an account
-- makes several trades on one side that are a large share of the desk's volume in that symbol, while
-- the desk trade price moves in its direction. One alert per account, symbol, side and day.
-- score = volume share (%).
WITH desk AS (
    SELECT symbol, CAST(ts AS DATE) AS day, sum(qty) AS desk_qty, arg_min(price, (ts, trade_id)) AS start_price
    FROM trades
    WHERE CAST(ts AS TIME) >= CAST($window_start AS TIME)
    GROUP BY ALL
), own AS (
    SELECT account_id, symbol, CAST(ts AS DATE) AS day, side,
           sum(qty) AS own_qty, count(*) AS n_trades, min(ts) AS ts_start, max(ts) AS ts_end,
           arg_max(price, (ts, trade_id)) AS end_price,
           list_sort(flatten(list([trade_id, order_id]))) AS evidence_ids
    FROM legs
    WHERE CAST(ts AS TIME) >= CAST($window_start AS TIME)
    GROUP BY ALL
)
SELECT o.account_id, o.symbol, o.ts_start, o.ts_end, 100.0 * o.own_qty / d.desk_qty AS score, o.evidence_ids
FROM own o JOIN desk d USING (symbol, day)
WHERE o.n_trades >= $min_trades
  AND 100.0 * o.own_qty / d.desk_qty >= $min_volume_share_pct
  AND (o.end_price / d.start_price - 1) * 100 * CASE o.side WHEN 'buy' THEN 1 ELSE -1 END >= $min_price_move_pct
