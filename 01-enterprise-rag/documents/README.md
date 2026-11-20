# Documents — drop your ICICI PDFs here

This is the staging area for source documents. The upload script mirrors this folder
into the S3 bucket under tenant/department-scoped prefixes, generates a Bedrock
metadata sidecar for every file, and the sync script (re)ingests them into the
Knowledge Base.

## Folder layout (this maps to S3 keys + access control)

```
documents/
  tenants/
    icici/                      # tenant_id
      hr/                       # department  → audience = [hr, all]
        leave-policy.pdf
      accounts/                 # department  → audience = [accounts, all]
        reimbursement-policy.pdf
      engineering/
        secure-sdlc-standard.pdf
      legal/
        data-retention-policy.pdf
      public/                   # customer-facing → audience = [public]
        health-insurance-policy.pdf
        motor-insurance-brochure.pdf
```

- `tenants/<tenant_id>/` → hard multi-tenant isolation (filter `tenant_id`).
- the next folder is the **department**; `public/` marks customer-facing docs.
- S3 inclusion prefix is `tenants/` (see `s3_inclusion_prefixes` in Terraform).

## Metadata sidecars

Bedrock reads a sidecar named `<document>.metadata.json` sitting next to each file in
S3. `scripts/upload_documents.py` generates one automatically from the folder path, so
you normally don't write these by hand. Override by placing your own sidecar next to the
PDF before uploading.

Generated shape (`leave-policy.pdf.metadata.json`):

```json
{
  "metadataAttributes": {
    "tenant_id":      "icici",
    "department":     "hr",
    "audience":       ["hr", "all"],
    "doc_type":       "policy",
    "sensitivity":    "internal",
    "source_path":    "tenants/icici/hr/leave-policy.pdf",
    "ingested_via":   "upload_documents.py"
  }
}
```

`audience` is the access-control key the agent filters on at query time (see
`agent/acl.py`): a customer principal retrieves only `audience` containing `public`;
an HR employee retrieves `hr` or `all`; an admin retrieves everything in the tenant.

## Supported formats
PDF, TXT, MD, HTML, DOC, DOCX, CSV, XLS, XLSX. Unsupported formats are silently skipped
by Bedrock ingestion.

## Workflow
```bash
# 1. add PDFs under documents/tenants/icici/<department>/
# 2. upload to S3 (+ generate sidecars)
python scripts/upload_documents.py
# 3. (re)ingest into the Knowledge Base and wait
python scripts/sync_knowledge_base.py
```

> Note: `.pdf`, `.docx` etc. under `tenants/` are git-ignored so your real ICICI
> documents are never committed. Keep only placeholders/samples in version control.
