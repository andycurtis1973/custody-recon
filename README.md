# Custody cash reconciliation: most of your Gen AI project is a join

Status: **end to end on AWS.** See `results/scorecard.json` and **`results/cost_and_ease.md`** (the cost/ease segment for the video).

| Month (2,640 lines) | |
|---|---|
| SQL auto-matched | 2,338 (88.6%), 76 ms, $0 |
| Sent to Amazon Ergo | 302: 289 matched, 12 unbooked fees/interest flagged, 1 failed safe to a human |
| Wrong matches | **0** |
| Cost | **$1.26 Ergo + $0.02 S3 Vectors/Titan** vs **$11.30** sending every line to the LLM (9×) |

All data is synthetic. Custodians, brokers, funds, investors and securities are fictional.

## Pipeline

| Stage | What | Tech |
|---|---|---|
| 0 | One month (Nov 2026) of ledger entries + custodian statement lines, with a break catalog and an answer key | `recon/generate.py` |
| 1 | Rule matching in 4 tiers; only unambiguous 1:1 matches accepted | DuckDB SQL, `recon/match_rules.py` |
| 2 | Leftover breaks: similar-candidate search + reasoning | S3 Vectors (Titan v2) + Amazon Ergo 1.0, `recon/pipeline.py` |
| 3 | Analyst confirm/reject written back as events; scorecard in SQL | S3 Tables (Iceberg), append-only, `recon/scorecard.py` |
| — | Counterfactual: LLM on every line | `recon/baseline_llm_everything.py` |
| — | Model bake-off on the hard lines (Nova family vs Ergo) | `recon/bakeoff.py` |

## Stage 1 result (seed 20261203)

- 2,645 ledger entries, 2,640 statement lines, 8 funds at 3 custodians
- **SQL auto-matched 2,338 lines (88.6%) in ~50 ms, 0 wrong** against the answer key
- Left for stage 2 (by true cause): withholding tax 95, fees netted 66, messy 50, partial settlements 47, custody fees/interest not booked 12, late settlement 11, batched dividends 10, FX rounding 6, near-duplicate trades 4

Lesson found on the way: a $200,000 partial from one investor was auto-matched to a $200,000
subscription from another, even though the references disagreed. Round amounts collide, so
the amount tiers now refuse a match when both sides carry clearly different references.

## Run

```bash
uv venv .venv --python 3.12 && uv pip install --python .venv/bin/python duckdb==2.0.1 boto3==1.44.17
.venv/bin/python -m recon.generate      # data/*.parquet
.venv/bin/python -m recon.match_rules   # tiers + grading (local)
.venv/bin/python -m recon.load --reset  # S3 table bucket + Iceberg tables
.venv/bin/python -m recon.pipeline      # SQL -> S3 Vectors -> Ergo -> events in the lake (~2 min, ~$1.30)
.venv/bin/python -m recon.scorecard
.venv/bin/python -m recon.baseline_llm_everything --sample 100   # ~$0.45
```

## Demo and video

- **Demo** (`web/`): `python web/build_demo.py` writes `web/site/` (index.html + data.json + queue.json) from the real run. It shows the month as a waterfall on one axis, a browsable review queue of all 302 Ergo decisions with their explanations, the cost comparison, the model bake-off, and the four SQL tiers. Published as a private claude.ai artifact.
- **Video** (`video/`): same pipeline as earlier builds. `python3 render.py` previews slides; `python3 build_assets.py` writes slides + `assets/script.json`; `python3 launch.py run` voices the narration with F5-TTS on a g4dn.xlarge (~$0.20); `python3 assemble_local.py` writes `video/out/custody_recon_demo.mp4`. Every number on screen is read from `results/*.json`.
