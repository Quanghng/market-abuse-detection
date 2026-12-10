-- Labels for the features rows (same account x symbol x day keys), from planted orders in ground_truth.
-- Every planted trade has its desk-side orders planted too, so orders alone carry the label.
SELECT o.account_id, o.symbol, CAST(o.ts AS DATE) AS day,
       count(g.entity_id) > 0 AS is_abuse,
       string_agg(DISTINCT g.abuse_type, ',' ORDER BY g.abuse_type) AS abuse_type
FROM orders o
LEFT JOIN ground_truth g ON g.entity_type = 'order' AND g.entity_id = o.order_id
GROUP BY ALL
ORDER BY o.account_id, o.symbol, day
