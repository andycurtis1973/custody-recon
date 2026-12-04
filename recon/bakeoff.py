"""Model bake-off on the hard part: the lines SQL could not match.

    python -m recon.bakeoff [--models nova-micro,nova-lite,...]

Every model gets the identical prompt, candidates and siblings (built once), and
is graded against the answer key. The Ergo row is re-run here too so all rows
come from the same run. Results: results/bakeoff.json
"""
from __future__ import annotations

import argparse
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import duckdb

from . import ergo, match_rules, vectors
from .pipeline import OPEN_INDEX, candidates_for, truth_by_line

ROOT = Path(__file__).resolve().parent.parent

# On-demand prices per 1K tokens, AWS Price List API, us-east-1, 2026-12-03.
MODELS = {
    "nova-micro": ("us.amazon.nova-micro-v1:0", {"in": 0.000035, "out": 0.00014}, 2000),
    "nova-lite": ("us.amazon.nova-lite-v1:0", {"in": 0.00006, "out": 0.00024}, 2000),
    "nova-2-lite": ("us.amazon.nova-2-lite-v1:0", {"in": 0.00033, "out": 0.00275}, 2000),
    "nova-2-lite-reasoning": ("us.amazon.nova-2-lite-v1:0", {"in": 0.00033, "out": 0.00275}, 4000,
                              {"reasoningConfig": {"type": "enabled", "maxReasoningEffort": "low"}}),
    "nova-pro": ("us.amazon.nova-pro-v1:0", {"in": 0.0008, "out": 0.0032}, 2000),
    "ergo": ("us.amazon.ergo-1.0", {"in": 0.0011, "out": 0.0033, "cache_read": 0.000033,
                                    "cache_write": 0.001375}, 4000),
    "ergo-low": ("us.amazon.ergo-1.0", {"in": 0.0011, "out": 0.0033, "cache_read": 0.000033,
                                        "cache_write": 0.001375}, 4000,
                 {"reasoningConfig": {"type": "enabled", "maxReasoningEffort": "low"}}),
    "ergo-global-low": ("global.amazon.ergo-1.0", {"in": 0.001, "out": 0.003, "cache_read": 0.00003,
                                                   "cache_write": 0.00125}, 4000,
                        {"reasoningConfig": {"type": "enabled", "maxReasoningEffort": "low"}}),
}


def build_cases() -> list[tuple[dict, list, list]]:
    con = duckdb.connect()
    match_rules.setup(con)
    for tier, cond in match_rules.TIERS.items():
        match_rules.run_tier(con, tier, cond)
    cur = con.cursor()

    def rows(sql):
        c = cur.execute(sql)
        cols = [d[0] for d in c.description]
        return [dict(zip(cols, r)) for r in c.fetchall()]

    lines = rows("SELECT * FROM lines WHERE line_id NOT IN (SELECT line_id FROM matches) ORDER BY line_id")
    ents = rows("SELECT * FROM entries WHERE entry_id NOT IN (SELECT entry_id FROM matches)")
    by_acct: dict[str, list[dict]] = {}
    for e in ents:
        by_acct.setdefault(e["account_id"], []).append(e)
    by_ref: dict[str, list[dict]] = {}
    for l in lines:
        if l["ref_norm"]:
            by_ref.setdefault(l["ref_norm"], []).append(l)
    with ThreadPoolExecutor(16) as ex:
        sims = list(ex.map(lambda l: vectors.similar(OPEN_INDEX, l), lines))
    return [(l, candidates_for(l, by_acct, s),
             [x for x in by_ref.get(l["ref_norm"] or "", []) if x["line_id"] != l["line_id"]])
            for l, s in zip(lines, sims)]


def run_model(name: str, cases, truth) -> dict:
    model_id, prices, max_tokens, *rest = MODELS[name]
    extra = rest[0] if rest else None
    t0 = time.perf_counter()
    with ThreadPoolExecutor(8) as ex:
        res = list(ex.map(lambda c: ergo.resolve(*c, model_id=model_id, prices=prices,
                                              max_tokens=max_tokens, extra=extra), cases))
    wall = time.perf_counter() - t0
    correct = wrong = missed = false_alarm = 0
    by_type: dict[str, list[int]] = {}
    for (line, _, _), r in zip(cases, res):
        prop = set(r["entry_ids"]) if r.get("decision") == "match" else set()
        t = truth.get(line["line_id"], set())
        ok = prop == t
        correct += ok
        if not ok:
            if prop and t:
                wrong += 1          # matched to the wrong entries
            elif prop and not t:
                false_alarm += 1    # matched something that has no ledger entry
            else:
                missed += 1         # said no_match, but there was a match
        bt = r.get("break_type") or "none"
        by_type.setdefault(bt, [0, 0])
        by_type[bt][0] += 1
        by_type[bt][1] += ok
    n = len(cases)
    cost = sum(r["cost_usd"] for r in res)
    return {"model": name, "model_id": model_id, "lines": n, "correct": correct,
            "accuracy_pct": round(100 * correct / n, 1),
            "wrong_matches": wrong + false_alarm, "missed_to_human": missed,
            "cost_usd": round(cost, 4), "cost_per_1k_lines_usd": round(cost / n * 1000, 2),
            "avg_output_tokens": round(sum(r["output_tokens"] for r in res) / n),
            "median_latency_s": round(sorted(r["latency_ms"] for r in res)[n // 2] / 1000, 2),
            "wall_s": round(wall, 1)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", default=",".join(MODELS))
    a = ap.parse_args()
    cases = build_cases()
    truth = truth_by_line()
    print(f"{len(cases)} hard lines, avg {sum(len(c[1]) for c in cases) / len(cases):.1f} candidates each")
    out_path = ROOT / "results" / "bakeoff.json"
    results = json.loads(out_path.read_text()) if out_path.exists() else {}
    for name in a.models.split(","):
        r = run_model(name, cases, truth)
        results[name] = r
        out_path.write_text(json.dumps(results, indent=1))
        print(json.dumps(r))


if __name__ == "__main__":
    main()
