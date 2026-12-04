"""Create the S3 table bucket + Iceberg tables and load one period.

    python -m recon.load --reset
"""
from __future__ import annotations

import argparse
import time
from pathlib import Path

from . import lake

DATA = Path(__file__).resolve().parent.parent / "data"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true")
    a = ap.parse_args()
    lake.ensure_bucket()
    con = lake.connect()
    lake.ensure_tables(con, reset=a.reset)
    for t in ("ledger_entries", "statement_lines"):
        t0 = time.perf_counter()
        con.execute(f"INSERT INTO {lake.T(t)} SELECT * FROM '{DATA / (t + '.parquet')}'")
        n = con.execute(f"SELECT count(*) FROM '{DATA / (t + '.parquet')}'").fetchone()[0]
        print(f"{t:<16} {n:>6,} rows in S3 Tables ({time.perf_counter() - t0:.1f}s)")


if __name__ == "__main__":
    main()
