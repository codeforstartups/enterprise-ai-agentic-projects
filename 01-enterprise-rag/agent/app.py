"""AgentCore Runtime entrypoint — AG-UI protocol (SSE) for the Next.js chat UI.

Container contract (AgentCore Runtime, AG-UI):
  GET  /ping         -> {"status": "Healthy"}
  POST /invocations  -> text/event-stream of AG-UI events
  Port 8080, ARM64.

Request body (from the frontend proxy or AgentCore):
  {
    "threadId": "...", "runId": "...",
    "messages": [{"role": "user", "content": "..."}],
    "context": {"tenant_id": "icici", "department": "hr", "roles": []}
  }

Authorization: in production AgentCore validates the inbound JWT via its authorizer and
the verified claims drive the principal. For local/dev the proxy passes `context`. We
prefer verified claims (X-Claims header, JSON) when present and only fall back to context.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

import rag
from acl import Principal, principal_from_claims

app = FastAPI(title="enterprise-rag-agent")


@app.get("/ping")
def ping() -> dict[str, str]:
    return {"status": "Healthy"}


def _sse(event_type: str, **data: Any) -> str:
    payload = {"type": event_type, **data}
    return f"data: {json.dumps(payload)}\n\n"


def _resolve_principal(body: dict[str, Any], request: Request) -> Principal:
    # 1) Verified claims injected by the authorizer (production).
    raw_claims = request.headers.get("x-claims")
    if raw_claims:
        try:
            return principal_from_claims(json.loads(raw_claims))
        except (ValueError, TypeError):
            pass
    # 2) Dev/proxy context.
    ctx = body.get("context") or {}
    return Principal(
        tenant_id=ctx.get("tenant_id", "icici"),
        department=(ctx.get("department") or "customer").lower(),
        roles=ctx.get("roles") or [],
        user_id=ctx.get("user_id", "dev-user"),
    )


def _latest_user_message(messages: list[dict[str, Any]]) -> str:
    for m in reversed(messages or []):
        if m.get("role") == "user":
            content = m.get("content")
            if isinstance(content, str):
                return content
            if isinstance(content, list):  # AG-UI content parts
                return " ".join(p.get("text", "") for p in content if isinstance(p, dict))
    return ""


@app.post("/invocations")
async def invocations(request: Request) -> StreamingResponse | JSONResponse:
    body = await request.json()
    principal = _resolve_principal(body, request)
    query = _latest_user_message(body.get("messages", []))
    thread_id = body.get("threadId") or str(uuid.uuid4())
    run_id = body.get("runId") or str(uuid.uuid4())

    if not query.strip():
        return JSONResponse({"error": "no user message"}, status_code=400)

    def event_stream():
        message_id = str(uuid.uuid4())
        t0 = time.time()
        yield _sse("RUN_STARTED", threadId=thread_id, runId=run_id)
        try:
            # Retrieve (+rerank) once, then stream grounded generation.
            results, used_filter = rag.retrieve(query, principal)
            yield _sse(
                "CUSTOM",
                name="retrieval",
                value={
                    "candidates": len(results),
                    "filter": used_filter,
                    "department": principal.department,
                    "search_type": rag.SEARCH_TYPE,
                    "reranked": True,
                },
            )
            yield _sse("TEXT_MESSAGE_START", messageId=message_id, role="assistant")
            citations: list[dict] = []
            for chunk in rag.stream_generate(query, results):
                if chunk["type"] == "delta":
                    yield _sse("TEXT_MESSAGE_CONTENT", messageId=message_id, delta=chunk["text"])
                elif chunk["type"] == "citations":
                    citations = chunk["citations"]
            yield _sse("TEXT_MESSAGE_END", messageId=message_id)
            yield _sse("CUSTOM", name="citations", value=citations)
            yield _sse(
                "CUSTOM",
                name="metrics",
                value={"latency_ms": int((time.time() - t0) * 1000), "passages_used": len(citations)},
            )
            yield _sse("RUN_FINISHED", threadId=thread_id, runId=run_id)
        except Exception as e:  # noqa: BLE001 - report failure as an AG-UI error event
            yield _sse("RUN_ERROR", message=str(e), code="AGENT_ERROR")

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
