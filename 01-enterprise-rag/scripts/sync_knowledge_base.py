#!/usr/bin/env python3
"""Start a Bedrock KB ingestion job and poll until COMPLETE or FAILED.

Run after upload_documents.py. Incremental: Bedrock only (re)processes changed objects.
Prints per-job document statistics so you know how many chunks were indexed/failed.

Env (from `terraform output agent_env` or scripts/.env):
  AWS_REGION, KNOWLEDGE_BASE_ID, DATA_SOURCE_ID
"""
from __future__ import annotations

import os
import sys
import time

import boto3

REGION = os.environ.get("AWS_REGION", "ap-south-1")
KB_ID = os.environ.get("KNOWLEDGE_BASE_ID")
DS_ID = os.environ.get("DATA_SOURCE_ID")

client = boto3.client("bedrock-agent", region_name=REGION)


def main() -> int:
    if not (KB_ID and DS_ID):
        print("ERROR: set KNOWLEDGE_BASE_ID and DATA_SOURCE_ID (see `terraform output`).", file=sys.stderr)
        return 2

    job = client.start_ingestion_job(knowledgeBaseId=KB_ID, dataSourceId=DS_ID)
    job_id = job["ingestionJob"]["ingestionJobId"]
    print(f"Started ingestion job {job_id} on KB {KB_ID} / DS {DS_ID}")

    terminal = {"COMPLETE", "FAILED", "STOPPED"}
    while True:
        resp = client.get_ingestion_job(
            knowledgeBaseId=KB_ID, dataSourceId=DS_ID, ingestionJobId=job_id
        )
        j = resp["ingestionJob"]
        status = j["status"]
        stats = j.get("statistics", {})
        print(
            f"  status={status} "
            f"scanned={stats.get('numberOfDocumentsScanned', '?')} "
            f"indexed={stats.get('numberOfNewDocumentsIndexed', '?')} "
            f"modified={stats.get('numberOfModifiedDocumentsIndexed', '?')} "
            f"deleted={stats.get('numberOfDocumentsDeleted', '?')} "
            f"failed={stats.get('numberOfDocumentsFailed', '?')}"
        )
        if status in terminal:
            if status == "FAILED":
                for reason in j.get("failureReasons", []):
                    print(f"  ! {reason}", file=sys.stderr)
                print("\nCheck: S3 permissions, file formats, and vector-index dimension.", file=sys.stderr)
                return 1
            print("\nIngestion complete. The Knowledge Base is queryable.")
            return 0
        time.sleep(10)


if __name__ == "__main__":
    raise SystemExit(main())
