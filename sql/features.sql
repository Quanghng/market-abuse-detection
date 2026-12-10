-- One row per account x symbol x day the account placed an order. Plain behaviour features only:
-- reads orders, legs, accounts and events, never the planted answers (labels are built in labels.sql).
WITH o AS (
    SELECT account_id, symbol, CAST(ts AS DATE) AS day,
           count(*) AS n_orders,
           avg(CAST(status = 'cancelled' AS DOUBLE)) AS cancel_ratio,
           count(*) FILTER (status = 'cancelled'
                            AND date_diff('second', ts, cancel_ts) <= $fast_cancel_seconds) AS fast_cancels,
           max(qty) AS max_order_qty,
           max(ts) AS last_order_ts
    FROM orders GROUP BY ALL
),
l AS (
    SELECT *, CAST(ts AS DATE) AS day, CASE side WHEN 'buy' THEN qty ELSE -qty END AS signed_qty FROM legs
),
desk AS (SELECT symbol, day, sum(qty) AS desk_qty FROM l GROUP BY ALL),
usual AS (  -- the account's whole-week habits, the same yardstick as the insider rule
    SELECT account_id, avg(qty) AS mean_trade_qty FROM l GROUP BY ALL
),
t AS (
    SELECT account_id, symbol, day,
           count(*) AS n_trades,
           sum(qty) AS traded_qty,
           sum(signed_qty) AS net_qty,
           avg(qty) AS mean_qty,
           100.0 * (arg_max(price, (ts, trade_id)) - arg_min(price, (ts, trade_id))) / arg_min(price, (ts, trade_id)) AS price_move_pct,
           100.0 * coalesce(sum(qty) FILTER (CAST(ts AS TIME) >= CAST($close_window_start AS TIME)), 0)
               / sum(qty) AS close_window_share_pct
    FROM l GROUP BY ALL
),
opp AS (  -- legs matched by an opposite-side leg of another account of the same owner
    SELECT a.account_id, a.symbol, a.day, count(DISTINCT a.order_id) AS same_owner_opposite_trades
    FROM l a
    JOIN accounts aa ON aa.account_id = a.account_id
    JOIN l b ON b.symbol = a.symbol AND b.side <> a.side AND b.account_id <> a.account_id
            AND abs(date_diff('second', a.ts, b.ts)) <= $same_owner_seconds
    JOIN accounts bb ON bb.account_id = b.account_id AND bb.beneficial_owner_id = aa.beneficial_owner_id
    GROUP BY ALL
),
ev AS (  -- next event in the symbol after the account's last order of the day
    SELECT o.account_id, o.symbol, o.day,
           min(e.ts) AS event_ts, arg_min(e.price_move_pct, e.ts) AS move_pct
    FROM o JOIN events e ON e.symbol = o.symbol AND e.ts > o.last_order_ts
                        AND e.ts <= o.last_order_ts + to_hours(CAST($event_lookahead_hours AS BIGINT))
    GROUP BY ALL
)
SELECT o.account_id, o.symbol, o.day,
       o.n_orders,
       coalesce(t.n_trades, 0) AS n_trades,
       o.cancel_ratio,
       o.fast_cancels,
       o.max_order_qty,
       coalesce(t.traded_qty, 0) AS traded_qty,
       coalesce(100.0 * t.traded_qty / d.desk_qty, 0) AS desk_volume_share_pct,
       coalesce(t.net_qty, 0) AS net_qty,
       coalesce(t.price_move_pct * sign(t.net_qty), 0) AS price_move_with_side_pct,
       coalesce(t.close_window_share_pct, 0) AS close_window_share_pct,
       coalesce(p.same_owner_opposite_trades, 0) AS same_owner_opposite_trades,
       coalesce(t.mean_qty / u.mean_trade_qty, 0) AS trade_size_vs_usual,
       coalesce(date_diff('second', o.last_order_ts, ev.event_ts) / 3600.0, $event_lookahead_hours)
           AS hours_to_next_event,
       coalesce(t.net_qty * sign(ev.move_pct), 0) AS net_qty_toward_event
FROM o
LEFT JOIN t USING (account_id, symbol, day)
LEFT JOIN desk d USING (symbol, day)
LEFT JOIN usual u USING (account_id)
LEFT JOIN opp p USING (account_id, symbol, day)
LEFT JOIN ev USING (account_id, symbol, day)
ORDER BY o.account_id, o.symbol, o.day
