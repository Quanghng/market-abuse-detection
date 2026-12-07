-- Spoofing: a large order cancelled quickly, while the same account gets a trade on the other
-- side of the same stock. One alert per opposite-side fill (layered orders share it).
-- score = total cancelled quantity / min_order_qty.
WITH matched AS (
    SELECT o.order_id, o.account_id, o.symbol, o.ts, o.cancel_ts, o.qty,
           f.trade_id AS fill_trade, f.order_id AS fill_order, f.ts AS fill_ts
    FROM orders o JOIN legs f
      ON f.account_id = o.account_id AND f.symbol = o.symbol AND f.side <> o.side
     AND f.ts >= o.ts AND f.ts <= o.ts + to_seconds($opposite_fill_within_seconds)
    WHERE o.status = 'cancelled' AND o.qty >= $min_order_qty
      AND epoch(o.cancel_ts) - epoch(o.ts) <= $max_cancel_seconds
    QUALIFY row_number() OVER (PARTITION BY o.order_id ORDER BY f.ts, f.trade_id) = 1
)
SELECT account_id, symbol,
       min(ts) AS ts_start, max(greatest(cancel_ts, fill_ts)) AS ts_end,
       sum(qty) / $min_order_qty AS score,
       list_sort(list_distinct(list(order_id) || [fill_trade, fill_order])) AS evidence_ids
FROM matched
GROUP BY account_id, symbol, fill_trade, fill_order
