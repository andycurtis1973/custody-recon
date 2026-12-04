"""Runtime configuration (env vars override)."""
from __future__ import annotations

import os

AWS_REGION = os.environ.get("AWS_REGION", "us-east-1")

TABLE_BUCKET_NAME = os.environ.get("TABLE_BUCKET_NAME", "custody-recon-lake")
TABLE_NAMESPACE = os.environ.get("TABLE_NAMESPACE", "recon")

VECTOR_BUCKET_NAME = os.environ.get("VECTOR_BUCKET_NAME", "custody-recon-vectors")
VECTOR_INDEX_NAME = os.environ.get("VECTOR_INDEX_NAME", "open-entries")

EMBED_MODEL_ID = "amazon.titan-embed-text-v2:0"
EMBED_DIM = 1024

# Amazon Ergo 1.0 must be called through an inference profile.
LLM_MODEL_ID = os.environ.get("LLM_MODEL_ID", "us.amazon.ergo-1.0")
LLM_MAX_TOKENS = 4000  # reasoning model: the budget covers its thinking too

# USD, from the AWS Price List API (us-east-1, standard tier), 2026-12-03.
PRICE = {
    "ergo_in_per_1k": 0.0011,
    "ergo_out_per_1k": 0.0033,
    "ergo_cache_read_per_1k": 0.000033,
    "ergo_cache_write_per_1k": 0.001375,
    "titan_embed_per_1k": 0.00002,
    "s3_vectors_put_per_gb": 0.20,
    "s3_vectors_query_per_1k": 0.055,
    "s3_tables_storage_per_gb_mo": 0.0265,
}


def table_bucket_arn(account_id: str) -> str:
    return f"arn:aws:s3tables:{AWS_REGION}:{account_id}:bucket/{TABLE_BUCKET_NAME}"
