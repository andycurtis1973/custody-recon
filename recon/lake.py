"""DuckDB over S3 Tables (Apache Iceberg): the system of record.

Same pattern as the austin-pilot prototype: DuckDB attaches the table bucket
through the S3 Tables Iceberg REST endpoint. No database server, no ETL copy.

Tables:
  ledger_entries, statement_lines   the two sides, loaded once per period
  match_events                      APPEND-ONLY: every decision by SQL, the AI or an
                                    analyst is a new row; current state is derived
  ai_calls                          one row per model call: tokens, latency, cost
The answer key is never loaded into the lake; it stays local for grading.
"""
from __future__ import annotations

import boto3
import duckdb

from . import config

SCHEMA: dict[str, list[tuple[str, str]]] = {
    "ledger_entries": [
        ("entry_id", "VARCHAR"), ("fund_id", "VARCHAR"), ("account_id", "VARCHAR"), ("currency", "VARCHAR"),
        ("amount", "DECIMAL(18,2)"), ("value_date", "DATE"), ("entry_type", "VARCHAR"), ("trade_ref", "VARCHAR"),
        ("isin", "VARCHAR"), ("counterparty", "VARCHAR"), ("description", "VARCHAR"),
    ],
    "statement_lines": [
        ("line_id", "VARCHAR"), ("custodian_id", "VARCHAR"), ("account_id", "VARCHAR"), ("currency", "VARCHAR"),
        ("amount", "DECIMAL(18,2)"), ("value_date", "DATE"), ("booking_date", "DATE"), ("txn_code", "VARCHAR"),
        ("end_to_end_ref", "VARCHAR"), ("narrative", "VARCHAR"),
    ],
    "match_events": [
        ("event_id", "VARCHAR"), ("event_at", "TIMESTAMP"), ("line_ids", "VARCHAR"), ("entry_ids", "VARCHAR"),
        ("action", "VARCHAR"),      # auto_matched | ai_proposed | analyst_accepted | analyst_rejected
        ("method", "VARCHAR"),      # SQL tier name, or the model id
        ("break_type", "VARCHAR"), ("confidence", "DOUBLE"), ("explanation", "VARCHAR"),
        ("actor", "VARCHAR"), ("proposal_event_id", "VARCHAR"),
    ],
    "ai_calls": [
        ("call_id", "VARCHAR"), ("event_at", "TIMESTAMP"), ("run", "VARCHAR"), ("line_id", "VARCHAR"),
        ("model_id", "VARCHAR"), ("input_tokens", "INTEGER"), ("output_tokens", "INTEGER"),
        ("latency_ms", "INTEGER"), ("cost_usd", "DOUBLE"), ("n_candidates", "INTEGER"),
    ],
}


def connect() -> duckdb.DuckDBPyConnection:
    account = boto3.client("sts", region_name=config.AWS_REGION).get_caller_identity()["Account"]
    con = duckdb.connect()
    for ext in ("aws", "httpfs", "iceberg"):
        con.install_extension(ext)
        con.load_extension(ext)
    con.execute("CREATE OR REPLACE SECRET s (TYPE s3, PROVIDER credential_chain, "
                f"REGION '{config.AWS_REGION}', REFRESH auto)")
    con.execute(f"ATTACH '{config.table_bucket_arn(account)}' AS lake (TYPE iceberg, ENDPOINT_TYPE s3_tables)")
    return con


def T(table: str) -> str:
    return f"lake.{config.TABLE_NAMESPACE}.{table}"


def ensure_bucket() -> None:
    s3t = boto3.client("s3tables", region_name=config.AWS_REGION)
    account = boto3.client("sts", region_name=config.AWS_REGION).get_caller_identity()["Account"]
    arn = config.table_bucket_arn(account)
    try:
        s3t.create_table_bucket(name=config.TABLE_BUCKET_NAME)
    except s3t.exceptions.ConflictException:
        pass
    try:
        s3t.create_namespace(tableBucketARN=arn, namespace=[config.TABLE_NAMESPACE])
    except s3t.exceptions.ConflictException:
        pass


def ensure_tables(con: duckdb.DuckDBPyConnection, reset: bool = False) -> None:
    for t, cols in SCHEMA.items():
        if reset:
            con.execute(f"DROP TABLE IF EXISTS {T(t)}")
        con.execute(f"CREATE TABLE IF NOT EXISTS {T(t)} ({', '.join(f'{c} {ty}' for c, ty in cols)})")


def append(con: duckdb.DuckDBPyConnection, table: str, rows: list[dict]) -> int:
    """One Iceberg commit per call."""
    if not rows:
        return 0
    cols = [c for c, _ in SCHEMA[table]]
    con.execute(f"CREATE OR REPLACE TEMP TABLE stage ({', '.join(f'{c} {ty}' for c, ty in SCHEMA[table])})")
    con.executemany(f"INSERT INTO stage VALUES ({', '.join('?' for _ in cols)})",
                    [tuple(r.get(c) for c in cols) for r in rows])
    con.execute(f"INSERT INTO {T(table)} SELECT * FROM stage")
    con.execute("DROP TABLE stage")
    return len(rows)
