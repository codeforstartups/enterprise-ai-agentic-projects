# AgentCore Agent — Enterprise RAG

AG-UI (SSE) agent that answers ICICI policy questions with citations under tenant +
department isolation. Deployed to **Amazon Bedrock AgentCore Runtime**.

## Pipeline
`acl.py` → metadata filter from JWT claims · `rag.py` → hybrid retrieve + Bedrock
rerank + grounded Converse generation + citation mapping · `app.py` → AG-UI SSE server.

```
question + principal
      │
      ▼  Retrieve (HYBRID, filter=tenant+department, rerank=BEDROCK_RERANKING_MODEL)
 candidates ──► reranked top-k ──► grounded context ──► Converse (Claude, temp=0)
      │                                                       │
      └────────────── citations [n] ◄─────────── answer with [n] markers
```

## Run locally
```bash
cd agent
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # fill from `terraform output agent_env`
set -a; source .env; set +a
python app.py                   # serves http://localhost:8080
```

Smoke test:
```bash
curl -N http://localhost:8080/invocations \
  -H 'content-type: application/json' \
  -d '{"messages":[{"role":"user","content":"What is the waiting period for pre-existing diseases?"}],
       "context":{"tenant_id":"icici","department":"customer"}}'
```

## Deploy to AgentCore
From `infra/terraform`, set `deploy_agent = true` and `terraform apply`, or run the hook
directly: `infra/terraform/scripts/deploy_agentcore.sh` (needs Docker buildx + the
`bedrock-agentcore-starter-toolkit` CLI). The runtime is registered with the AG-UI
protocol and the execution role from `agentcore.tf`.

## AG-UI events emitted
`RUN_STARTED` · `CUSTOM{name:"retrieval"}` · `TEXT_MESSAGE_START` ·
`TEXT_MESSAGE_CONTENT{delta}` · `TEXT_MESSAGE_END` · `CUSTOM{name:"citations"}` ·
`CUSTOM{name:"metrics"}` · `RUN_FINISHED` (or `RUN_ERROR`).
