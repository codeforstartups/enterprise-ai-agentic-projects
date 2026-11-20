# Frontend — ICICI Policy Assistant (Next.js)

Monochrome (light background, black & shades-of-black type) chat UI. Streams answers
from the AgentCore agent, shows the retrieval trace (department filter, hybrid search,
reranking) and per-answer **citations**. A persona selector (Customer / HR / Accounts /
Engineering / Knowledge Admin) drives department-scoped retrieval.

## Run
```bash
cd frontend
npm install
cp .env.local.example .env.local
npm run dev            # http://localhost:3000
```

- **Mock mode (default):** `AGENT_ENDPOINT` unset → the `/api/chat` route streams a canned
  grounded answer with citations. Zero AWS needed — develop the UI offline.
- **Live local agent:** run `agent/app.py` on :8080, set `AGENT_ENDPOINT=http://localhost:8080`.
- **Deployed AgentCore:** AgentCore Runtime is invoked via the `bedrock-agentcore`
  `InvokeAgentRuntime` API (SigV4), not a plain URL. Put a thin backend (or extend
  `app/api/chat/route.ts`) that signs the request and streams the AG-UI events through;
  point `AGENT_ENDPOINT` at that backend.

## How it works
`app/api/chat/route.ts` (server) proxies to the agent and converts AG-UI **SSE** into
newline-delimited JSON. `lib/agui.ts` reads that stream; `components/Chat.tsx` renders
deltas live and turns `[n]` markers into citation chips linked to the Sources list.

## Auth (production)
Wire Cognito (the user pool is in the Terraform) with NextAuth or Amplify Auth, pass the
id token to your backend, and let AgentCore's authorizer validate it. The agent derives
the principal from verified claims — the UI's persona selector is for demo only and must
not be the source of authorization in production.
