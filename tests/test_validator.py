"""Unit tests for FIX parser, UAT validation rules, and Pandas blotter reconciliation."""

import pandas as pd

from src.fix_parser import compute_checksum, parse_fix_line
from src.reconcile import reconcile_blotter
from src.uat_checks import (
    check_ack_latency,
    check_quantity_invariants,
    check_sequence_continuity,
)


def _make_msg(body: str, bad_chk: bool = False) -> str:
    body_len = len(body.replace("|", "\x01").encode("ascii"))
    prefix = f"8=FIX.4.4|9={body_len}|{body}"
    chk = "999" if bad_chk else compute_checksum(prefix)
    return f"{prefix}10={chk}|"


def test_parse_soh_and_pipe_and_prefix() -> None:
    line = "2026-12-01 INFO IN: " + _make_msg("35=D|49=CLIENT|56=ALGOTRADEX|34=1|52=20261201-14:30:00.000|11=C1|55=AAPL|54=1|38=100|40=2|")
    msg = parse_fix_line(line)
    assert msg is not None
    assert msg.checksum_valid is True
    assert msg.body_length_valid is True
    assert msg.missing_tags == []
    assert msg.tags["55"] == "AAPL"


def test_bad_checksum_detected() -> None:
    line = _make_msg("35=A|49=CLIENT|56=ALGOTRADEX|34=1|52=20261201-14:30:00.000|", bad_chk=True)
    msg = parse_fix_line(line)
    assert msg is not None
    assert msg.checksum_valid is False


def test_bidirectional_sequences_and_poss_dup() -> None:
    m1 = parse_fix_line(_make_msg("35=A|49=A|56=B|34=1|52=20261201-14:30:00.000|"), 1)
    m2 = parse_fix_line(_make_msg("35=A|49=B|56=A|34=1|52=20261201-14:30:00.010|"), 2)
    m3 = parse_fix_line(_make_msg("35=D|49=A|56=B|34=3|52=20261201-14:31:00.000|11=C1|55=AAPL|54=1|38=10|40=1|"), 3)
    m4 = parse_fix_line(_make_msg("35=D|49=A|56=B|34=2|43=Y|52=20261201-14:31:00.020|11=C0|55=AAPL|54=1|38=10|40=1|"), 4)
    anomalies = check_sequence_continuity([m1, m2, m3, m4])
    assert len(anomalies) == 1
    assert "GAP A->B" in anomalies[0]


def test_quantity_invariants_active_vs_canceled() -> None:
    valid_cancel = parse_fix_line(_make_msg("35=8|49=B|56=A|34=1|52=20261201-14:30:00.000|17=E1|11=C1|150=4|39=4|38=500|14=200|151=0|"), 1)
    broken_partial = parse_fix_line(_make_msg("35=8|49=B|56=A|34=2|52=20261201-14:30:01.000|17=E2|11=C2|150=1|39=1|38=200|14=150|151=100|"), 2)
    errs = check_quantity_invariants([valid_cancel, broken_partial])
    assert len(errs) == 1
    assert "ExecID=E2" in errs[0]


def test_ack_latency_flags_slow_orders() -> None:
    d = parse_fix_line(_make_msg("35=D|49=A|56=B|34=1|52=20261201-14:30:00.000|11=C1|55=ESZ6|54=1|38=10|40=1|"), 1)
    ack = parse_fix_line(_make_msg("35=8|49=B|56=A|34=1|52=20261201-14:30:00.120|17=E1|37=O1|11=C1|150=0|39=0|38=10|14=0|151=10|"), 2)
    _, slow = check_ack_latency([d, ack], threshold_ms=50.0)
    assert len(slow) == 1
    assert slow[0]["ack_latency_ms"] == 120.0


def test_reconcile_blotter_detects_missing_and_price_breaks() -> None:
    ams = pd.DataFrame([
        {"exec_id": "E1", "order_id": "O1", "symbol": "AAPL", "last_qty": 100, "last_px": 180.0},
        {"exec_id": "E2", "order_id": "O1", "symbol": "AAPL", "last_qty": 50, "last_px": 180.5},
    ])
    client = pd.DataFrame([
        {"exec_id": "E1", "order_id": "O1", "symbol": "AAPL", "qty": 100, "price": 180.25},
        {"exec_id": "E3", "order_id": "O2", "symbol": "NVDA", "qty": 20, "price": 140.0},
    ])
    res = reconcile_blotter(ams, client)
    assert list(res["missing_in_client"]["exec_id"]) == ["E2"]
    assert list(res["missing_in_ams"]["exec_id"]) == ["E3"]
    assert list(res["value_breaks"]["exec_id"]) == ["E1"]