-- Ramping: in a rolling window ending at one of its trades, an account makes several trades on one
-- side that are a large share of the desk's volume, while the desk trade price moves that way.
-- Overlapping flagged windows are merged into one alert. score = highest volume share (%).
WITH windows AS (  -- one window per (trade, account) as window end
    SELECT e.trade_id AS end_trade, e.account_id, e.symbol, e.side, e.ts AS end_ts, e.price AS end_price,
           sum(d.qty) AS desk_qty,
           arg_min(d.price, (d.ts, d.trade_id)) AS start_price
    FROM legs e JOIN trades d
      ON d.symbol = e.symbol AND d.ts <= e.ts AND d.ts >= e.ts - to_minutes($window_minutes)
    GROUP BY ALL
), own AS (        -- the account's own trades inside each window
    SELECT w.end_trade, w.account_id, w.symbol, w.side, w.end_ts, w.end_price, w.start_price, w.desk_qty,
           sum(l.qty) AS own_qty, count(*) AS n_trades, min(l.ts) AS first_ts,
           flatten(list([l.trade_id, l.order_id])) AS ids
    FROM windows w JOIN legs l
      ON l.account_id = w.account_id AND l.symbol = w.symbol AND l.side = w.side
     AND l.ts <= w.end_ts AND l.ts >= w.end_ts - to_minutes($window_minutes)
    GROUP BY ALL
), flagged AS (
    SELECT *, 100.0 * own_qty / desk_qty AS share_pct FROM own
    WHERE n_trades >= $min_trades
      AND 100.0 * own_qty / desk_qty >= $min_volume_share_pct
      AND (end_price / start_price - 1) * 100 * CASE side WHEN 'buy' THEN 1 ELSE -1 END >= $min_price_move_pct
), marked AS (     -- 1 where a window does not overlap any earlier one
    SELECT *, CASE WHEN first_ts <= max(end_ts) OVER (
                 PARTITION BY account_id, symbol, side ORDER BY first_ts, end_ts, end_trade
                 ROWS BETWEEN UNBOUNDED PRECEDING AND 1 PRECEDING) THEN 0 ELSE 1 END AS is_new
    FROM flagged
), grouped AS (
    SELECT *, sum(is_new) OVER (PARTITION BY account_id, symbol, side ORDER BY first_ts, end_ts, end_trade
                                ROWS UNBOUNDED PRECEDING) AS episode
    FROM marked
)
SELECT account_id, symbol,
       min(first_ts) AS ts_start, max(end_ts) AS ts_end,
       max(share_pct) AS score,
       list_sort(list_distinct(flatten(list(ids)))) AS evidence_ids
FROM grouped
GROUP BY account_id, symbol, side, episode
