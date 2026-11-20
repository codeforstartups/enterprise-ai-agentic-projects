#!/usr/bin/env python3
"""Mirror documents/tenants/** into S3 and generate Bedrock metadata sidecars.

For each document it derives tenant_id + department + audience from the folder path,
writes `<key>.metadata.json` next to it in S3, and uploads both. Idempotent: re-running
re-uploads changed files. After uploading, run scripts/sync_knowledge_base.py.

Env (from `terraform output agent_env` or scripts/.env):
  AWS_REGION, DOCUMENTS_BUCKET
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import boto3

REGION = os.environ.get("AWS_REGION", "ap-south-1")
BUCKET = os.environ.get("DOCUMENTS_BUCKET")
ROOT = Path(__file__).resolve().parent.parent / "documents"
SUPPORTED = {".pdf", ".txt", ".md", ".html", ".doc", ".docx", ".csv", ".xls", ".xlsx"}

s3 = boto3.client("s3", region_name=REGION)


def audience_for(department: str) -> list[str]:
    if department == "public":
        return ["public"]
    return [department, "all"]


def metadata_for(key: str, parts: list[str]) -> dict:
    # parts = ["tenants", tenant_id, department, ...]
    tenant_id = parts[1] if len(parts) > 1 else "unknown"
    department = parts[2] if len(parts) > 2 else "public"
    return {
        "metadataAttributes": {
            "tenant_id": tenant_id,
            "department": department,
            "audience": audience_for(department),
            "doc_type": "policy",
            "sensitivity": "public" if department == "public" else "internal",
            "source_path": key,
            "ingested_via": "upload_documents.py",
        }
    }


def main() -> int:
    if not BUCKET:
        print("ERROR: set DOCUMENTS_BUCKET (see `terraform output documents_bucket`).", file=sys.stderr)
        return 2
    base = ROOT / "tenants"
    if not base.exists():
        print(f"Nothing to upload: {base} does not exist. Add files under documents/tenants/<tenant>/<dept>/.")
        return 0

    uploaded = 0
    for path in sorted(base.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in SUPPORTED:
            continue
        rel = path.relative_to(ROOT).as_posix()        # tenants/icici/hr/leave-policy.pdf
        parts = rel.split("/")
        print(f"  ↑ {rel}")
        s3.upload_file(str(path), BUCKET, rel)

        # Prefer a hand-written sidecar if present, else generate one.
        sidecar = path.with_suffix(path.suffix + ".metadata.json")
        if sidecar.exists():
            meta = json.loads(sidecar.read_text())
        else:
            meta = metadata_for(rel, parts)
        s3.put_object(
            Bucket=BUCKET,
            Key=f"{rel}.metadata.json",
            Body=json.dumps(meta).encode(),
            ContentType="application/json",
        )
        uploaded += 1

    print(f"\nUploaded {uploaded} document(s) + metadata to s3://{BUCKET}/tenants/")
    if uploaded:
        print("Next: python scripts/sync_knowledge_base.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
