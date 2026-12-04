"""The whole month, end to end, on S3 Tables.

    python -m recon.pipeline [--limit N] [--workers 8]

  1. Load the lake into DuckDB (S3 Tables -> memory).
  2. SQL tiers match the easy majority; each match is appended as an event.
  3. Leftover ledger entries are embedded into S3 Vectors.
  4. Each leftover statement line goes to Amazon Ergo with its candidates.
  5. A simulated analyst accepts or rejects each proposal using the answer key
     (stands in for a human review queue); decisions are appended as events.
  6. Scorecard: plain SQL over match_events in the lake.
"""
from __future__ import annotations

import argparse
import json
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

import duckdb

from . import config, ergo, lake, match_rules, vectors

ROOT = Path(__file__).resolve().parent.parent
DATA, RESULTS = ROOT / "data", ROOT / "results"
OPEN_INDEX = "open-entries"


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def rows(con: duckdb.DuckDBPyConnection, sql: str, params=None) -> list[dict]:
    cur = con.cursor().execute(sql, params or [])
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def truth_by_line() -> dict[str, set[str]]:
    con = duckdb.connect()
    out: dict[str, set[str]] = {}
    for line_ids, entry_ids in con.execute(f"SELECT line_ids, entry_ids FROM '{DATA / 'answer_key.parquet'}'").fetchall():
        for l in filter(None, line_ids.split(",")):
            out[l] = set(filter(None, entry_ids.split(",")))
    return out


