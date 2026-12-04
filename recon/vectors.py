"""S3 Vectors + Titan v2: find the ledger entries a messy statement line might be.

Custodian narratives are abbreviated ("HARBR PT SEC", "ST TEACHERS PENS OHIO VLY"),
so exact joins fail where meaning still matches. Entries are embedded once and
filtered by account at query time.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache

import boto3
from botocore.config import Config

from . import config

_cfg = Config(retries={"max_attempts": 8, "mode": "adaptive"}, max_pool_connections=32)
_br = boto3.client("bedrock-runtime", region_name=config.AWS_REGION, config=_cfg)
_s3v = boto3.client("s3vectors", region_name=config.AWS_REGION, config=_cfg)

usage = {"embed_tokens": 0, "put_bytes": 0, "queries": 0}


@lru_cache(maxsize=20000)
def _embed(text: str) -> tuple[float, ...]:
    r = json.loads(_br.invoke_model(
        modelId=config.EMBED_MODEL_ID,
        body=json.dumps({"inputText": text, "dimensions": config.EMBED_DIM, "normalize": True}),
    )["body"].read())
    usage["embed_tokens"] += r.get("inputTextTokenCount", 0)
    return tuple(r["embedding"])


def embed(text: str) -> list[float]:
    return list(_embed(text.strip()[:4000]))


def entry_text(e: dict) -> str:
    parts = [e["description"], f"counterparty {e['counterparty']}" if e.get("counterparty") else "",
             f"reference {e['trade_ref']}" if e.get("trade_ref") else "",
             f"ISIN {e['isin']}" if e.get("isin") else "", e["entry_type"].replace("_", " ")]
    return ". ".join(p for p in parts if p)


def line_text(l: dict) -> str:
    return f"{l['narrative']} {l.get('end_to_end_ref') or ''} {l['txn_code']}"


def reset_index(index: str) -> None:
    try:
        _s3v.create_vector_bucket(vectorBucketName=config.VECTOR_BUCKET_NAME)
    except _s3v.exceptions.ConflictException:
        pass
    try:
        _s3v.delete_index(vectorBucketName=config.VECTOR_BUCKET_NAME, indexName=index)
    except _s3v.exceptions.NotFoundException:
        pass
    _s3v.create_index(vectorBucketName=config.VECTOR_BUCKET_NAME, indexName=index, dataType="float32",
                      dimension=config.EMBED_DIM, distanceMetric="cosine",
                      metadataConfiguration={"nonFilterableMetadataKeys": ["text"]})


def index_entries(index: str, entries: list[dict]) -> int:
    with ThreadPoolExecutor(16) as ex:
        embs = list(ex.map(lambda e: embed(entry_text(e)), entries))
    vecs = [{"key": e["entry_id"], "data": {"float32": v},
             "metadata": {"account_id": e["account_id"], "text": entry_text(e)[:500]}}
            for e, v in zip(entries, embs)]
    for i in range(0, len(vecs), 200):
        _s3v.put_vectors(vectorBucketName=config.VECTOR_BUCKET_NAME, indexName=index, vectors=vecs[i:i + 200])
    usage["put_bytes"] += len(vecs) * config.EMBED_DIM * 4
    return len(vecs)


def similar(index: str, line: dict, top_k: int = 30) -> dict[str, float]:
    """entry_id -> cosine similarity, restricted to the line's account."""
    usage["queries"] += 1
    hits = _s3v.query_vectors(vectorBucketName=config.VECTOR_BUCKET_NAME, indexName=index,
                              queryVector={"float32": embed(line_text(line))}, topK=top_k,
                              filter={"account_id": line["account_id"]}, returnDistance=True)["vectors"]
    return {h["key"]: round(1 - h["distance"], 4) for h in hits}


def cost_usd() -> float:
    p = config.PRICE
    return (usage["embed_tokens"] / 1000 * p["titan_embed_per_1k"]
            + usage["put_bytes"] / 1e9 * p["s3_vectors_put_per_gb"]
            + usage["queries"] / 1000 * p["s3_vectors_query_per_1k"])
