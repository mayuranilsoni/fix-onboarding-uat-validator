"""Generate realistic FIX 4.4 UAT logs, arrival benchmarks, and client blotter CSV."""

import csv
from pathlib import Path


def compute_checksum(body_without_tag10: str) -> str:
    """Compute FIX Tag 10: sum of ASCII bytes (using SOH \x01) modulo 256, 3-digit padded."""
    soh_msg = body_without_tag10.replace("|", "\x01")
    if not soh_msg.endswith("\x01"):
        soh_msg += "\x01"
    return f"{sum(soh_msg.encode('ascii')) % 256:03d}"


def build_fix_message(tags: list[tuple[str, str]], bad_checksum: bool = False) -> str:
    """Assemble FIX 4.4 message with accurate BodyLength (9) and CheckSum (10)."""
    # Body = everything after tag 8 and tag 9, before tag 10
    body = "|".join(f"{k}={v}" for k, v in tags) + "|"
    body_len = len(body.replace("|", "\x01").encode("ascii"))
    full_without_10 = f"8=FIX.4.4|9={body_len}|{body}"
    checksum = "999" if bad_checksum else compute_checksum(full_without_10)
    return f"{full_without_10}10={checksum}|"


def main() -> None:
    data_dir = Path("data")
    data_dir.mkdir(exist_ok=True)

    # Note: In FIX, inbound (APEX_OMS -> ALGOTRADEX_AMS) and outbound (ALGOTRADEX_AMS -> APEX_OMS)
    # maintain separate MsgSeqNum (34) counters.
    raw_specs: list[tuple[list[tuple[str, str]], bool]] = [
        # Logon handshake
        ([("35", "A"), ("49", "APEX_OMS"), ("56", "ALGOTRADEX_AMS"), ("34", "1"), ("52", "20261201-14:30:00.000"), ("98", "0"), ("108", "30")], False),
        ([("35", "A"), ("49", "ALGOTRADEX_AMS"), ("56", "APEX_OMS"), ("34", "1"), ("52", "20261201-14:30:00.015"), ("98", "0"), ("108", "30")], False),

        # Order 1: ORD-1001 (AAPL, IS_ZERO) -> Ack (12ms) -> Partial Fill (400) -> Full Fill (600)
        ([("35", "D"), ("49", "APEX_OMS"), ("56", "ALGOTRADEX_AMS"), ("34", "2"), ("52", "20261201-14:31:00.000"), ("11", "C1001"), ("55", "AAPL"), ("167", "CS"), ("54", "1"), ("38", "1000"), ("40", "2"), ("44", "185.60"), ("847", "IS_ZERO")], False),
        ([("35", "8"), ("49", "ALGOTRADEX_AMS"), ("56", "APEX_OMS"), ("34", "2"), ("52", "20261201-14:31:00.012"), ("37", "ORD-1001"), ("11", "C1001"), ("17", "EXEC-100"), ("150", "0"), ("39", "0"), ("55", "AAPL"), ("54", "1"), ("38", "1000"), ("14", "0"), ("151", "1000")], False),
        ([("35", "8"), ("49", "ALGOTRADEX_AMS"), ("56", "APEX_OMS"), ("34", "3"), ("52", "20261201-14:32:10.100"), ("37", "ORD-1001"), ("11", "C1001"), ("17", "EXEC-101"), ("150", "F"), ("39", "1"), ("55", "AAPL"), ("54", "1"), ("38", "1000"), ("32", "400"), ("31", "185.40"), ("14", "400"), ("151", "600"), ("30", "NASDAQ")], False),
        ([("35", "8"), ("49", "ALGOTRADEX_AMS"), ("56", "APEX_OMS"), ("34", "4"), ("52", "20261201-14:34:05.250"), ("37", "ORD-1001"), ("11", "C1001"), ("17", "EXEC-102"), ("150", "F"), ("39", "2"), ("55", "AAPL"), ("54", "1"), ("38", "1000"), ("32", "600"), ("31", "185.50"), ("14", "1000"), ("151", "0"), ("30", "CURATOR_ATS")], False),

        # Order 2: ORD-1002 (NVDA, CURATOR) -> Ack (15ms) -> Partial Fill (200) -> Client Cancel -> Canceled
        ([("35", "D"), ("49", "APEX_OMS"), ("56", "ALGOTRADEX_AMS"), ("34", "3"), ("52", "20261201-14:35:00.000"), ("11", "C1002"), ("55", "NVDA"), ("167", "CS"), ("54", "2"), ("38", "500"), ("40", "2"), ("44", "142.00"), ("847", "CURATOR")], False),
        ([("35", "8"), ("49", "ALGOTRADEX_AMS"), ("56", "APEX_OMS"), ("34", "5"), ("52", "20261201-14:35:00.015"), ("37", "ORD-1002"), ("11", "C1002"), ("17", "EXEC-200"), ("150", "0"), ("39", "0"), ("55", "NVDA"), ("54", "2"), ("38", "500"), ("14", "0"), ("151", "500")], False),
        ([("35", "8"), ("49", "ALGOTRADEX_AMS"), ("56", "APEX_OMS"), ("34", "6"), ("52", "20261201-14:35:45.000"), ("37", "ORD-1002"), ("11", "C1002"), ("17", "EXEC-201"), ("150", "F"), ("39", "1"), ("55", "NVDA"), ("54", "2"), ("38", "500"), ("32", "200"), ("31", "142.10"), ("14", "200"), ("151", "300"), ("30", "CURATOR_ATS")], False),
        ([("35", "F"), ("49", "APEX_OMS"), ("56", "ALGOTRADEX_AMS"), ("34", "4"), ("52", "20261201-14:36:00.000"), ("11", "C1002_CXL"), ("41", "C1002"), ("55", "NVDA"), ("54", "2")], False),
        ([("35", "8"), ("49", "ALGOTRADEX_AMS"), ("56", "APEX_OMS"), ("34", "7"), ("52", "20261201-14:36:00.010"), ("37", "ORD-1002"), ("11", "C1002_CXL"), ("41", "C1002"), ("17", "EXEC-202"), ("150", "4"), ("39", "4"), ("55", "NVDA"), ("54", "2"), ("38", "500"), ("14", "200"), ("151", "0")], False),

        # Order 3: ORD-1003 (MSFT, VWAP) -> Rejected (price collar)
        ([("35", "D"), ("49", "APEX_OMS"), ("56", "ALGOTRADEX_AMS"), ("34", "5"), ("52", "20261201-14:37:00.000"), ("11", "C1003"), ("55", "MSFT"), ("167", "CS"), ("54", "1"), ("38", "300"), ("40", "2"), ("44", "999.00"), ("847", "VWAP")], False),
        ([("35", "8"), ("49", "ALGOTRADEX_AMS"), ("56", "APEX_OMS"), ("34", "8"), ("52", "20261201-14:37:00.008"), ("37", "ORD-1003"), ("11", "C1003"), ("17", "EXEC-301"), ("150", "8"), ("39", "8"), ("55", "MSFT"), ("54", "1"), ("38", "300"), ("14", "0"), ("151", "0"), ("103", "99"), ("58", "Price exceeds max collar limit")], False),

        # Order 4: ORD-1004 (ESZ6 Futures, TWAP) -> Slow Ack (185ms > 50ms SLA) -> Fill (50)
        ([("35", "D"), ("49", "APEX_OMS"), ("56", "ALGOTRADEX_AMS"), ("34", "6"), ("52", "20261201-14:38:00.000"), ("11", "C1004"), ("55", "ESZ6"), ("167", "FUT"), ("54", "1"), ("38", "50"), ("40", "2"), ("44", "6015.00"), ("847", "TWAP")], False),
        ([("35", "8"), ("49", "ALGOTRADEX_AMS"), ("56", "APEX_OMS"), ("34", "9"), ("52", "20261201-14:38:00.185"), ("37", "ORD-1004"), ("11", "C1004"), ("17", "EXEC-400"), ("150", "0"), ("39", "0"), ("55", "ESZ6"), ("54", "1"), ("38", "50"), ("14", "0"), ("151", "50")], False),
        ([("35", "8"), ("49", "ALGOTRADEX_AMS"), ("56", "APEX_OMS"), ("34", "10"), ("52", "20261201-14:39:12.000"), ("37", "ORD-1004"), ("11", "C1004"), ("17", "EXEC-401"), ("150", "F"), ("39", "2"), ("55", "ESZ6"), ("54", "1"), ("38", "50"), ("32", "50"), ("31", "6012.25"), ("14", "50"), ("151", "0"), ("30", "CME")], False),

        # Order 5: ORD-1005 -> Inbound MsgSeqNum jumps 6 -> 8 (GAP! seq 7 missing)
        # AND ExecutionReport has broken invariant (14=150 + 151=100 != 38=200) + bad checksum (10=999)
        ([("35", "D"), ("49", "APEX_OMS"), ("56", "ALGOTRADEX_AMS"), ("34", "8"), ("52", "20261201-14:40:00.000"), ("11", "C1005"), ("55", "AAPL"), ("167", "CS"), ("54", "1"), ("38", "200"), ("40", "2"), ("44", "185.80"), ("847", "IS_ZERO")], False),
        ([("35", "8"), ("49", "ALGOTRADEX_AMS"), ("56", "APEX_OMS"), ("34", "11"), ("52", "20261201-14:40:00.010"), ("37", "ORD-1005"), ("11", "C1005"), ("17", "EXEC-500"), ("150", "0"), ("39", "0"), ("55", "AAPL"), ("54", "1"), ("38", "200"), ("14", "0"), ("151", "200")], False),
        ([("35", "8"), ("49", "ALGOTRADEX_AMS"), ("56", "APEX_OMS"), ("34", "12"), ("52", "20261201-14:40:30.000"), ("37", "ORD-1005"), ("11", "C1005"), ("17", "EXEC-501"), ("150", "F"), ("39", "1"), ("55", "AAPL"), ("54", "1"), ("38", "200"), ("32", "150"), ("31", "185.75"), ("14", "150"), ("151", "100"), ("30", "NASDAQ")], True),
    ]

    log_path = data_dir / "sample_uat_fix.log"
    lines = [build_fix_message(tags, bad_chk) for tags, bad_chk in raw_specs]
    log_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # Client EOD Trade Blotter CSV (intentional missing EXEC-102 + price break on EXEC-401)
    blotter_rows = [
        ["exec_id", "order_id", "symbol", "side", "qty", "price", "venue"],
        ["EXEC-101", "ORD-1001", "AAPL", "B", "400", "185.40", "NASDAQ"],
        # EXEC-102 intentionally missing from client blotter
        ["EXEC-201", "ORD-1002", "NVDA", "S", "200", "142.10", "CURATOR_ATS"],
        ["EXEC-401", "ORD-1004", "ESZ6", "B", "50", "6012.50", "CME"],  # Price break: 6012.50 vs 6012.25
        ["EXEC-501", "ORD-1005", "AAPL", "B", "150", "185.75", "NASDAQ"],
    ]
    with (data_dir / "client_blotter.csv").open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(blotter_rows)

    # Arrival benchmark prices for TCA slippage calculation
    bench_rows = [
        ["order_id", "arrival_mid_px"],
        ["ORD-1001", "185.42"],
        ["ORD-1002", "142.15"],
        ["ORD-1003", "420.50"],
        ["ORD-1004", "6011.50"],
        ["ORD-1005", "185.70"],
    ]
    with (data_dir / "arrival_benchmarks.csv").open("w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(bench_rows)

    print(f"Created {len(lines)} FIX messages in {log_path}")
    print("Created data/client_blotter.csv and data/arrival_benchmarks.csv")


if __name__ == "__main__":
    main()