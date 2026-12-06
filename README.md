# AlgotradeX — FIX Onboarding UAT Validator & Trade Reconciliation Pipeline

## Executive UAT & Post-Trade TCA Dashboard (Power BI + PostgreSQL)
![AlgotradeX UAT & TCA Dashboard](docs/dashboard_preview.png)

An end-to-end **FIX 4.4 UAT Certification, PostgreSQL Persistence, and EOD Trade Reconciliation** toolkit built in Python + PostgreSQL to simulate institutional client onboarding workflows for electronic trading platforms.

## Features
- **FIX 4.2/4.4 Wire Parser (`src/fix_parser.py`):** Auto-detects SOH (`\x01`) vs `|` delimiters, strips log prefixes, verifies `BodyLength (Tag 9)` and ASCII `CheckSum (Tag 10)`, and checks mandatory tags.
- **UAT Certification Engine (`src/uat_checks.py`):**
  - Bidirectional `MsgSeqNum (34)` gap detection per `(SenderCompID, TargetCompID)` with `PossDupFlag (43=Y)` and `ResetSeqNumFlag (141=Y)` support.
  - Order quantity invariant validation (`CumQty + LeavesQty == OrderQty` for active/filled states; `LeavesQty == 0` for terminal canceled/rejected states).
  - Order-to-Ack SLA latency profiling (`35=D` -> `35=8, 150=0`).
  - Order, cancel, and session reject extraction.
- **PostgreSQL Loader & TCA Analytics (`src/db_loader.py`, `sql/`):**
  - Idempotent upserts (`ON CONFLICT`) for `clients`, `orders`, `executions`, and `uat_validation_runs`.
  - Post-trade Transaction Cost Analysis (fill rate %, execution VWAP, arrival slippage in bps) across Equities and Futures.
- **EOD Blotter Reconciliation (`src/reconcile.py`):** Outer-join reconciliation using Pandas & NumPy (`np.isclose`) separating missing-in-client, missing-in-AlgotradeX AMS, and price/quantity breaks.

## Quick Start
```bash
python -m venv .venv
# Windows CMD: .venv\Scripts\activate
pip install psycopg2-binary pandas numpy pytest python-dotenv

# Create database & schema
psql -U postgres -c "CREATE DATABASE algotradex_uat;"
psql -U postgres -d algotradex_uat -f sql/schema.sql

# Generate sample UAT FIX log & client blotter, then run full pipeline
python src/generate_sample_data.py
python -m src.reconcile

# Run unit tests
pytest -v
```
