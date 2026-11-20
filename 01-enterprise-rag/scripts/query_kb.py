#!/usr/bin/env python3
"""Quick CLI to exercise the full RAG pipeline without the frontend.

  python scripts/query_kb.py "what is the pre-existing disease waiting period?" --department customer

Reuses agent/rag.py and agent/acl.py so retrieval, reranking, filtering and generation
match production exactly. Env: AWS_REGION, KNOWLEDGE_BASE_ID, GENERATION_MODEL_ID, RERANK_MODEL_ID
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "agent"))

import rag  # noqa: E402
from acl import Principal  # noqa: E402


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("question")
    p.add_argument("--tenant", default="icici")
    p.add_argument("--department", default="customer")
    p.add_argument("--roles", default="", help="comma-separated, e.g. kb-admin")
    args = p.parse_args()

    principal = Principal(
        tenant_id=args.tenant,
        department=args.department.lower(),
        roles=[r for r in args.roles.split(",") if r],
    )
    result = rag.answer(args.question, principal)

    print("\n=== ANSWER ===")
    print(result.answer)
    print("\n=== CITATIONS ===")
    for c in result.citations:
        print(f"  [{c.marker}] {c.document}  score={c.score}  {c.s3_uri}")
    print("\n=== DEBUG ===")
    print(f"  grounded={result.grounded}  candidates={result.candidates_retrieved}  "
          f"passages_used={result.passages_used}")
    print(f"  filter={result.used_filter}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
