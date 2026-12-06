CREATE OR REPLACE VIEW vw_order_tca AS
WITH order_fills AS (
    SELECT
        order_id,
        SUM(last_qty) AS filled_qty,
        SUM(last_qty * last_px) AS executed_notional,
        SUM(last_qty * last_px) / NULLIF(SUM(last_qty), 0) AS avg_exec_px
    FROM executions
    WHERE exec_type = 'TRADE'
    GROUP BY order_id
)
SELECT
    o.order_id,
    c.client_name,
    c.sender_comp_id,
    o.symbol,
    o.asset_class,
    o.side,
    o.algo_name,
    o.status,
    o.order_qty,
    COALESCE(f.filled_qty, 0) AS filled_qty,
    ROUND(100.0 * COALESCE(f.filled_qty, 0) / o.order_qty, 2) AS fill_rate_pct,
    ROUND(COALESCE(f.executed_notional, 0), 2) AS executed_notional,
    o.arrival_mid_px,
    ROUND(f.avg_exec_px, 4) AS avg_exec_px,
    ROUND(
        CASE
            WHEN f.avg_exec_px IS NULL THEN NULL
            WHEN o.side = 'B' THEN ((f.avg_exec_px - o.arrival_mid_px) / o.arrival_mid_px) * 10000
            ELSE ((o.arrival_mid_px - f.avg_exec_px) / o.arrival_mid_px) * 10000
        END, 2
    ) AS arrival_slippage_bps,
    ROUND(EXTRACT(EPOCH FROM (o.ack_at - o.created_at)) * 1000, 2) AS ack_latency_ms,
    CASE
        WHEN o.ack_at IS NULL THEN 'NO_ACK'
        WHEN EXTRACT(EPOCH FROM (o.ack_at - o.created_at)) * 1000 > 50 THEN 'SLA_BREACH'
        ELSE 'WITHIN_SLA'
    END AS sla_status,
    o.created_at
FROM orders o
JOIN clients c ON c.client_id = o.client_id
LEFT JOIN order_fills f ON f.order_id = o.order_id;

CREATE OR REPLACE VIEW vw_latest_uat_scorecard AS
SELECT *
FROM uat_validation_runs
ORDER BY run_id DESC
LIMIT 1;

CREATE OR REPLACE VIEW vw_uat_defect_breakdown AS
SELECT
    v.defect_category,
    v.defect_count,
    v.severity
FROM vw_latest_uat_scorecard r
CROSS JOIN LATERAL (
    VALUES
        ('Checksum Errors (Tag 10)', r.checksum_errors, 'Critical'),
        ('Sequence Gaps (Tag 34)', r.sequence_gaps, 'Critical'),
        ('Qty Invariant Errors', r.invariant_errors, 'Critical'),
        ('Slow Acks (>50ms SLA)', r.slow_acks, 'High'),
        ('EOD Recon Breaks', r.recon_breaks, 'High')
) AS v(defect_category, defect_count, severity);