"""The month's scorecard: plain SQL over the append-only events in S3 Tables.

    python -m recon.scorecard
"""
from __future__ import annotations

import json
from pathlib import Path

from . import lake

RESULTS = Path(__file__).resolve().parent.parent / "results"

# Current state of each statement line = its latest decision.
CURRENT = """
WITH ev AS (SELECT * FROM {me}),
reviewed AS (
    SELECT p.line_ids, p.break_type, p.entry_ids, p.confidence, r.action AS review
    FROM ev p JOIN ev r ON r.proposal_event_id = p.event_id
    WHERE p.action = 'ai_proposed')
"""


def q(con, sql):
    cur = con.cursor().execute(sql)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def main() -> None:
    con = lake.connect()
    me, calls, lines = lake.T("match_events"), lake.T("ai_calls"), lake.T("statement_lines")
    pre = CURRENT.format(me=me)
    out = {}
    out["month"] = q(con, f"""{pre}
        SELECT (SELECT count(*) FROM {lines}) AS statement_lines,
               (SELECT count(*) FROM ev WHERE action = 'auto_matched') AS sql_auto_matched,
               (SELECT count(*) FROM reviewed) AS sent_to_ai,
               (SELECT count(*) FROM reviewed WHERE review = 'analyst_accepted') AS ai_accepted,
               (SELECT count(*) FROM reviewed WHERE review = 'analyst_rejected') AS ai_rejected""")[0]
    m = out["month"]
    m["resolved_pct"] = round(100 * (m["sql_auto_matched"] + m["ai_accepted"]) / m["statement_lines"], 1)
    m["left_for_humans"] = m["statement_lines"] - m["sql_auto_matched"] - m["ai_accepted"]

    # The number a risk committee asks about: when the AI says "match", how often is it wrong?
    out["ai_quality"] = q(con, f"""{pre}
        SELECT count(*) FILTER (WHERE entry_ids <> '') AS ai_said_match,
               count(*) FILTER (WHERE entry_ids <> '' AND review = 'analyst_accepted') AS correct_matches,
               count(*) FILTER (WHERE entry_ids <> '' AND review = 'analyst_rejected') AS wrong_matches,
               count(*) FILTER (WHERE entry_ids = '') AS ai_said_no_match,
               count(*) FILTER (WHERE entry_ids = '' AND review = 'analyst_accepted') AS correct_no_match,
               count(*) FILTER (WHERE entry_ids = '' AND review = 'analyst_rejected') AS missed_matches
        FROM reviewed""")[0]
    aq = out["ai_quality"]
    aq["match_precision_pct"] = round(100 * aq["correct_matches"] / max(aq["ai_said_match"], 1), 1)

    out["by_break_type"] = q(con, f"""{pre}
        SELECT break_type, count(*) AS n,
               count(*) FILTER (WHERE review = 'analyst_accepted') AS accepted
        FROM reviewed GROUP BY 1 ORDER BY 2 DESC""")
    out["by_confidence"] = q(con, f"""{pre}
        SELECT CASE WHEN confidence >= 0.9 THEN '>= 0.90' WHEN confidence >= 0.7 THEN '0.70-0.89'
                    ELSE '< 0.70' END AS confidence, count(*) AS n,
               count(*) FILTER (WHERE review = 'analyst_accepted') AS accepted
        FROM reviewed GROUP BY 1 ORDER BY 1 DESC""")
    out["ai_cost"] = q(con, f"""
        SELECT count(*) AS calls, sum(input_tokens) AS input_tokens, sum(output_tokens) AS output_tokens,
               round(sum(cost_usd), 4) AS cost_usd_billed,
               round(sum(input_tokens) / 1000 * 0.0011 + sum(output_tokens) / 1000 * 0.0033, 4)
                   AS cost_usd_if_uncached,
               round(median(latency_ms) / 1000, 1) AS median_latency_s
        FROM {calls}""")[0]
    (RESULTS / "scorecard.json").write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(out, indent=1, default=str))


if __name__ == "__main__":
    main()
