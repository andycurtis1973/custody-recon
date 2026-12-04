"""Counterfactual: skip the SQL stage and send every statement line to the model.

    python -m recon.baseline_llm_everything --sample 100

Same retrieval (S3 Vectors over ALL ledger entries, account filter, ±5 days,
near-amount first, max 12) and the same Ergo prompt. A random sample of the lines
SQL already matched is sent to the model; cost and accuracy are measured, then
cost is projected to the whole month. Results: results/baseline_llm_everything.json
"""
from __future__ import annotations

import argparse
import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import duckdb

from . import ergo, match_rules, vectors
from .pipeline import candidates_for, truth_by_line

ROOT = Path(__file__).resolve().parent.parent
ALL_INDEX = "all-entries"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", type=int, default=100)
    a = ap.parse_args()
    con = duckdb.connect()
    match_rules.setup(con)
    for tier, cond in match_rules.TIERS.items():
        match_rules.run_tier(con, tier, cond)
    cur = con.cursor()

    def rows(sql):
        c = cur.execute(sql)
        cols = [d[0] for d in c.description]
        return [dict(zip(cols, r)) for r in c.fetchall()]

    entries = rows("SELECT * FROM entries")
    easy = rows("SELECT l.* FROM lines l JOIN matches m USING (line_id) ORDER BY line_id")
    all_lines = rows("SELECT * FROM lines")
    sample = random.Random(7).sample(easy, a.sample)

    vectors.reset_index(ALL_INDEX)
    vectors.index_entries(ALL_INDEX, entries)
    by_acct: dict[str, list[dict]] = {}
    for e in entries:
        by_acct.setdefault(e["account_id"], []).append(e)
    by_ref: dict[str, list[dict]] = {}
    for l in all_lines:
        if l["ref_norm"]:
            by_ref.setdefault(l["ref_norm"], []).append(l)

    def work(line):
        cands = candidates_for(line, by_acct, vectors.similar(ALL_INDEX, line))
        sibs = [s for s in by_ref.get(line["ref_norm"] or "", []) if s["line_id"] != line["line_id"]]
        return line, ergo.resolve(line, cands, sibs), len(cands)

    t0 = time.perf_counter()
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(work, sample))
    wall = time.perf_counter() - t0

    truth = truth_by_line()
    correct = wrong = missed = 0
    examples = []
    for line, r, n in res:
        prop = set(r["entry_ids"]) if r.get("decision") == "match" else set()
        t = truth[line["line_id"]]
        if prop == t:
            correct += 1
        elif prop:
            wrong += 1
            examples.append({"line": line["narrative"], "amount": str(line["amount"]), "proposed": sorted(prop),
                             "truth": sorted(t), "why": r.get("explanation")})
        else:
            missed += 1
    n = len(res)
    cost = sum(r["cost_usd"] for _, r, _ in res)
    tin = sum(r["input_tokens"] for _, r, _ in res)
    tout = sum(r["output_tokens"] for _, r, _ in res)
    month_lines = len(all_lines)
    out = {
        "sampled_easy_lines": n, "correct": correct, "wrong_matches": wrong, "missed": missed,
        "avg_candidates": round(sum(c for *_, c in res) / n, 1),
        "cost_per_line_usd": round(cost / n, 5),
        "cost_per_line_if_uncached_usd": round((tin * 0.0011 + tout * 0.0033) / 1000 / n, 5),
        "projected_month_llm_cost_usd": round(cost / n * month_lines, 2),
        "projected_month_model_minutes_at_8_parallel": round(wall / n * month_lines / 60, 1),
        "sql_on_same_lines": {"correct": n, "wrong": 0, "cost_usd": 0.0},
        "wrong_examples": examples,
    }
    (ROOT / "results" / "baseline_llm_everything.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
