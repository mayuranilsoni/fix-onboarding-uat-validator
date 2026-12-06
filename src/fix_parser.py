"""FIX 4.2/4.4 message parser with BodyLength (9) and CheckSum (10) validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

REQUIRED_HEADER_TAGS = ("8", "9", "35", "49", "56", "34", "52", "10")
REQUIRED_NEW_ORDER_TAGS = ("11", "55", "54", "38", "40")


@dataclass
class FixMessage:
    line_no: int
    raw: str
    tags: dict[str, str]
    checksum_valid: bool
    body_length_valid: bool
    missing_tags: list[str] = field(default_factory=list)

    @property
    def msg_type(self) -> str:
        return self.tags.get("35", "")

    @property
    def sender_comp_id(self) -> str:
        return self.tags.get("49", "")

    @property
    def target_comp_id(self) -> str:
        return self.tags.get("56", "")

    @property
    def seq_num(self) -> int | None:
        val = self.tags.get("34", "")
        return int(val) if val.isdigit() else None


def compute_checksum(raw_without_tag10: str) -> str:
    """Compute FIX Tag 10 checksum over ASCII bytes using SOH (\x01) delimiters."""
    soh = raw_without_tag10.replace("|", "\x01")
    if not soh.endswith("\x01"):
        soh += "\x01"
    return f"{sum(soh.encode('ascii', errors='replace')) % 256:03d}"


def parse_fix_line(line: str, line_no: int = 1) -> FixMessage | None:
    """Parse a single FIX log line. Returns None if line does not contain a FIX payload."""
    start = line.find("8=FIX")
    if start == -1:
        return None

    payload = line[start:].strip()
    sep = "\x01" if "\x01" in payload else "|"

    tags: dict[str, str] = {}
    for token in payload.split(sep):
        if "=" in token:
            k, v = token.split("=", 1)
            tags[k.strip()] = v.strip()

    # Validate BodyLength (Tag 9) and CheckSum (Tag 10)
    checksum_valid = False
    body_length_valid = False

    tag9_pos = payload.find(f"{sep}9=")
    tag10_pos = payload.rfind(f"{sep}10=")
    if tag9_pos != -1 and tag10_pos != -1 and tag10_pos > tag9_pos:
        tag9_end = payload.find(sep, tag9_pos + 1)
        if tag9_end != -1 and tag9_end <= tag10_pos:
            body_slice = payload[tag9_end + 1 : tag10_pos + 1]
            actual_len = len(body_slice.replace(sep, "\x01").encode("ascii", errors="replace"))
            body_length_valid = tags.get("9", "").isdigit() and int(tags["9"]) == actual_len

        expected_chk = compute_checksum(payload[: tag10_pos + 1].replace(sep, "\x01"))
        checksum_valid = tags.get("10") == expected_chk

    # Validate mandatory tags
    missing = [t for t in REQUIRED_HEADER_TAGS if not tags.get(t)]
    if tags.get("35") == "D":
        missing.extend(t for t in REQUIRED_NEW_ORDER_TAGS if not tags.get(t))

    return FixMessage(
        line_no=line_no,
        raw=payload,
        tags=tags,
        checksum_valid=checksum_valid,
        body_length_valid=body_length_valid,
        missing_tags=missing,
    )


def parse_fix_file(path: str | Path) -> list[FixMessage]:
    """Parse all FIX messages from a log file."""
    messages: list[FixMessage] = []
    with Path(path).open("r", encoding="utf-8") as f:
        for idx, line in enumerate(f, 1):
            parsed = parse_fix_line(line, line_no=idx)
            if parsed is not None:
                messages.append(parsed)
    return messages


if __name__ == "__main__":
    msgs = parse_fix_file("data/sample_uat_fix.log")
    bad_chk = [m for m in msgs if not m.checksum_valid]
    bad_len = [m for m in msgs if not m.body_length_valid]
    print(f"Parsed messages : {len(msgs)}")
    print(f"Bad BodyLength  : {len(bad_len)}")
    print(f"Bad CheckSum    : {len(bad_chk)} -> lines {[m.line_no for m in bad_chk]}")