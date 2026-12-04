# Cost and ease: data first vs. the alternatives

All numbers measured on this repo's run (Nov 2026 synthetic month, 2,640 statement lines),
priced from the AWS Price List API (us-east-1, 2026-12-03).

## 1. The model bill: data first vs. "send everything to the LLM"

| | Data first (SQL → Ergo on leftovers) | LLM on every line |
|---|---|---|
| Lines the model reads | **302 (11%)** | 2,640 (100%) |
| Model cost, this month | **$1.26** (+ $0.017 S3 Vectors/Titan) | **$11.30** (projected from 100-line sample) |
| Time | **76 ms SQL + ~2 min Ergo** | ~15 min of model calls (8 parallel) |
| Wrong matches | 0 | 0 on the 100 sampled easy lines |
| At 1M lines/day | ~$475/day | ~$4,280/day |
| Per year (252 business days) | **~$120K** | **~$1.08M** |

**The honest takeaway:** the LLM was *not* less accurate on the easy lines (100/100). The win is
that SQL gets the same answer for **$0, in milliseconds, and deterministically**: an auditor can
read four WHERE clauses. You pay for reasoning only where reasoning is needed. **9× cheaper**,
and the gap stays 9× at any volume because it's set by the share of lines SQL clears.

Projection assumptions: same 11.4% leftover rate and measured per-line costs ($0.00416 leftover,
$0.00428 per line in the LLM-on-everything run); no volume discounts; Ergo standard on-demand pricing.
Ergo's batch and flex tiers are listed at the same per-token price as standard, so batching doesn't change this.

## 2. The infrastructure: what you don't have to run

| Job | Data first | A typical earlier AWS build |
|---|---|---|
| Store both sides of the recon | S3 Tables (Iceberg) — $0.0265/GB-mo | Warehouse tables (Redshift Serverless, $0.375/RPU-hr, 60 s minimum per run) loaded by ETL |
| Query / match engine | **DuckDB, in process** — no server | The warehouse, or a recon rules engine |
| Similar-item search | S3 Vectors — $0.06/GB-mo, $0.055 per 1K queries | A vector database (OpenSearch Serverless, $0.24/OCU-hr while active), kept in sync with the warehouse |
| Audit trail | Append-only Iceberg table; every snapshot kept | Separate audit tables / logging |
| Copies of the data | **1** (open Iceberg format, readable by DuckDB, Athena, Spark, Snowflake…) | 2–3 (warehouse + vector DB + exports) |

Honest note for the video: OpenSearch Serverless can now scale to zero and Redshift Serverless
bills per second, so **at this small scale the infrastructure gap is cents, not thousands**. Don't
claim "clusters cost a fortune." The infra argument is *fewer things to build, sync and secure*;
the cost argument is the model bill above.

## 3. Ease: what it took

- **3 AWS services** (S3 Tables, S3 Vectors, Bedrock), **0 servers**, **1 copy** of the data.
- **~690 lines of Python** for load → match → AI → scorecard, of which the matching engine is
  **four SQL WHERE clauses**.
- The scorecard ("how often is the AI wrong?") is **one SQL query** over the event log, because
  every decision (SQL, AI, analyst) is appended to the lake as it happens.
- The lake loads into DuckDB in **under 1–2 seconds**; full SQL matching in **~50–150 ms**.

## Caveats to say out loud

- Synthetic data: real custodian breaks are messier than this catalog. Expect a lower AI hit rate on real statements.
- The analyst is simulated with the answer key; in production it is a review queue.
- The one AI miss ran out of reasoning budget (4,000 tokens) and returned nothing — it failed safe, to a human.

## 4. Which model? Bake-off on the 302 lines SQL couldn't match

Same prompt, same candidates, graded against the answer key (`recon/bakeoff.py`, `results/bakeoff.json`).
"Wrong matches" is the number that matters: a wrong match hides a real break.

| Model | Correct | Wrong matches | Sent to a human | Cost (302 lines) | Median latency |
|---|---|---|---|---|---|
| Nova Micro | 79.8% | 51 | 10 | $0.02 | 0.8 s |
| Nova Lite | 35.4% | 7 | 188 | $0.03 | 0.9 s |
| Nova 2 Lite (no reasoning) | 95.0% | 7 | 8 | $0.19 | 0.9 s |
| Nova Pro | 88.4% | 25 | 10 | $0.44 | 1.3 s |
| **Nova 2 Lite, low reasoning** | **99.7%** | **0** | 1 | **$0.75** | 4.1 s |
| **Amazon Ergo 1.0** | **99.0%** | **0** | 3 | $0.78 run here (≈$1.18 uncached; $1.26 first run) | 2.2 s |

Takeaways:
- Cheap non-reasoning models are cheap because they skip the thinking, and they make
  wrong matches (Micro: 51). On this task, **reasoning is what you pay for**.
- **Nova 2 Lite with low reasoning ties Ergo on quality at roughly 35% less** (no caching on its
  side vs. Ergo uncached); Ergo answers about twice as fast.
- The Ergo figure varies with prompt caching: this run reused cached prompts from the
  earlier pipeline run. In production each line is seen once, so expect closer to $1.18.
- Whichever model wins, the data-first step means it only sees 11% of the lines.

### Can Ergo itself be made cheaper? (tested 2026-12-03)

- **Reasoning effort "low":** accepted but no real effect: 720 vs 738 output tokens per line, same accuracy (99.7%). Not a lever today.
- **Global inference profile** (`global.amazon.ergo-1.0`): list price $1.00 / $3.00 per M vs $1.10 / $3.30 for `us.`, so about 9% cheaper. Trade-off: requests can be served outside US regions, which a bank's data-residency rules may not allow.
- **Fine-tuning on Bedrock:** not offered for Ergo (`customizationsSupported: []`).
- **Self-hosting the open weights:** the smallest published copy (MXFP4) is ~626 GB, so it needs an 8×H200 box such as p5en.48xlarge at $63.30/hr on-demand, about $554K/yr running 24/7. That is ~4.6× the projected ~$120K/yr Bedrock bill at 1M lines/day, before engineering and ops. It only pays at several million lines a day with the GPUs kept busy, and that throughput is unverified.
