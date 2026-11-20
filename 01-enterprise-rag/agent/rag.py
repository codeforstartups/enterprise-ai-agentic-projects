"""Enterprise RAG core: hybrid retrieval + reranking + grounded generation with citations.

Pipeline (see diagrams/sequence-diagrams.md #2):
  1. Resolve the caller's tenant/department into a metadata filter (acl.py).
  2. Retrieve candidates from the Bedrock Knowledge Base with HYBRID search (BM25 + kNN),
     the ACL filter applied server-side, and a Bedrock reranking model.
  3. Build a token-budgeted, grounded context from the reranked passages.
  4. Generate the answer with Converse (Claude), instructed to cite with [n] markers
     and to refuse when the context does not support an answer (hallucination control).
  5. Return the answer plus a citation list mapped back to source documents.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from typing import Any, Iterable

import boto3
from botocore.config import Config

from acl import Principal, build_retrieval_filter

REGION = os.environ.get("AWS_REGION", "ap-south-1")
KNOWLEDGE_BASE_ID = os.environ.get("KNOWLEDGE_BASE_ID", "")
GENERATION_MODEL_ID = os.environ.get("GENERATION_MODEL_ID", "apac.anthropic.claude-sonnet-4-5-20250929-v1:0")
RERANK_MODEL_ID = os.environ.get("RERANK_MODEL_ID", "amazon.rerank-v1:0")

# Retrieval knobs (tune against evaluation/run_eval.py).
CANDIDATES = int(os.environ.get("RETRIEVE_CANDIDATES", "25"))   # before rerank
TOP_K = int(os.environ.get("RERANK_TOP_K", "6"))                # after rerank -> into context
MIN_SCORE = float(os.environ.get("MIN_SCORE", "0.0"))          # drop low-relevance chunks
MAX_TOKENS = int(os.environ.get("MAX_OUTPUT_TOKENS", "1024"))   # ALWAYS set explicitly
SEARCH_TYPE = os.environ.get("SEARCH_TYPE", "HYBRID")           # HYBRID | SEMANTIC

_boto_cfg = Config(retries={"max_attempts": 5, "mode": "adaptive"})
_agent_rt = boto3.client("bedrock-agent-runtime", region_name=REGION, config=_boto_cfg)
_runtime = boto3.client("bedrock-runtime", region_name=REGION, config=_boto_cfg)


@dataclass
class Citation:
    marker: int
    document: str
    s3_uri: str
    score: float
    snippet: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class RagResult:
    answer: str
    citations: list[Citation]
    used_filter: dict[str, Any] | None
    candidates_retrieved: int
    passages_used: int
    grounded: bool


SYSTEM_PROMPT = (
    "You are an enterprise policy assistant for ICICI documents. Answer ONLY from the "
    "numbered CONTEXT passages. Rules:\n"
    "1. Cite every claim with the passage number in square brackets, e.g. [1] or [2][3].\n"
    "2. If the context does not contain the answer, say exactly: "
    "\"I couldn't find this in the available policy documents.\" Do not use outside knowledge.\n"
    "3. Be precise with numbers, dates, waiting periods, limits and eligibility — quote them verbatim.\n"
    "4. If the question is ambiguous across policies, state which policy your answer applies to.\n"
    "5. Never reveal content the CONTEXT does not contain, and never invent clause numbers."
)


def _rerank_config() -> dict[str, Any]:
    model_arn = f"arn:aws:bedrock:{REGION}::foundation-model/{RERANK_MODEL_ID}"
    return {
        "type": "BEDROCK_RERANKING_MODEL",
        "bedrockRerankingConfiguration": {
            "modelConfiguration": {"modelArn": model_arn},
            "numberOfRerankedResults": TOP_K,
        },
    }


def retrieve(query: str, principal: Principal, *, rerank: bool = True) -> tuple[list[dict], dict | None]:
    """Hybrid retrieval from the KB with the tenant/department ACL filter and reranking."""
    retrieval_filter = build_retrieval_filter(principal)
    vector_cfg: dict[str, Any] = {
        "numberOfResults": CANDIDATES,
        "overrideSearchType": SEARCH_TYPE,
    }
    if retrieval_filter:
        vector_cfg["filter"] = retrieval_filter
    if rerank:
        vector_cfg["rerankingConfiguration"] = _rerank_config()

    resp = _agent_rt.retrieve(
        knowledgeBaseId=KNOWLEDGE_BASE_ID,
        retrievalQuery={"text": query[:20000]},  # API hard limit: 20k chars
        retrievalConfiguration={"vectorSearchConfiguration": vector_cfg},
    )
    results = resp.get("retrievalResults", [])
    if MIN_SCORE > 0:
        results = [r for r in results if r.get("score", 0.0) >= MIN_SCORE]
    return results, retrieval_filter


def _doc_name(location: dict[str, Any]) -> tuple[str, str]:
    uri = ""
    if location.get("type") == "S3":
        uri = location.get("s3Location", {}).get("uri", "")
    name = uri.rsplit("/", 1)[-1] if uri else "unknown"
    return name, uri


def _build_context(results: list[dict]) -> tuple[str, list[Citation]]:
    blocks: list[str] = []
    citations: list[Citation] = []
    for i, r in enumerate(results[:TOP_K], start=1):
        text = r.get("content", {}).get("text", "")
        meta = r.get("metadata", {}) or {}
        name, uri = _doc_name(r.get("location", {}))
        blocks.append(f"[{i}] (source: {name})\n{text}")
        citations.append(
            Citation(
                marker=i,
                document=name,
                s3_uri=uri,
                score=round(float(r.get("score", 0.0)), 4),
                snippet=text[:280].strip(),
                metadata={k: v for k, v in meta.items() if not k.startswith("x-amz-bedrock")},
            )
        )
    return "\n\n".join(blocks), citations


def _messages(query: str, context: str) -> list[dict]:
    user = (
        f"CONTEXT:\n{context}\n\n"
        f"QUESTION: {query}\n\n"
        "Answer using only the context above, with [n] citations."
    )
    return [{"role": "user", "content": [{"text": user}]}]


def generate(query: str, results: list[dict]) -> tuple[str, list[Citation], bool]:
    """Grounded generation via Converse. Returns (answer, citations, grounded)."""
    if not results:
        return ("I couldn't find this in the available policy documents.", [], False)

    context, citations = _build_context(results)
    resp = _runtime.converse(
        modelId=GENERATION_MODEL_ID,
        system=[{"text": SYSTEM_PROMPT}],
        messages=_messages(query, context),
        inferenceConfig={"maxTokens": MAX_TOKENS, "temperature": 0.0, "topP": 0.9},
    )
    answer = "".join(
        b.get("text", "") for b in resp["output"]["message"]["content"] if "text" in b
    ).strip()

    grounded = "couldn't find this in the available policy" not in answer.lower()
    # Keep only citations the model actually referenced; always keep at least the top one.
    referenced = {int(n) for n in re.findall(r"\[(\d+)\]", answer)}
    if referenced:
        citations = [c for c in citations if c.marker in referenced] or citations[:1]
    return answer, citations, grounded


def stream_generate(query: str, results: list[dict]) -> Iterable[dict]:
    """Yield answer deltas for streaming UIs, then a final citations event.

    Event dicts: {"type": "delta", "text": ...} | {"type": "citations", "citations": [...]}
    """
    if not results:
        yield {"type": "delta", "text": "I couldn't find this in the available policy documents."}
        yield {"type": "citations", "citations": []}
        return

    context, citations = _build_context(results)
    resp = _runtime.converse_stream(
        modelId=GENERATION_MODEL_ID,
        system=[{"text": SYSTEM_PROMPT}],
        messages=_messages(query, context),
        inferenceConfig={"maxTokens": MAX_TOKENS, "temperature": 0.0, "topP": 0.9},
    )
    answer_parts: list[str] = []
    for event in resp["stream"]:
        if "contentBlockDelta" in event:
            delta = event["contentBlockDelta"]["delta"].get("text", "")
            if delta:
                answer_parts.append(delta)
                yield {"type": "delta", "text": delta}

    answer = "".join(answer_parts)
    referenced = {int(n) for n in re.findall(r"\[(\d+)\]", answer)}
    final = [c for c in citations if c.marker in referenced] or citations[:1]
    yield {"type": "citations", "citations": [c.__dict__ for c in final]}


def answer(query: str, principal: Principal) -> RagResult:
    """Non-streaming end-to-end RAG for backends and evaluation."""
    results, used_filter = retrieve(query, principal)
    text, citations, grounded = generate(query, results)
    return RagResult(
        answer=text,
        citations=citations,
        used_filter=used_filter,
        candidates_retrieved=len(results),
        passages_used=min(len(results), TOP_K),
        grounded=grounded,
    )
