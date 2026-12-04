"""Build the demo's data files from the real run.

    python web/build_demo.py   ->  web/site/index.html (copied) + web/site/data.json + web/site/queue.json
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
R, D, SITE = ROOT / "results", ROOT / "data", ROOT / "web" / "site"


def main() -> None:
    SITE.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    sc = json.loads((R / "scorecard.json").read_text())
    tiers = dict(con.execute(f"SELECT tier, count(*) FROM '{D / 'rule_matches.parquet'}' GROUP BY 1 ORDER BY 1").fetchall())
    run = json.loads((R / "pipeline_run.json").read_text())
    base = json.loads((R / "baseline_llm_everything.json").read_text())
    bake = json.loads((R / "bakeoff.json").read_text())
    data = {
        "month": sc["month"], "quality": sc["ai_quality"], "cost": sc["ai_cost"],
        "tiers": tiers, "timings": run["timings"], "vectors_cost": run["vectors_cost_usd"],
        "baseline": {k: base[k] for k in ("sampled_easy_lines", "correct", "wrong_matches",
                                          "cost_per_line_usd", "projected_month_llm_cost_usd",
                                          "projected_month_model_minutes_at_8_parallel")},
        "bakeoff": [bake[k] for k in ("nova-micro", "nova-lite", "nova-2-lite", "nova-pro",
                                       "nova-2-lite-reasoning", "ergo") if k in bake],
    }
    (SITE / "data.json").write_text(json.dumps(data, default=str))

    dec = json.loads((R / "ai_decisions.json").read_text())
    ids = sorted({e for d in dec for e in d["proposed"] + d["truth"]})
    ents = {r[0]: {"id": r[0], "date": str(r[1]), "amount": float(r[2]), "type": r[3], "ref": r[4], "desc": r[5]}
            for r in con.execute(f"""SELECT entry_id, value_date, amount, entry_type, trade_ref, description
                                     FROM '{D / 'ledger_entries.parquet'}' WHERE entry_id IN ({','.join('?' * len(ids))})""",
                                 ids).fetchall()} if ids else {}
    lines = {r[0]: r[1:] for r in con.execute(f"""SELECT line_id, custodian_id, value_date, currency, txn_code, end_to_end_ref
                                                  FROM '{D / 'statement_lines.parquet'}'""").fetchall()}
    queue = []
    for d in sorted(dec, key=lambda x: x["line_id"]):
        cust, vd, ccy, code, e2e = lines[d["line_id"]]
        queue.append({"id": d["line_id"], "acct": d["account_id"], "cust": cust, "date": str(vd), "ccy": ccy,
                      "code": code, "e2e": e2e, "amount": float(d["amount"]), "narr": d["narrative"],
                      "decision": d["decision"] or "no answer", "type": d["break_type"] or "none",
                      "conf": d["confidence"], "why": d["explanation"] or "Ran out of reasoning budget; sent to a person.",
                      "proposed": [ents[e] for e in d["proposed"]], "truth": d["truth"],
                      "ok": d["correct"], "tokens": (d["input_tokens"] or 0) + (d["output_tokens"] or 0),
                      "cost": round(d["cost_usd"] or 0, 5), "ms": d["latency_ms"]})
    (SITE / "queue.json").write_text(json.dumps(queue, default=str))
    tpl = ROOT / "web" / "index.html"
    if tpl.exists():
        shutil.copy(tpl, SITE / "index.html")
    print(f"data.json {(SITE / 'data.json').stat().st_size / 1e3:.0f} KB · queue.json "
          f"{(SITE / 'queue.json').stat().st_size / 1e3:.0f} KB · {len(queue)} decisions")


if __name__ == "__main__":
    main()
