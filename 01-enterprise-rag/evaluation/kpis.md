# KPIs — Enterprise RAG

Two layers are measured separately so you know **where** quality is lost: the retriever
(did the right chunks come back?) and the generator (did the answer use them faithfully?).

## Retrieval KPIs
| KPI | Definition | Target | Why it matters |
|-----|-----------|--------|----------------|
| **Recall@k** | Fraction of questions whose gold document appears in the top-k reranked passages | ≥ 0.90 | Ceiling on answer quality — the generator can't cite what wasn't retrieved |
| **MRR** | Mean reciprocal rank of the gold document after reranking | ≥ 0.80 | Rewards putting the right doc first; drives the reranker config |
| **Context precision** | Fraction of retrieved passages that are actually relevant | ≥ 0.60 | Noise wastes the token budget and invites hallucination |
| **Filter isolation** | % of queries where retrieved docs all satisfy the caller's tenant+audience filter | 100% | Multi-tenant / ACL correctness — a single leak is a failure |

## Generation KPIs
| KPI | Definition | Target | Why it matters |
|-----|-----------|--------|----------------|
| **Groundedness** | Answer claims supported by retrieved context (LLM-as-judge or n-gram overlap) | ≥ 0.95 | Hallucination control |
| **Citation accuracy** | Every `[n]` marker points to a passage that supports the sentence | ≥ 0.95 | Source attribution the user can trust |
| **Answer relevance** | Answer addresses the question asked | ≥ 0.90 | Usefulness |
| **Refusal correctness** | Correctly refuses when the answer is not in the KB (no fabrication) | ≥ 0.95 | Safe failure mode |

## Operational KPIs
| KPI | Definition | Target |
|-----|-----------|--------|
| **p50 / p95 latency** | End-to-end question→answer | p95 < 6 s |
| **Cost / query** | Embedding (0) + rerank + generation tokens | track + alert |
| **Ingestion success rate** | Documents indexed / scanned per sync | ≥ 0.98 |
| **Deflection rate** | Questions answered without human escalation | track |

## How KPIs map to tuning knobs
- Low **Recall@k** → raise `RETRIEVE_CANDIDATES`, switch `SEARCH_TYPE=HYBRID`, revisit chunking.
- Low **MRR / context precision** → the reranker is doing the work; raise `RERANK_TOP_K` carefully, or try a stronger `RERANK_MODEL_ID`.
- Low **groundedness / citation accuracy** → tighten the system prompt, lower temperature (already 0), reduce `RERANK_TOP_K` to cut noise.
- **Filter isolation < 100%** → bug in `agent/acl.py` or missing document metadata sidecars.

Run `python evaluation/run_eval.py` to compute retrieval + operational KPIs against
`eval_dataset.jsonl`. Groundedness/citation judging is stubbed as an LLM-as-judge hook
you can enable (`--judge`).
