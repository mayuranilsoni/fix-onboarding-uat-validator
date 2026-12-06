"""Load validated FIX orders and executions into PostgreSQL using idempotent upserts."""

from __future__ import annotations

import csv
from datetime import datetime, timezone
import os
from pathlib import Path

from dotenv import load_dotenv
import psycopg2

from src.fix_parser import FixMessage, parse_fix_file

STATUS_MAP = {
    "0": "NEW",
    "1": "PARTIAL",
    "2": "FILLED",
    "4": "CANCELED",
    "8": "REJECTED",
}

SIDE_MAP = {"1": "B", "2": "S", "5": "S"}


def get_connection():
    """Create a PostgreSQL connection from .env / environment variables."""
    load_dotenv()
    return psycopg2.connect(
        host=os.getenv("PGHOST", "localhost"),
        port=int(os.getenv("PGPORT", "5432")),
        dbname=os.getenv("PGDATABASE", "algotradex_uat"),
        user=os.getenv("PGUSER", "postgres"),
        password=os.getenv("PGPASSWORD", ""),
    )


def parse_fix_utc(ts_str: str) -> datetime:
    """Convert FIX UTC timestamp (YYYYMMDD-HH:MM:SS.fff) to timezone-aware UTC datetime."""
    return datetime.strptime(ts_str, "%Y%m%d-%H:%M:%S.%f").replace(tzinfo=timezone.utc)


def load_benchmarks(path: str | Path) -> dict[str, float]:
    benchmarks: dict[str, float] = {}
    with Path(path).open("r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            benchmarks[row["order_id"]] = float(row["arrival_mid_px"])
    return benchmarks


def extract_orders_and_executions(
    messages: list[FixMessage], benchmarks: dict[str, float]
) -> tuple[list[dict], list[dict]]:
    """Correlate NewOrderSingle (35=D) and ExecutionReports (35=8) into normalized records."""
    new_orders_by_cl_id: dict[str, dict] = {}
    orders_by_id: dict[str, dict] = {}
    executions: list[dict] = []

    for msg in messages:
        if not msg.checksum_valid:
            # Real FIX engines reject/drop messages with invalid Tag 10 checksums
            continue

        if msg.msg_type == "D":
            cl_id = msg.tags["11"]
            sec_type = msg.tags.get("167", "CS")
            asset_class = "FUTURES" if sec_type == "FUT" else ("FX" if sec_type == "FOR" else "EQUITY")
            new_orders_by_cl_id[cl_id] = {
                "cl_ord_id": cl_id,
                "symbol": msg.tags["55"],
                "asset_class": asset_class,
                "side": SIDE_MAP.get(msg.tags["54"], "B"),
                "algo_name": msg.tags.get("847", "UNKNOWN"),
                "order_qty": float(msg.tags["38"]),
                "limit_px": float(msg.tags["44"]) if "44" in msg.tags else None,
                "created_at": parse_fix_utc(msg.tags["52"]),
            }

        elif msg.msg_type == "8":
            order_id = msg.tags["37"]
            cl_id = msg.tags.get("41") or msg.tags["11"]
            exec_type = msg.tags.get("150", "")
            ord_status = STATUS_MAP.get(msg.tags.get("39", ""), "NEW")
            ts = parse_fix_utc(msg.tags["52"])

            if order_id not in orders_by_id:
                base = new_orders_by_cl_id.get(cl_id, {})
                orders_by_id[order_id] = {
                    "order_id": order_id,
                    "cl_ord_id": cl_id,
                    "symbol": base.get("symbol", msg.tags.get("55", "UNKNOWN")),
                    "asset_class": base.get("asset_class", "EQUITY"),
                    "side": base.get("side", SIDE_MAP.get(msg.tags.get("54", "1"), "B")),
                    "algo_name": base.get("algo_name", "UNKNOWN"),
                    "order_qty": base.get("order_qty", float(msg.tags["38"])),
                    "limit_px": base.get("limit_px"),
                    "arrival_mid_px": benchmarks.get(order_id, 0.0),
                    "status": ord_status,
                    "reject_reason": msg.tags.get("58") if exec_type == "8" else None,
                    "created_at": base.get("created_at", ts),
                    "ack_at": ts if exec_type == "0" else None,
                }
            else:
                orders_by_id[order_id]["status"] = ord_status
                if exec_type == "0" and orders_by_id[order_id]["ack_at"] is None:
                    orders_by_id[order_id]["ack_at"] = ts
                if exec_type == "8":
                    orders_by_id[order_id]["reject_reason"] = msg.tags.get("58")

            if exec_type == "F":
                executions.append({
                    "exec_id": msg.tags["17"],
                    "order_id": order_id,
                    "exec_type": "TRADE",
                    "last_qty": float(msg.tags["32"]),
                    "last_px": float(msg.tags["31"]),
                    "venue": msg.tags.get("30", "UNKNOWN"),
                    "exec_time": ts,
                })

    return list(orders_by_id.values()), executions


def load_to_postgres(
    log_path: str | Path = "data/sample_uat_fix.log",
    benchmarks_path: str | Path = "data/arrival_benchmarks.csv",
) -> tuple[int, int]:
    messages = parse_fix_file(log_path)
    benchmarks = load_benchmarks(benchmarks_path)
    orders, executions = extract_orders_and_executions(messages, benchmarks)

    conn = get_connection()
    try:
        with conn:
            with conn.cursor() as cur:
                # 1. Upsert institutional client
                cur.execute(
                    """
                    INSERT INTO clients (sender_comp_id, client_name, client_type, region)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (sender_comp_id)
                    DO UPDATE SET client_name = EXCLUDED.client_name
                    RETURNING client_id;
                    """,
                    ("APEX_OMS", "Apex Macro Fund", "BUY_SIDE", "US"),
                )
                client_id = cur.fetchone()[0]

                # 2. Upsert orders
                for o in orders:
                    cur.execute(
                        """
                        INSERT INTO orders (
                            order_id, client_id, cl_ord_id, symbol, asset_class, side,
                            algo_name, order_qty, limit_px, arrival_mid_px, status,
                            reject_reason, created_at, ack_at
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (order_id) DO UPDATE SET
                            status = EXCLUDED.status,
                            reject_reason = EXCLUDED.reject_reason,
                            ack_at = COALESCE(orders.ack_at, EXCLUDED.ack_at);
                        """,
                        (
                            o["order_id"], client_id, o["cl_ord_id"], o["symbol"],
                            o["asset_class"], o["side"], o["algo_name"], o["order_qty"],
                            o["limit_px"], o["arrival_mid_px"], o["status"],
                            o["reject_reason"], o["created_at"], o["ack_at"],
                        ),
                    )

                # 3. Insert executions idempotently
                for e in executions:
                    cur.execute(
                        """
                        INSERT INTO executions (exec_id, order_id, exec_type, last_qty, last_px, venue, exec_time)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        ON CONFLICT (exec_id) DO NOTHING;
                        """,
                        (
                            e["exec_id"], e["order_id"], e["exec_type"],
                            e["last_qty"], e["last_px"], e["venue"], e["exec_time"],
                        ),
                    )
    finally:
        conn.close()

    return len(orders), len(executions)


if __name__ == "__main__":
    n_orders, n_execs = load_to_postgres()
    print(f"Loaded into PostgreSQL -> Orders: {n_orders}, Executions: {n_execs}")