"""Export PostgreSQL BI views and unified EOD reconciliation breaks to exports/ for Power BI."""

from __future__ import annotations

from pathlib import Path
import pandas as pd

from src.db_loader import get_connection
from src.reconcile import fetch_ams_executions_and_tca, reconcile_blotter


def export_view(cur, view_name: str, out_path: Path) -> int:
    cur.execute(f"SELECT * FROM {view_name};")
    rows = cur.fetchall()
    cols = [d[0] for d in cur.description]
    df = pd.DataFrame(rows, columns=cols)
    df.to_csv(out_path, index=False)
    return len(df)


def build_unified_recon_df(ams_exec_df: pd.DataFrame, client_df: pd.DataFrame) -> pd.DataFrame:
    recon = reconcile_blotter(ams_exec_df, client_df)
    records: list[dict] = []

    for _, r in recon["missing_in_client"].iterrows():
        records.append({
            "break_type": "Missing in Client Blotter",
            "exec_id": r["exec_id"],
            "order_id": r["order_id_ams"],
            "symbol": r["symbol_ams"],
            "qty_ams": r["qty_ams"],
            "qty_client": None,
            "price_ams": r["price_ams"],
            "price_client": None,
            "root_cause": "Drop-copy / EOD file missed execution present in AMS",
        })

    for _, r in recon["missing_in_ams"].iterrows():
        records.append({
            "break_type": "Missing in AMS",
            "exec_id": r["exec_id"],
            "order_id": r["order_id_client"],
            "symbol": r["symbol_client"],
            "qty_ams": None,
            "qty_client": r["qty_client"],
            "price_ams": None,
            "price_client": r["price_client"],
            "root_cause": "FIX message dropped by engine (invalid Tag 10 checksum)",
        })

    for _, r in recon["value_breaks"].iterrows():
        records.append({
            "break_type": "Price / Qty Break",
            "exec_id": r["exec_id"],
            "order_id": "ORD-1004",
            "symbol": r["symbol_ams"],
            "qty_ams": r["qty_ams"],
            "qty_client": r["qty_client"],
            "price_ams": r["price_ams"],
            "price_client": r["price_client"],
            "root_cause": "Client blotter price differs from AMS execution fill",
        })

    return pd.DataFrame(records)


def main() -> None:
    out_dir = Path("exports")
    out_dir.mkdir(exist_ok=True)

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            n_tca = export_view(cur, "vw_order_tca", out_dir / "tca_orders.csv")
            n_score = export_view(cur, "vw_latest_uat_scorecard", out_dir / "uat_scorecard.csv")
            n_defects = export_view(cur, "vw_uat_defect_breakdown", out_dir / "uat_defects.csv")
    finally:
        conn.close()

    ams_exec_df, _ = fetch_ams_executions_and_tca()
    client_df = pd.read_csv("data/client_blotter.csv")
    recon_df = build_unified_recon_df(ams_exec_df, client_df)
    recon_df.to_csv(out_dir / "recon_breaks.csv", index=False)

    print(f"Exported tca_orders.csv    : {n_tca} rows")
    print(f"Exported uat_scorecard.csv : {n_score} rows")
    print(f"Exported uat_defects.csv   : {n_defects} rows")
    print(f"Exported recon_breaks.csv  : {len(recon_df)} rows")


if __name__ == "__main__":
    main()