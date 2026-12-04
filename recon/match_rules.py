"""Stage 1: rule-based matching in plain DuckDB SQL. No model involved.

    python -m recon.match_rules

Four tiers, strictest first. Each tier only sees what earlier tiers left
unmatched, and a match is only accepted when it is unambiguous on BOTH sides
(one line ↔ one entry). Anything ambiguous is left for stage 2 rather than
guessed, because a wrong auto-match is worse than a break.

  T1 ref_exact        same account, reference, amount and value date
  T2 ref_tolerance    same reference; amount within 1.00; value date within 3 days
  T3 amount_date      same account, amount and value date; unique on both sides;
                      refused if both sides carry clearly different references
  T4 amount_window    same account and amount; value date within 3 days; unique; same ref guard

Writes data/rule_matches.parquet and grades it against data/answer_key.parquet.
"""
from __future__ import annotations

import time
from pathlib import Path

import duckdb

DATA = Path(__file__).resolve().parent.parent / "data"

NORM = "regexp_replace(upper({x}), '[^A-Z0-9]', '', 'g')"

# Round amounts collide ($200,000.00 from two different investors on one day).
# If both sides carry a reference and they are clearly different, never match on
# amount alone. Up to 2 edits is allowed: custodians truncate and transpose refs.
NO_REF_CONFLICT = """NOT (l.ref_norm IS NOT NULL AND e.ref_norm IS NOT NULL
        AND NOT starts_with(e.ref_norm, l.ref_norm)
        AND damerau_levenshtein(l.ref_norm, e.ref_norm) > 2)"""

TIERS = {
    "T1_ref_exact": """
        l.ref_norm IS NOT NULL AND l.ref_norm = e.ref_norm
        AND l.amount = e.amount AND l.value_date = e.value_date""",
    "T2_ref_tolerance": """
        l.ref_norm IS NOT NULL AND l.ref_norm = e.ref_norm
        AND abs(l.amount - e.amount) <= 1.00
        AND abs(date_diff('day', e.value_date, l.value_date)) <= 3""",
    "T3_amount_date": """
        l.amount = e.amount AND l.value_date = e.value_date AND {NO_REF_CONFLICT}""",
    "T4_amount_window": """
        l.amount = e.amount
        AND abs(date_diff('day', e.value_date, l.value_date)) <= 3 AND {NO_REF_CONFLICT}""",
}


def setup(con: duckdb.DuckDBPyConnection, lines_src: str | None = None, entries_src: str | None = None) -> None:
    """Build working tables. Sources default to the local parquet; pass lake tables to run on S3 Tables."""
    lines_src = lines_src or f"'{DATA / 'statement_lines.parquet'}'"
    entries_src = entries_src or f"'{DATA / 'ledger_entries.parquet'}'"
    con.execute(f"""
        CREATE OR REPLACE TABLE lines AS
        SELECT *, {NORM.format(x="coalesce(end_to_end_ref, regexp_extract(narrative, '(?:REF |/REF/)(\\S+)', 1))")}
                   AS ref_norm_raw
        FROM {lines_src}""")
    con.execute("UPDATE lines SET ref_norm_raw = NULL WHERE ref_norm_raw = ''")
    con.execute("ALTER TABLE lines RENAME COLUMN ref_norm_raw TO ref_norm")
    con.execute(f"""
        CREATE OR REPLACE TABLE entries AS
        SELECT *, nullif({NORM.format(x="trade_ref")}, '') AS ref_norm
        FROM {entries_src}""")
    con.execute("""CREATE OR REPLACE TABLE matches (line_id VARCHAR, entry_id VARCHAR, tier VARCHAR,
                   amount_diff DECIMAL(18,2), day_diff INTEGER)""")


