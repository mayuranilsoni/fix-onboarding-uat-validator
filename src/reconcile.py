"""End-to-end UAT pipeline: FIX checks + Postgres load + Blotter Recon + Audit Log."""

from __future__ import annotations

from pathlib import Path
import numpy as np
import pandas as pd

from src.db_loader import get_connection, load_to_postgres
from src.fix_parser import parse_fix_file
from src.uat_checks import UatReport, run_uat_checks


def reconcile_blotter(ams_df: pd.DataFrame, client_df: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """Compare PostgreSQL AMS executions against the client EOD blotter CSV."""
    a = ams_df.drop_duplicates(subset=["exec_id"]).copy()
    c = client_df.drop_duplicates(subset=["exec_id"]).copy()

    # Cast NUMERIC/Decimal columns to float so np.isclose works cleanly
    a["qty"] = a["last_qty"].astype(float)
    a["price"] = a["last_px"].astype(float)
    c["qty"] = c["qty"].astype(float)
    c["price"] = c["price"].astype(float)

    merged = pd.merge(a, c, on="exec_id", how="outer", suffixes=("_ams", "_client"), indicator=True)
    missing_in_client = merged[merged["_merge"] == "left_only"][["exec_id", "order_id_ams", "symbol_ams", "qty_ams", "price_ams"]]
    missing_in_ams = merged[merged["_merge"] == "right_only"][["exec_id", "order_id_client", "symbol_client", "qty_client", "price_client"]]

    both = merged[merged["_merge"] == "both"].copy()
    qty_diff = ~np.isclose(both["qty_ams"], both["qty_client"], atol=1e-6)
    px_diff = ~np.isclose(both["price_ams"], both["price_client"], atol=1e-6)
    value_breaks = both[qty_diff | px_diff][["exec_id", "symbol_ams", "qty_ams", "qty_client", "price_ams", "price_client"]]

    return {
        "missing_in_client": missing_in_client,
        "missing_in_ams": missing_in_ams,
        "value_breaks": value_breaks,
    }


def fetch_ams_executions_and_tca() -> tuple[pd.DataFrame, pd.DataFrame]:
    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT exec_id, order_id, last_qty, last_px, venue FROM executions;")
            exec_rows = cur.fetchall()
            exec_cols = [d[0] for d in cur.description]
            exec_df = pd.DataFrame(exec_rows, columns=exec_cols)

            # Attach symbol from orders for clearer break reporting
            cur.execute("SELECT order_id, symbol FROM orders;")
            ord_map = dict(cur.fetchall())
            exec_df["symbol"] = exec_df["order_id"].map(ord_map)

            cur.execute(
                """
                WITH order_fills AS (
                    SELECT order_id, SUM(last_qty) AS filled_qty,
                           SUM(last_qty * last_px) / NULLIF(SUM(last_qty), 0) AS avg_exec_px
                    FROM executions WHERE exec_type = 'TRADE' GROUP BY order_id
                )
                SELECT o.order_id, o.symbol, o.algo_name, o.side, o.order_qty,
                       COALESCE(f.filled_qty, 0) AS filled_qty,
                       ROUND(f.avg_exec_px, 4) AS avg_exec_px,
                       o.arrival_mid_px,
                       ROUND(CASE
                           WHEN f.avg_exec_px IS NULL THEN NULL
                           WHEN o.side = 'B' THEN ((f.avg_exec_px - o.arrival_mid_px) / o.arrival_mid_px) * 10000
                           ELSE ((o.arrival_mid_px - f.avg_exec_px) / o.arrival_mid_px) * 10000
                       END, 2) AS slippage_bps
                FROM orders o LEFT JOIN order_fills f ON f.order_id = o.order_id
                ORDER BY o.order_id;
                """
            )
            tca_rows = cur.fetchall()
            tca_cols = [d[0] for d in cur.description]
            tca_df = pd.DataFrame(tca_rows, columns=tca_cols)
    finally:
        conn.close()

    return exec_df, tca_df


def record_audit_run(sender_comp_id: str, report: UatReport, recon_breaks: int) -> str:
    total_issues = (
        len(report.checksum_errors)
        + len(report.sequence_anomalies)
        + len(report.invariant_errors)
        + len(report.slow_acks)
        + recon_breaks
    )
    status = "PASS" if total_issues == 0 else "FAIL"

    conn = get_connection()
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO uat_validation_runs (
                        sender_comp_id, total_messages, checksum_errors,
                        sequence_gaps, invariant_errors, slow_acks,
                        recon_breaks, certification_status
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s);
                    """,
                    (
                        sender_comp_id,
                        report.total_messages,
                        len(report.checksum_errors),
                        len(report.sequence_anomalies),
                        len(report.invariant_errors),
                        len(report.slow_acks),
                        recon_breaks,
                        status,
                    ),
                )
    finally:
        conn.close()
    return status


def main() -> None:
    log_path = Path("data/sample_uat_fix.log")
    blotter_path = Path("data/client_blotter.csv")

    messages = parse_fix_file(log_path)
    report = run_uat_checks(messages, ack_threshold_ms=50.0)
    load_to_postgres(log_path=log_path)

    ams_exec_df, tca_df = fetch_ams_executions_and_tca()
    client_df = pd.read_csv(blotter_path)
    recon = reconcile_blotter(ams_exec_df, client_df)

    total_recon_breaks = sum(len(df) for df in recon.values())
    cert_status = record_audit_run("APEX_OMS", report, total_recon_breaks)

    print("=" * 64)
    print("ALGOTRADEX UAT CERTIFICATION SCORECARD (APEX_OMS -> ALGOTRADEX_AMS)")
    print("=" * 64)
    print(f"Certification Status : {cert_status}")
    print(f"Messages Parsed      : {report.total_messages}")
    print(f"Checksum Errors      : {len(report.checksum_errors)} -> lines {report.checksum_errors}")
    print(f"Sequence Anomalies   : {len(report.sequence_anomalies)} -> {report.sequence_anomalies}")
    print(f"Invariant Errors     : {len(report.invariant_errors)} -> {report.invariant_errors}")
    print(f"Slow Acks (>50ms)    : {len(report.slow_acks)} -> {report.slow_acks}")
    print(f"Order Rejects (info) : {len(report.rejects)} -> {report.rejects}")
    print("\n--- EOD Blotter Reconciliation Breaks ---")
    for name, df in recon.items():
        print(f"\n[{name}] ({len(df)} rows)")
        if not df.empty:
            print(df.to_string(index=False))
    print("\n--- Post-Trade TCA Summary (PostgreSQL) ---")
    print(tca_df.to_string(index=False))


if __name__ == "__main__":
    main()