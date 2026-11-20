# Project 01 — Enterprise RAG Platform (ICICI Policy Assistant)

A secure enterprise knowledge assistant that ingests PDFs, Word docs and policies and
answers questions **with citations**, under **multi-tenant + department isolation**.
Built on **Amazon Bedrock AgentCore** + a **Bedrock Knowledge Base** (customer-managed,
over OpenSearch Serverless) with explicit **chunking strategies** and **reranking**, and
a **Next.js** chat frontend (monochrome: light background, black & shades-of-black type).

Any user — HR, Engineering, Accounts, Legal, or an external customer — asks detailed
questions about the ICICI policy documents and gets a grounded, cited answer scoped to
what their role is allowed to see.

## What this project teaches
- Hybrid retrieval (keyword + semantic) with **Bedrock model reranking**
- Permission- and metadata-aware retrieval (tenant + department filters enforced server-side)
- Configurable enterprise **chunking** (FIXED / SEMANTIC / HIERARCHICAL) + FM-based parsing
- Incremental ingestion, re-indexing, deletion & index sync
- Source attribution and hallucination control
- Retrieval + generation **KPIs** and an evaluation harness

## Architecture at a glance

```
Next.js (B&W chat, personas, citations)
        │  POST /api/chat  (AG-UI events)
        ▼
AgentCore Runtime (AG-UI, ARM64)  ──►  acl.py  : JWT claims → tenant+department filter
        │                               rag.py  : Retrieve (HYBRID + filter + RERANK)
        │                                        → Converse (Claude, grounded) → citations
        ▼
Bedrock Knowledge Base  ──►  OpenSearch Serverless (vectors)   S3 (source PDFs + metadata)
        ▲                                                         ▲
        └──────────── ingestion (chunking + parsing) ────────────┘
```

Full diagrams: [`diagrams/c4-model.md`](diagrams/c4-model.md) ·
[`diagrams/solution-architecture.md`](diagrams/solution-architecture.md) ·
[`diagrams/sequence-diagrams.md`](diagrams/sequence-diagrams.md)

## Repository layout
| Path | What it is |
|------|-----------|
| [`infra/terraform/`](infra/terraform/) | Full stack: S3, KMS, DynamoDB, SQS, EventBridge, Cognito, OpenSearch Serverless, **Bedrock Knowledge Base + data source** (`knowledge-base.tf`), **AgentCore runtime role + ECR + deploy hook** (`agentcore.tf`) |
| [`agent/`](agent/) | AgentCore agent container — `acl.py` (ACL filter), `rag.py` (retrieve+rerank+generate+citations), `app.py` (AG-UI SSE), `Dockerfile` (ARM64) |
| [`documents/`](documents/) | Drop folder for your ICICI PDFs; folder path drives tenant/department/audience metadata |
| [`scripts/`](scripts/) | `upload_documents.py`, `sync_knowledge_base.py`, `delete_document.py`, `query_kb.py` |
| [`evaluation/`](evaluation/) | `kpis.md`, `eval_dataset.jsonl`, `run_eval.py` |
| [`frontend/`](frontend/) | Next.js chat UI (light B&W theme) |

## Key choices
- **Customer-managed Knowledge Base** (not fully-managed) so chunking + reranking are
  explicit, tunable, and reuse the OpenSearch Serverless collection already in the repo.
- **Chunking** defaults to `HIERARCHICAL` (best for structured policy docs); switch via
  `chunking_strategy` in `terraform.tfvars`. **Irreversible after data-source creation.**
- **Reranking** via a Bedrock reranking model inside `Retrieve` (`amazon.rerank-v1:0` by
  default — verify regional availability).
- **AgentCore Runtime** with the **AG-UI** protocol so answers stream into the chat.
- **Isolation**: every query is filtered by `tenant_id` + `audience` from the verified
  JWT — a customer can never retrieve internal HR/Engineering documents.

## End-to-end runbook

### 0. Prerequisites
AWS account with Bedrock model access enabled in your region (embedding, generation,
rerank, parsing models), Terraform ≥ 1.6, Python 3.12, Docker (buildx) for the agent,
Node 18+ for the frontend. `pip install opensearch-py boto3` for the index bootstrap.

### 1. Provision infrastructure
```bash
cd infra/terraform
cp terraform.tfvars.example terraform.tfvars   # set region, models, chunking_strategy
terraform init
terraform apply                                 # infra + KB + data source (deploy_agent=false)
terraform output agent_env                       # copy env values for the next steps
```

### 2. Add documents & ingest
```bash
# put PDFs under documents/tenants/icici/<department>/  (public/ = customer-facing)
cd ../../ && cp scripts/.env.example scripts/.env   # fill from `terraform output agent_env`
set -a; source scripts/.env; set +a
python scripts/upload_documents.py      # upload + generate metadata sidecars
python scripts/sync_knowledge_base.py   # ingest (chunk + embed + index) and wait
python scripts/query_kb.py "pre-existing disease waiting period?" --department customer
```

### 3. Deploy the agent
```bash
cd infra/terraform
terraform apply -var deploy_agent=true   # builds ARM64 image, pushes to ECR, registers runtime
# (needs Docker buildx + `pip install bedrock-agentcore-starter-toolkit`)
```

### 4. Run the frontend
```bash
cd frontend
npm install && cp .env.local.example .env.local   # set AGENT_ENDPOINT (or leave blank for mock)
npm run dev                                         # http://localhost:3000
```

### 5. Measure quality
```bash
python evaluation/run_eval.py            # Recall@k, MRR, filter isolation, refusal, latency
python evaluation/run_eval.py --judge    # + LLM-as-judge groundedness
```

## Status / verified
- `terraform validate` passes against AWS provider v6 (+ `null`).
- `frontend` builds with `next build` (Next 14.2.35).
- The agent and scripts run against live Bedrock — they need AWS credentials and an
  ingested KB, so they are **not** exercised in CI here.

## Service selection
| Layer | Service |
|-------|---------|
| Frontend | Next.js (CloudFront + S3 / Amplify Hosting) |
| Auth | Amazon Cognito (OAuth2 / OIDC / JWT) |
| Upload / source | Amazon S3 (KMS-encrypted, versioned) |
| Knowledge Base | Amazon Bedrock Knowledge Base (customer-managed) |
| Chunking / parsing | Bedrock KB chunking + FM-based advanced parsing |
| Embeddings | Amazon Bedrock (Titan Embed Text v2) |
| Vector + keyword | OpenSearch Serverless (VECTORSEARCH, HYBRID) |
| Reranking | Amazon Bedrock reranking model |
| Metadata / ACL | DynamoDB |
| Agent | Bedrock **AgentCore Runtime** (AG-UI) |
| Generation | Amazon Bedrock (Claude) |
| Observability | CloudWatch + AgentCore Observability |
