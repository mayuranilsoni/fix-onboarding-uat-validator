-- 1. Post-Trade Transaction Cost Analysis (VWAP, Fill Rate %, Arrival Slippage in bps)
WITH order_fills AS (
    SELECT
        order_id,
        SUM(last_qty) AS filled_qty,
        SUM(last_qty * last_px) / NULLIF(SUM(last_qty), 0) AS avg_exec_px
    FROM executions
    WHERE exec_type = 'TRADE'
    GROUP BY order_id
)
SELECT
    o.order_id,
    o.symbol,
    o.asset_class,
    o.side,
    o.algo_name,
    o.order_qty,
    COALESCE(f.filled_qty, 0) AS filled_qty,
    ROUND(100.0 * COALESCE(f.filled_qty, 0) / o.order_qty, 2) AS fill_rate_pct,
    o.arrival_mid_px,
    ROUND(f.avg_exec_px, 4) AS avg_exec_px,
    ROUND(
        CASE
            WHEN f.avg_exec_px IS NULL THEN NULL
            WHEN o.side = 'B' THEN ((f.avg_exec_px - o.arrival_mid_px) / o.arrival_mid_px) * 10000
            ELSE ((o.arrival_mid_px - f.avg_exec_px) / o.arrival_mid_px) * 10000
        END, 2
    ) AS arrival_slippage_bps
FROM orders o
LEFT JOIN order_fills f ON f.order_id = o.order_id
ORDER BY o.order_id;

-- 2. Order-to-Ack Latency Profile (ms)
SELECT
    o.order_id,
    o.symbol,
    o.algo_name,
    ROUND(EXTRACT(EPOCH FROM (o.ack_at - o.created_at)) * 1000, 2) AS ack_latency_ms
FROM orders o
WHERE o.ack_at IS NOT NULL
ORDER BY ack_latency_ms DESC;