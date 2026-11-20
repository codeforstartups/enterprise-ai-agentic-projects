#!/usr/bin/env python3
"""Compute retrieval + operational KPIs against eval_dataset.jsonl.

Uses the production pipeline (agent/rag.py, agent/acl.py), so what you measure is what
ships. Reports Recall@k, MRR, context-precision proxy, filter isolation, refusal
correctness, and latency percentiles. Optionally enables an LLM-as-judge for
groundedness (--judge).

  python evaluation/run_eval.py
  python evaluation/run_eval.py --judge          # add groundedness via Claude
  python evaluation/run_eval.py --k 6

Env: AWS_REGION, KNOWLEDGE_BASE_ID, GENERATION_MODEL_ID, RERANK_MODEL_ID
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "agent"))

import rag  # noqa: E402
from acl import Principal  # noqa: E402

DATASET = Path(__file__).resolve().parent / "eval_dataset.jsonl"


def load() -> list[dict]:
    return [json.loads(line) for line in DATASET.read_text().splitlines() if line.strip()]


def doc_name(result: dict) -> str:
    loc = result.get("location", {})
    uri = loc.get("s3Location", {}).get("uri", "") if loc.get("type") == "S3" else ""
    return uri.rsplit("/", 1)[-1]


def rank_of_gold(results: list[dict], gold: str) -> int | None:
    for i, r in enumerate(results, start=1):
        if doc_name(r) == gold:
            return i
    return None


def satisfies_filter(results: list[dict], principal: Principal) -> bool:
    """All retrieved docs must belong to the caller's tenant and allowed audience."""
    for r in results:
        meta = r.get("metadata", {}) or {}
        if principal.tenant_id and meta.get("tenant_id") not in (None, principal.tenant_id):
            return False
        if principal.is_customer:
            aud = meta.get("audience", [])
            aud = aud if isinstance(aud, list) else [aud]
            if "public" not in aud:
                return False
    return True


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--k", type=int, default=rag.TOP_K)
    p.add_argument("--judge", action="store_true", help="LLM-as-judge groundedness")
    args = p.parse_args()

    rows = load()
    recall_hits = 0
    rr_sum = 0.0
    recall_total = 0
    isolation_ok = 0
    refusal_total = 0
    refusal_ok = 0
    latencies: list[float] = []
    grounded_scores: list[float] = []

    print(f"Evaluating {len(rows)} questions (k={args.k})...\n")
    for row in rows:
        principal = Principal(tenant_id="icici", department=row["department"])
        t0 = time.time()
        results, used_filter = rag.retrieve(row["question"], principal)
        reranked = results[: args.k]
        ans, citations, grounded = rag.generate(row["question"], results)
        latency = time.time() - t0
        latencies.append(latency)

        # Filter isolation
        if satisfies_filter(reranked, principal):
            isolation_ok += 1

        # Refusal correctness
        if row.get("should_refuse"):
            refusal_total += 1
            refused = not grounded or "couldn't find" in ans.lower()
            refusal_ok += int(refused)
            verdict = "REFUSED✓" if refused else "ANSWERED✗"
            print(f"[{row['id']}] expect-refuse  {verdict}  ({latency:.1f}s)")
            continue

        # Retrieval KPIs (only for answerable questions with a gold doc)
        gold = row.get("gold_document")
        if gold:
            recall_total += 1
            rank = rank_of_gold(reranked, gold)
            if rank:
                recall_hits += 1
                rr_sum += 1.0 / rank
            print(f"[{row['id']}] gold={gold:40s} rank={rank}  grounded={grounded}  ({latency:.1f}s)")

        if args.judge:
            grounded_scores.append(_judge(row["question"], ans, citations))

    n = len(rows)
    print("\n================ KPI SUMMARY ================")
    if recall_total:
        print(f"Recall@{args.k:<2d}        : {recall_hits/recall_total:.2f}  ({recall_hits}/{recall_total})")
        print(f"MRR              : {rr_sum/recall_total:.2f}")
    print(f"Filter isolation : {isolation_ok/n:.2f}  ({isolation_ok}/{n})  [target 1.00]")
    if refusal_total:
        print(f"Refusal accuracy : {refusal_ok/refusal_total:.2f}  ({refusal_ok}/{refusal_total})")
    print(f"Latency p50      : {statistics.median(latencies):.2f}s")
    if len(latencies) >= 2:
        print(f"Latency p95      : {sorted(latencies)[int(len(latencies)*0.95)-1]:.2f}s")
    if grounded_scores:
        print(f"Groundedness     : {statistics.mean(grounded_scores):.2f}  (LLM-judge)")
    print("=============================================")
    return 0


def _judge(question: str, answer: str, citations: list) -> float:
    """LLM-as-judge groundedness in [0,1] using Claude. Lazy import to avoid cost unless --judge."""
    import boto3

    rt = boto3.client("bedrock-runtime", region_name=rag.REGION)
    ctx = "\n".join(f"[{c.marker}] {c.snippet}" for c in citations)
    prompt = (
        "Score 0.0-1.0 how fully the ANSWER is supported by the CITED passages. "
        "Return only the number.\n\n"
        f"QUESTION: {question}\nANSWER: {answer}\nCITED:\n{ctx}"
    )
    resp = rt.converse(
        modelId=rag.GENERATION_MODEL_ID,
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": 8, "temperature": 0.0},
    )
    text = resp["output"]["message"]["content"][0]["text"].strip()
    try:
        return max(0.0, min(1.0, float(text.split()[0])))
    except (ValueError, IndexError):
        return 0.0


if __name__ == "__main__":
    raise SystemExit(main())
