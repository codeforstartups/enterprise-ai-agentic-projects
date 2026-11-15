# Project 01 — Enterprise RAG Platform

A secure enterprise knowledge assistant that ingests PDFs, Word docs, policies and internal KBs and answers questions **with citations**, under **multi-tenant isolation**.

## What this project teaches
- Hybrid retrieval (keyword + semantic) with reranking
- Permission- and metadata-aware retrieval (tenant filters enforced server-side)
- Incremental ingestion, re-indexing, deletion & index sync
- Source attribution and hallucination control

## AWS service selection

| Layer | Service |
|-------|---------|
| Frontend | Next.js (Amplify Hosting / CloudFront + S3) |
| Auth | Amazon Cognito (OAuth2 / OIDC / JWT) |
| API | API Gateway (HTTP API) + Lambda |
| Upload | Amazon S3 |
| Events | EventBridge + SQS |
| Processing | Lambda / Step Functions |
| Extraction | Amazon Textract / Bedrock |
| Embeddings | Amazon Bedrock (Titan / Cohere embeddings) |
| Vector search | OpenSearch Serverless (vector) |
| Metadata | DynamoDB |
| Agent | Bedrock AgentCore Runtime |
| Model | Amazon Bedrock (Claude) |
| Observability | CloudWatch + AgentCore Observability |

## Contents
- [`diagrams/c4-model.md`](diagrams/c4-model.md) — C4 Context, Container, Component
- [`diagrams/sequence-diagrams.md`](diagrams/sequence-diagrams.md) — ingestion, query, deletion
- [`diagrams/solution-architecture.md`](diagrams/solution-architecture.md) — Pinpole AWS deployment view
- [`infra/terraform/`](infra/terraform/) — deployable stack (S3, OpenSearch Serverless, DynamoDB, SQS, EventBridge, Lambda, Cognito, IAM, KMS, CloudWatch)

See the root [README](../README.md) for how to render diagrams and run Terraform.
