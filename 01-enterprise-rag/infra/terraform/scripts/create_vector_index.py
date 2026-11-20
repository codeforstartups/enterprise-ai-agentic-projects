#!/usr/bin/env python3
"""Create the OpenSearch Serverless vector index backing the Bedrock Knowledge Base.

Terraform invokes this because the AWS provider has no resource for an AOSS index.
It is idempotent: if the index already exists it exits 0 without changes.

Requires: pip install "opensearch-py>=2.4" boto3
Credentials come from the standard AWS provider chain (same identity running Terraform).
"""
import argparse
import sys
import time

import boto3
from opensearchpy import (
    AWSV4SignerAuth,
    OpenSearch,
    RequestsHttpConnection,
)
from opensearchpy.exceptions import RequestError


def build_client(endpoint: str, region: str) -> OpenSearch:
    host = endpoint.replace("https://", "").replace("http://", "").rstrip("/")
    credentials = boto3.Session().get_credentials()
    auth = AWSV4SignerAuth(credentials, region, "aoss")
    return OpenSearch(
        hosts=[{"host": host, "port": 443}],
        http_auth=auth,
        use_ssl=True,
        verify_certs=True,
        connection_class=RequestsHttpConnection,
        pool_maxsize=20,
        timeout=60,
    )


def index_body(dimensions: int, vector_field: str, text_field: str, metadata_field: str) -> dict:
    return {
        "settings": {
            "index": {
                "knn": True,
                "knn.algo_param.ef_search": 512,
            }
        },
        "mappings": {
            "properties": {
                vector_field: {
                    "type": "knn_vector",
                    "dimension": dimensions,
                    "method": {
                        "name": "hnsw",
                        "engine": "faiss",
                        "space_type": "l2",
                        "parameters": {"ef_construction": 512, "m": 16},
                    },
                },
                text_field: {"type": "text"},
                metadata_field: {"type": "text", "index": False},
            }
        },
    }


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--endpoint", required=True)
    p.add_argument("--region", required=True)
    p.add_argument("--index", required=True)
    p.add_argument("--dimensions", type=int, required=True)
    p.add_argument("--vector-field", required=True)
    p.add_argument("--text-field", required=True)
    p.add_argument("--metadata-field", required=True)
    args = p.parse_args()

    client = build_client(args.endpoint, args.region)

    if client.indices.exists(args.index):
        print(f"[create_vector_index] index '{args.index}' already exists — nothing to do")
        return 0

    body = index_body(args.dimensions, args.vector_field, args.text_field, args.metadata_field)

    # AOSS is eventually consistent after the collection becomes ACTIVE; retry.
    last_err = None
    for attempt in range(1, 7):
        try:
            client.indices.create(index=args.index, body=body)
            print(f"[create_vector_index] created index '{args.index}' (dim={args.dimensions})")
            # Give AOSS a moment to make the index queryable before Bedrock uses it.
            time.sleep(30)
            return 0
        except RequestError as e:
            if getattr(e, "error", "") == "resource_already_exists_exception":
                print(f"[create_vector_index] index '{args.index}' already exists")
                return 0
            last_err = e
            print(f"[create_vector_index] attempt {attempt} failed: {e}; retrying...", file=sys.stderr)
            time.sleep(10 * attempt)
        except Exception as e:  # noqa: BLE001 - surface transient auth/network issues then retry
            last_err = e
            print(f"[create_vector_index] attempt {attempt} error: {e}; retrying...", file=sys.stderr)
            time.sleep(10 * attempt)

    print(f"[create_vector_index] FAILED after retries: {last_err}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
