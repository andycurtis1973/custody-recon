"""Amazon Ergo 1.0 on Bedrock: resolve one break given its candidates."""
from __future__ import annotations

import json
import re
import time

import boto3
from botocore.config import Config

from . import config

_br = boto3.client("bedrock-runtime", region_name=config.AWS_REGION,
                   config=Config(retries={"max_attempts": 10, "mode": "adaptive"},
                                 read_timeout=180, max_pool_connections=32))

BREAK_TYPES = [
    "exact_match", "reference_mismatch", "late_settlement", "rounding", "fees_netted",
    "withholding_tax", "partial_settlement", "batched_payment", "unbooked_cash_item", "other",
]

SYSTEM = f"""You are a cash reconciliation analyst at a fund administrator.
You get ONE custodian statement line that automatic rules could not match, and the
open internal ledger entries for the same account and nearby dates. Decide which
entry or entries the line settles.

Rules:
- Only choose entry_ids from the candidates given. Never invent one.
- A line may settle several entries (a batched payment): their amounts must sum to it.
- A line may be one part of a partial settlement of a single entry; other open lines
  carrying the same reference are shown to help you check the parts add up.
- Amounts are signed: positive is cash in, negative is cash out.
- Explain any amount difference with arithmetic (fee, withholding tax, rounding).
- If nothing fits, answer no_match. Custody fees and cash interest are often never
  booked internally: that is unbooked_cash_item, not a match.
- Prefer no_match over a guess. A wrong match is worse than an open break.

Reply with only this JSON:
{{"decision": "match" | "no_match",
  "entry_ids": ["..."],
  "break_type": one of {BREAK_TYPES},
  "confidence": 0.0-1.0,
  "explanation": "one or two sentences for the analyst, with the arithmetic"}}"""


def fmt_entry(e: dict, sim: float | None) -> str:
    s = (f"- {e['entry_id']} | {e['value_date']} | {e['currency']} {float(e['amount']):,.2f} | "
         f"{e['entry_type']} | ref {e.get('trade_ref') or '-'} | {e['description']}")
    return s + (f" | similarity {sim:.2f}" if sim is not None else "")


def fmt_line(l: dict) -> str:
    return (f"{l['line_id']} | {l['value_date']} | {l['currency']} {float(l['amount']):,.2f} | "
            f"{l['txn_code']} | e2e ref {l.get('end_to_end_ref') or '-'} | {l['narrative']}")


def resolve(line: dict, candidates: list[tuple[dict, float | None]], siblings: list[dict],
            model_id: str | None = None, prices: dict | None = None, max_tokens: int | None = None,
            extra: dict | None = None) -> dict:
    """prices: {"in", "out", "cache_read", "cache_write"} per 1K tokens; defaults to Ergo's."""
    user = [f"Statement line ({line['custodian_id']}, account {line['account_id']}):", fmt_line(line), "",
            f"Open ledger candidates ({len(candidates)}):"]
    user += [fmt_entry(e, s) for e, s in candidates] or ["(none)"]
    if siblings:
        user += ["", "Other open statement lines with the same reference:"] + [fmt_line(s) for s in siblings]
    t0 = time.perf_counter()
    r = _br.converse(modelId=model_id or config.LLM_MODEL_ID, system=[{"text": SYSTEM}],
                     messages=[{"role": "user", "content": [{"text": "\n".join(user)}]}],
                     inferenceConfig={"maxTokens": max_tokens or config.LLM_MAX_TOKENS},
                     **({"additionalModelRequestFields": extra} if extra else {}))
    ms = int((time.perf_counter() - t0) * 1000)
    text = "".join(c.get("text", "") for c in r["output"]["message"]["content"])
    u = r["usage"]
    p = prices or {"in": config.PRICE["ergo_in_per_1k"], "out": config.PRICE["ergo_out_per_1k"],
                   "cache_read": config.PRICE["ergo_cache_read_per_1k"],
                   "cache_write": config.PRICE["ergo_cache_write_per_1k"]}
    out = _parse(text)
    valid = {e["entry_id"] for e, _ in candidates}
    out["entry_ids"] = [x for x in out.get("entry_ids") or [] if x in valid]
    if out.get("decision") == "match" and not out["entry_ids"]:
        out["decision"] = "no_match"
    cr, cw = u.get("cacheReadInputTokens", 0), u.get("cacheWriteInputTokens", 0)
    out.update(input_tokens=u["inputTokens"] + cr + cw, cache_read_tokens=cr, cache_write_tokens=cw,
               output_tokens=u["outputTokens"], latency_ms=ms,
               cost_usd=(u["inputTokens"] * p["in"] + cr * p.get("cache_read", p["in"])
                         + cw * p.get("cache_write", p["in"]) + u["outputTokens"] * p["out"]) / 1000)
    return out


def _parse(text: str) -> dict:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return json.loads(m.group(0)) if m else {}
    except json.JSONDecodeError:
        return {"decision": "no_match", "entry_ids": [], "break_type": "other", "confidence": 0.0,
                "explanation": f"unparseable model output: {text[:200]}"}
