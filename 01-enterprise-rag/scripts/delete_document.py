#!/usr/bin/env python3
"""Delete a document (and its sidecar) from S3, then re-sync so the KB drops its vectors.

Implements the deletion path from diagrams/sequence-diagrams.md #3: remove the source
object, then ingestion detects the removal and deletes the corresponding vectors
(reported as numberOfDocumentsDeleted). Usage:

  python scripts/delete_document.py tenants/icici/hr/leave-policy.pdf

Env: AWS_REGION, DOCUMENTS_BUCKET, KNOWLEDGE_BASE_ID, DATA_SOURCE_ID
"""
from __future__ import annotations

import os
import sys

import boto3

REGION = os.environ.get("AWS_REGION", "ap-south-1")
BUCKET = os.environ.get("DOCUMENTS_BUCKET")
KB_ID = os.environ.get("KNOWLEDGE_BASE_ID")
DS_ID = os.environ.get("DATA_SOURCE_ID")

s3 = boto3.client("s3", region_name=REGION)


def main(argv: list[str]) -> int:
    if len(argv) != 1:
        print(__doc__)
        return 2
    if not BUCKET:
        print("ERROR: set DOCUMENTS_BUCKET.", file=sys.stderr)
        return 2
    key = argv[0]
    for k in (key, f"{key}.metadata.json"):
        try:
            s3.delete_object(Bucket=BUCKET, Key=k)
            print(f"deleted s3://{BUCKET}/{k}")
        except s3.exceptions.ClientError as e:  # noqa: PERF203
            print(f"skip {k}: {e}", file=sys.stderr)
    print("\nNow run: python scripts/sync_knowledge_base.py  (vectors are removed on sync)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
