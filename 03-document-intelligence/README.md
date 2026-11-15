# Project 03 — Intelligent Document Ingestion & Retrieval

An event-driven document-processing platform for an insurer/financial enterprise: scanned invoices, contracts, claims, forms and evidence — processed asynchronously at scale and exposed via a retrieval API. Leans harder on **pipeline architecture** than Project 01.

## What this project teaches
- Event-driven vs synchronous processing; large-file handling
- OCR vs vision-language extraction; confidence scores + human review
- Idempotency & duplicate detection; retry / DLQ handling
- Document versioning, re-indexing, lineage; pipeline observability

## AWS service selection

| Stage | Service |
|-------|---------|
| Sources | S3 · APIs · Email (SES→S3) |
| Event-driven ingestion | EventBridge · SQS · DLQ |
| Document intelligence | Textract · Bedrock (VLM) · Comprehend |
| Human review | Amazon A2I (Augmented AI) |
| Orchestration | Step Functions |
| Metadata / versions / lineage | DynamoDB |
| Indexing | Bedrock embeddings + OpenSearch Serverless |
| Retrieval API | API Gateway + Lambda |

## Contents
- [`diagrams/c4-model.md`](diagrams/c4-model.md)
- [`diagrams/sequence-diagrams.md`](diagrams/sequence-diagrams.md)
- [`diagrams/solution-architecture.md`](diagrams/solution-architecture.md)
- [`infra/terraform/`](infra/terraform/)

See the root [README](../README.md) for rendering + deploy instructions.