def candidates_for(line: dict, open_entries: dict[str, list[dict]], sims: dict[str, float]) -> list[tuple[dict, float | None]]:
    pool = [e for e in open_entries.get(line["account_id"], [])
            if abs((e["value_date"] - line["value_date"]).days) <= 5]
    amt = float(line["amount"])
    near_amount = {e["entry_id"] for e in pool if amt and abs(float(e["amount"]) - amt) <= abs(amt) * 0.02}
    pool.sort(key=lambda e: (e["entry_id"] not in near_amount, -sims.get(e["entry_id"], 0.0)))
    return [(e, sims.get(e["entry_id"])) for e in pool[:12]]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="only send N leftover lines to the model (testing)")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    RESULTS.mkdir(exist_ok=True)
    timings: dict[str, float] = {}

    con = lake.connect()
    lake.ensure_tables(con)
    # A rerun starts the month over: clear previous decisions (the lake keeps the old snapshots).
    con.execute(f"DELETE FROM {lake.T('match_events')}")
    con.execute(f"DELETE FROM {lake.T('ai_calls')}")

    t0 = time.perf_counter()
    con.execute(f"CREATE TABLE mem_lines AS SELECT * FROM {lake.T('statement_lines')}")
    con.execute(f"CREATE TABLE mem_entries AS SELECT * FROM {lake.T('ledger_entries')}")
    timings["load_lake_s"] = round(time.perf_counter() - t0, 2)

    # ── Stage 1: SQL ──────────────────────────────────────────────────────────
    match_rules.setup(con, "mem_lines", "mem_entries")
    t0 = time.perf_counter()
    for tier, cond in match_rules.TIERS.items():
        match_rules.run_tier(con, tier, cond)
    timings["sql_match_ms"] = round((time.perf_counter() - t0) * 1000)
    auto = rows(con, "SELECT * FROM matches")
    lake.append(con, "match_events", [{
        "event_id": f"EV-{uuid.uuid4().hex[:12]}", "event_at": now(), "line_ids": m["line_id"],
        "entry_ids": m["entry_id"], "action": "auto_matched", "method": m["tier"],
        "break_type": "exact_match" if m["amount_diff"] == 0 and m["day_diff"] == 0 else "within_tolerance",
        "confidence": 1.0, "explanation": f"amount diff {m['amount_diff']}, day diff {m['day_diff']}",
        "actor": "sql", "proposal_event_id": None} for m in auto])

    open_lines = rows(con, "SELECT * FROM lines WHERE line_id NOT IN (SELECT line_id FROM matches) ORDER BY line_id")
    open_entry_rows = rows(con, "SELECT * FROM entries WHERE entry_id NOT IN (SELECT entry_id FROM matches)")
    print(f"Lake load {timings['load_lake_s']}s · SQL matched {len(auto):,} lines in {timings['sql_match_ms']} ms · "
          f"left: {len(open_lines)} lines, {len(open_entry_rows)} entries")

    # ── Stage 2: S3 Vectors + Ergo ────────────────────────────────────────────
    t0 = time.perf_counter()
    vectors.reset_index(OPEN_INDEX)
    vectors.index_entries(OPEN_INDEX, open_entry_rows)
    timings["index_s"] = round(time.perf_counter() - t0, 1)
    open_entries: dict[str, list[dict]] = {}
    for e in open_entry_rows:
        open_entries.setdefault(e["account_id"], []).append(e)
    by_ref: dict[str, list[dict]] = {}
    for l in open_lines:
        if l["ref_norm"]:
            by_ref.setdefault(l["ref_norm"], []).append(l)

    todo = open_lines[: a.limit] if a.limit else open_lines

    def work(line: dict) -> tuple[dict, dict, int]:
        cands = candidates_for(line, open_entries, vectors.similar(OPEN_INDEX, line))
        sibs = [s for s in by_ref.get(line["ref_norm"] or "", []) if s["line_id"] != line["line_id"]]
        return line, ergo.resolve(line, cands, sibs), len(cands)

    t0 = time.perf_counter()
    results = []
    with ThreadPoolExecutor(a.workers) as ex:
        futs = [ex.submit(work, l) for l in todo]
        for i, f in enumerate(as_completed(futs), 1):
            results.append(f.result())
            if i % 25 == 0:
                print(f"  ergo {i}/{len(todo)}")
    timings["ergo_wall_s"] = round(time.perf_counter() - t0, 1)

    truth = truth_by_line()
    calls, proposals, reviews, decisions = [], [], [], []
    for line, r, n in results:
        pid = f"EV-{uuid.uuid4().hex[:12]}"
        calls.append({"call_id": uuid.uuid4().hex[:12], "event_at": now(), "run": "pipeline",
                      "line_id": line["line_id"], "model_id": config.LLM_MODEL_ID,
                      "input_tokens": r["input_tokens"], "output_tokens": r["output_tokens"],
                      "latency_ms": r["latency_ms"], "cost_usd": r["cost_usd"], "n_candidates": n})
        proposed = set(r["entry_ids"]) if r.get("decision") == "match" else set()
        proposals.append({"event_id": pid, "event_at": now(), "line_ids": line["line_id"],
                          "entry_ids": ",".join(sorted(proposed)), "action": "ai_proposed",
                          "method": config.LLM_MODEL_ID, "break_type": r.get("break_type"),
                          "confidence": float(r.get("confidence") or 0), "explanation": r.get("explanation"),
                          "actor": "ergo", "proposal_event_id": None})
        correct = proposed == truth.get(line["line_id"], set())
        reviews.append({"event_id": f"EV-{uuid.uuid4().hex[:12]}", "event_at": now(), "line_ids": line["line_id"],
                        "entry_ids": ",".join(sorted(proposed)),
                        "action": "analyst_accepted" if correct else "analyst_rejected",
                        "method": "review_queue", "break_type": r.get("break_type"), "confidence": None,
                        "explanation": None, "actor": "simulated-analyst (answer key)", "proposal_event_id": pid})
        decisions.append({**{k: line[k] for k in ("line_id", "account_id", "amount", "narrative")},
                          "proposed": sorted(proposed), "truth": sorted(truth.get(line["line_id"], set())),
                          "correct": correct, **{k: r.get(k) for k in ("decision", "break_type", "confidence",
                                                                      "explanation", "input_tokens", "cache_read_tokens",
                                                                      "cache_write_tokens", "output_tokens",
                                                                      "latency_ms", "cost_usd")}})
    lake.append(con, "ai_calls", calls)
    lake.append(con, "match_events", proposals)
    lake.append(con, "match_events", reviews)
    (RESULTS / "ai_decisions.json").write_text(json.dumps(decisions, indent=1, default=str))

    summary = {"timings": timings, "vectors_cost_usd": round(vectors.cost_usd(), 5),
               "vector_usage": vectors.usage, "lines_sent_to_model": len(todo)}
    (RESULTS / "pipeline_run.json").write_text(json.dumps(summary, indent=1))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
