"""UAT certification checks: FIX sequence continuity, invariants, rejects, and ack latency."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
import math

from src.fix_parser import FixMessage, parse_fix_file


@dataclass
class UatReport:
    total_messages: int
    checksum_errors: list[int]
    body_length_errors: list[int]
    missing_tag_errors: list[str]
    sequence_anomalies: list[str]
    invariant_errors: list[str]
    rejects: list[dict[str, str]]
    ack_latencies_ms: list[dict[str, float | str]]
    slow_acks: list[dict[str, float | str]]


def check_sequence_continuity(messages: list[FixMessage]) -> list[str]:
    """Track MsgSeqNum (34) independently per (SenderCompID, TargetCompID) direction."""
    anomalies: list[str] = []
    expected_seq: dict[tuple[str, str], int] = defaultdict(lambda: 1)

    for msg in messages:
        direction = (msg.sender_comp_id, msg.target_comp_id)
        seq = msg.seq_num
        if seq is None:
            anomalies.append(f"Line {msg.line_no} {direction}: missing/invalid MsgSeqNum (34)")
            continue

        # ResetSeqNumFlag (141=Y) on Logon (35=A) resets expected counter to 1
        if msg.msg_type == "A" and msg.tags.get("141") == "Y":
            expected_seq[direction] = 1

        exp = expected_seq[direction]
        poss_dup = msg.tags.get("43") == "Y"

        if seq > exp:
            anomalies.append(
                f"GAP {direction[0]}->{direction[1]} (line {msg.line_no}): "
                f"expected {exp}, got {seq} (missing {exp}..{seq - 1})"
            )
            expected_seq[direction] = seq + 1
        elif seq < exp:
            if not poss_dup:
                anomalies.append(
                    f"LOW_SEQ {direction[0]}->{direction[1]} (line {msg.line_no}): "
                    f"expected {exp}, got {seq} without PossDupFlag (43=Y)"
                )
        else:
            expected_seq[direction] = exp + 1

    return anomalies


def check_quantity_invariants(messages: list[FixMessage]) -> list[str]:
    """Verify OrderQty/CumQty/LeavesQty invariants on ExecutionReports (35=8)."""
    errors: list[str] = []
    for msg in messages:
        if msg.msg_type != "8":
            continue
        ord_status = msg.tags.get("39", "")
        exec_id = msg.tags.get("17", "N/A")
        cl_id = msg.tags.get("11", "N/A")

        try:
            qty = float(msg.tags["38"])
            cum = float(msg.tags["14"])
            leaves = float(msg.tags["151"])
        except (KeyError, ValueError) as exc:
            errors.append(f"Line {msg.line_no} ExecID={exec_id}: missing/invalid qty ({exc})")
            continue

        if cum < 0 or leaves < 0 or qty <= 0:
            errors.append(f"Line {msg.line_no} ExecID={exec_id}: negative or zero quantity")
            continue

        if ord_status in {"0", "1", "2", "5"}:
            if not math.isclose(cum + leaves, qty, abs_tol=1e-6):
                errors.append(
                    f"Line {msg.line_no} ExecID={exec_id} ClOrdID={cl_id}: "
                    f"CumQty({cum}) + LeavesQty({leaves}) != OrderQty({qty})"
                )
        elif ord_status in {"4", "8"}:
            if not math.isclose(leaves, 0.0, abs_tol=1e-6) or cum > qty + 1e-6:
                errors.append(
                    f"Line {msg.line_no} ExecID={exec_id} ClOrdID={cl_id}: "
                    f"terminal state {ord_status} must have LeavesQty=0 and CumQty<=OrderQty"
                )
    return errors


def extract_rejects(messages: list[FixMessage]) -> list[dict[str, str]]:
    """Collect order rejects (35=8/150=8), session rejects (35=3), and cancel rejects (35=9)."""
    rejects: list[dict[str, str]] = []
    for msg in messages:
        is_exec_reject = msg.msg_type == "8" and msg.tags.get("150") == "8"
        if is_exec_reject or msg.msg_type in {"3", "9"}:
            rejects.append({
                "line_no": str(msg.line_no),
                "msg_type": msg.msg_type,
                "cl_ord_id": msg.tags.get("11", "N/A"),
                "symbol": msg.tags.get("55", "N/A"),
                "reason_code": msg.tags.get("103") or msg.tags.get("102") or msg.tags.get("373", "N/A"),
                "text": msg.tags.get("58", "No reject text"),
            })
    return rejects


def check_ack_latency(
    messages: list[FixMessage], threshold_ms: float = 50.0
) -> tuple[list[dict[str, float | str]], list[dict[str, float | str]]]:
    """Pair NewOrderSingle (35=D) with first Ack (35=8, 150=0) via ClOrdID (11)."""
    sent_times: dict[str, datetime] = {}
    all_acks: list[dict[str, float | str]] = []
    slow_acks: list[dict[str, float | str]] = []

    for msg in messages:
        t_str = msg.tags.get("52")
        cl_id = msg.tags.get("11")
        if not t_str or not cl_id:
            continue
        ts = datetime.strptime(t_str, "%Y%m%d-%H:%M:%S.%f")
        if msg.msg_type == "D":
            sent_times[cl_id] = ts
        elif msg.msg_type == "8" and msg.tags.get("150") == "0" and cl_id in sent_times:
            lat_ms = round((ts - sent_times[cl_id]).total_seconds() * 1000, 2)
            row: dict[str, float | str] = {
                "cl_ord_id": cl_id,
                "order_id": msg.tags.get("37", "N/A"),
                "symbol": msg.tags.get("55", "N/A"),
                "ack_latency_ms": lat_ms,
            }
            all_acks.append(row)
            if lat_ms > threshold_ms:
                slow_acks.append(row)

    return all_acks, slow_acks


def run_uat_checks(messages: list[FixMessage], ack_threshold_ms: float = 50.0) -> UatReport:
    checksum_errors = [m.line_no for m in messages if not m.checksum_valid]
    body_length_errors = [m.line_no for m in messages if not m.body_length_valid]
    missing_tag_errors = [
        f"Line {m.line_no}: missing tags {m.missing_tags}"
        for m in messages
        if m.missing_tags
    ]
    sequence_anomalies = check_sequence_continuity(messages)
    invariant_errors = check_quantity_invariants(messages)
    rejects = extract_rejects(messages)
    all_acks, slow_acks = check_ack_latency(messages, threshold_ms=ack_threshold_ms)

    return UatReport(
        total_messages=len(messages),
        checksum_errors=checksum_errors,
        body_length_errors=body_length_errors,
        missing_tag_errors=missing_tag_errors,
        sequence_anomalies=sequence_anomalies,
        invariant_errors=invariant_errors,
        rejects=rejects,
        ack_latencies_ms=all_acks,
        slow_acks=slow_acks,
    )


if __name__ == "__main__":
    msgs = parse_fix_file("data/sample_uat_fix.log")
    report = run_uat_checks(msgs)
    print(f"Total messages     : {report.total_messages}")
    print(f"Checksum errors    : {report.checksum_errors}")
    print(f"Sequence anomalies : {report.sequence_anomalies}")
    print(f"Invariant errors   : {report.invariant_errors}")
    print(f"Rejects            : {report.rejects}")
    print(f"Slow acks (>50ms)  : {report.slow_acks}")