def run_tier(con: duckdb.DuckDBPyConnection, tier: str, cond: str) -> int:
    before = con.execute("SELECT count(*) FROM matches").fetchone()[0]
    con.execute(f"""
        INSERT INTO matches
        WITH cand AS (
            SELECT l.line_id, e.entry_id, l.amount - e.amount AS amount_diff,
                   date_diff('day', e.value_date, l.value_date) AS day_diff
            FROM lines l JOIN entries e
              ON l.account_id = e.account_id AND l.currency = e.currency
            WHERE l.line_id NOT IN (SELECT line_id FROM matches)
              AND e.entry_id NOT IN (SELECT entry_id FROM matches)
              AND {cond.format(NO_REF_CONFLICT=NO_REF_CONFLICT)}
        ),
        ranked AS (
            SELECT *, count(*) OVER (PARTITION BY line_id) AS n_for_line,
                      count(*) OVER (PARTITION BY entry_id) AS n_for_entry
            FROM cand
        )
        SELECT line_id, entry_id, '{tier}', amount_diff, day_diff
        FROM ranked WHERE n_for_line = 1 AND n_for_entry = 1""")
    return con.execute("SELECT count(*) FROM matches").fetchone()[0] - before


def show(con: duckdb.DuckDBPyConnection, q: str) -> None:
    con.cursor().sql(q).show(max_width=120)


def grade(con: duckdb.DuckDBPyConnection) -> None:
    con.execute(f"""
        CREATE OR REPLACE TABLE truth_pairs AS
        SELECT DISTINCT trim(l.line_id) AS line_id, trim(e.entry_id) AS entry_id, k.break_type
        FROM '{DATA / "answer_key.parquet"}' k,
             unnest(string_split(k.line_ids, ',')) AS l(line_id),
             unnest(string_split(k.entry_ids, ',')) AS e(entry_id)
        WHERE k.line_ids <> '' AND k.entry_ids <> ''""")
    n_lines = con.execute("SELECT count(*) FROM lines").fetchone()[0]
    n_entries = con.execute("SELECT count(*) FROM entries").fetchone()[0]
    print("\nBy tier")
    show(con, ("""
        SELECT tier, count(*) AS matched,
               count(*) FILTER (WHERE t.line_id IS NOT NULL) AS correct,
               count(*) FILTER (WHERE t.line_id IS NULL) AS wrong
        FROM matches m LEFT JOIN truth_pairs t USING (line_id, entry_id)
        GROUP BY tier ORDER BY tier"""))
    matched = con.execute("SELECT count(*) FROM matches").fetchone()[0]
    wrong = con.execute("""SELECT count(*) FROM matches m
                           LEFT JOIN truth_pairs t USING (line_id, entry_id) WHERE t.line_id IS NULL""").fetchone()[0]
    print(f"Statement lines auto-matched by SQL: {matched:,} of {n_lines:,} "
          f"({matched / n_lines:.1%}); wrong matches: {wrong}")
    print(f"Ledger entries left open: {n_entries - matched:,}")
    print("\nWhat SQL left for stage 2, by true break type (lines)")
    show(con, (f"""
        SELECT k.break_type, count(*) AS open_lines
        FROM lines l
        JOIN (SELECT trim(x) AS line_id, break_type FROM '{DATA / "answer_key.parquet"}',
                     unnest(string_split(line_ids, ',')) AS u(x)) k USING (line_id)
        WHERE l.line_id NOT IN (SELECT line_id FROM matches)
        GROUP BY 1 ORDER BY 2 DESC"""))


def main() -> None:
    con = duckdb.connect()
    setup(con)
    t0 = time.perf_counter()
    for tier, cond in TIERS.items():
        n = run_tier(con, tier, cond)
        print(f"{tier:<18} {n:>6,} matched")
    print(f"SQL matching took {(time.perf_counter() - t0) * 1000:.0f} ms")
    con.execute(f"COPY matches TO '{DATA / 'rule_matches.parquet'}' (FORMAT parquet)")
    grade(con)


if __name__ == "__main__":
    main()
