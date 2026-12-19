"""The job harness: every Vani job runs as a small LangGraph graph.

    recall -> budget -> act -> verify -> remember -> END
                 |        ^   |
                 |        +---+  one retry when the agent itself crashed (not when it honestly failed)
                 +------------------> remember   (budget used up: no AI call at all)

recall    cache first: earlier jobs like this one from Pinecone ("jobs" namespace), behind a 10-minute
          in-process cache. Local app memory is recalled inside the agent per app, as before.
budget    the same daily/hourly money guard as the voice. Over it: the job ends without a model call.
act       the agent's own loop (GPT-6.3 Astra decides each step). Cached knowledge goes in as a hint only.
verify    an honest outcome: done / failed / stopped / blocked, from the answer and the failed actions.
remember  Firestore users/{uid}/jobs/{id} (every job), Pinecone "jobs" (jobs that went well), the diary.

Langfuse: one "vani-job" trace per job, a span per node (metadata: cache hits, outcome, cost, seconds), and
inside "act" the agent's existing per-step generations. Without langgraph installed, the same nodes run in
order as plain functions, so a job never fails because of the harness.
"""
from __future__ import annotations

import re
import time
import uuid
from typing import Any, TypedDict

try:
    from langfuse import observe, get_client
except Exception:  # Langfuse not installed: no tracing
    get_client = None

    def observe(*a, **k):
        return (lambda f: f) if not (a and callable(a[0])) else a[0]


class Job(TypedDict, total=False):
    id: str
    command: str
    hint: str
    cache_hits: int
    blocked: str
    answer: str
    error: str
    tries: int
    outcome: str
    started: float
    spent_before: float
    cost: float
    cached_tokens: int


def _span(**kw) -> None:
    """Add metadata to the current Langfuse span (quietly does nothing without Langfuse)."""
    if get_client is None:
        return
    try:
        get_client().update_current_span(**kw)
    except Exception:
        pass


def _spent() -> float:
    try:
        from . import usage
        return float(usage.spent())
    except Exception:
        return 0.0


# ---------------- nodes ----------------
@observe(name="recall")
def recall(s: Job) -> Job:
    hint, hits = "", 0
    try:
        from . import vector_memory
        jobs, from_cache = vector_memory.search_jobs(s["command"])
        if jobs:
            hits = len(jobs)
            hint = "[cached: similar earlier jobs and how they ended] " + " | ".join(
                f"'{j['task'][:120]}' -> {j['result'][:200]}" for j in jobs)
        _span(metadata={"hits": hits, "from_memory_cache": from_cache})
    except Exception as e:
        print(f"[harness] recall: {e}")
    return {"hint": hint, "cache_hits": hits}


@observe(name="budget")
def budget(s: Job) -> Job:
    try:
        from . import usage
        over = usage.blocked() or ""
    except Exception:
        over = ""
    _span(metadata={"blocked": bool(over)})
    if over:
        return {"blocked": over, "outcome": "blocked", "answer": f"I didn't start this job because {over}."}
    return {"blocked": ""}


def act_with(agent):
    @observe(name="act")
    def act(s: Job) -> Job:
        tries = s.get("tries", 0) + 1
        agent.cached_tokens = 0
        agent._harness_acted = True
        try:
            answer = agent.run(s["command"], hint=s.get("hint", ""))
            return {"answer": answer, "error": "", "tries": tries,
                    "cached_tokens": getattr(agent, "cached_tokens", 0)}
        except Exception as e:  # the loop itself crashed (network, a bug): worth one more go
            print(f"[harness] act crashed (try {tries}): {type(e).__name__}: {e}")
            return {"answer": f"I hit an error: {str(e)[:150]}", "error": f"{type(e).__name__}: {e}"[:300],
                    "tries": tries}
    return act


_FAILED = re.compile(r"\b(could ?n[o']t|couldn't|failed|unable|not able|did ?n[o']t work|can't|cannot)\b", re.I)


@observe(name="verify")
def verify(s: Job) -> Job:
    a = s.get("answer", "")
    if s.get("blocked"):
        outcome = "blocked"
    elif s.get("error"):
        outcome = "error"
    elif a.startswith("Stopped") or a.startswith("I stopped"):
        outcome = "stopped"
    elif _FAILED.search(a):
        outcome = "failed"
    else:
        outcome = "done"
    _span(metadata={"outcome": outcome})
    return {"outcome": outcome}


@observe(name="remember")
def remember(s: Job) -> Job:
    secs = round(time.time() - s.get("started", time.time()), 1)
    cost = round(max(0.0, _spent() - s.get("spent_before", 0.0)), 5)  # approximate when jobs overlap
    rec = {"command": s["command"][:500], "answer": s.get("answer", "")[:1000], "outcome": s.get("outcome", ""),
           "seconds": secs, "usd": cost, "cache_hits": s.get("cache_hits", 0),
           "cached_tokens": s.get("cached_tokens", 0), "when": time.strftime("%Y-%m-%d %H:%M:%S")}
    try:
        from . import cloud
        cloud.push_job(f"{time.strftime('%Y%m%d-%H%M%S')}-{s['id']}", rec)
    except Exception as e:
        print(f"[harness] firestore: {e}")
    if s.get("outcome") == "done":
        try:
            from . import vector_memory
            vector_memory.add_job(s["command"], s.get("answer", ""))
        except Exception as e:
            print(f"[harness] pinecone: {e}")
    _span(metadata=rec)
    print(f"[harness] job {s['id']}: {rec['outcome']} in {secs}s, ${cost}, cache hits {rec['cache_hits']}, "
          f"cached tokens {rec['cached_tokens']}")
    return {"cost": cost}


# ---------------- the graph ----------------
def _after_budget(s: Job) -> str:
    return "remember" if s.get("blocked") else "act"


def _after_act(s: Job) -> str:
    return "act" if s.get("error") and s.get("tries", 0) < 2 else "verify"


def build(agent):
    """The compiled LangGraph for one agent (None when langgraph isn't installed)."""
    try:
        from langgraph.graph import StateGraph, START, END
    except Exception as e:
        print(f"[harness] langgraph not available ({e}); running the nodes in order")
        return None
    g = StateGraph(Job)
    g.add_node("recall", recall)
    g.add_node("budget", budget)
    g.add_node("act", act_with(agent))
    g.add_node("verify", verify)
    g.add_node("remember", remember)
    g.add_edge(START, "recall")
    g.add_edge("recall", "budget")
    g.add_conditional_edges("budget", _after_budget, {"act": "act", "remember": "remember"})
    g.add_conditional_edges("act", _after_act, {"act": "act", "verify": "verify"})
    g.add_edge("remember", END)
    g.add_edge("verify", "remember")
    return g.compile()


def _plain(agent, s: Job) -> Job:
    """The same flow without langgraph."""
    for fn in (recall, budget):
        s.update(fn(s))
    if not s.get("blocked"):
        act = act_with(agent)
        while True:
            s.update(act(s))
            if _after_act(s) == "verify":
                break
        s.update(verify(s))
    s.update(remember(s))
    return s


# Bigger jobs: several steps, research, many items, or a long request. Everything else is a quick command.
_BIG = re.compile(r"\b(and then|then|after that|research|compare|summari[sz]e|every|each|all the|all of|"
                  r"edit|timeline|report|write (a|an|the)|draft|build|find .* and|collect|"
                  r"step by step|for each|one by one|background)\b", re.I)


def is_big(command: str) -> bool:
    """Only bigger jobs pay for the harness (Pinecone recall, verify, remember). Quick ones run at once."""
    first = command.split("\n(spoken:")[0]  # the English instruction, not the original words
    return len(first.split()) > 14 or bool(_BIG.search(first))


def _remember_quick(command: str, answer: str, started: float, spent_before: float) -> None:
    """A quick command still lands in Firestore, in the background, so it never slows the answer."""
    import threading
    s: Job = {"id": uuid.uuid4().hex[:8], "command": command, "answer": answer, "started": started,
              "spent_before": spent_before}
    s.update(verify(s))
    threading.Thread(target=remember, args=(s,), daemon=True, name="remember-quick").start()


def run(agent, command: str) -> str:
    """One job: quick commands go straight to the agent; bigger ones through the LangGraph graph."""
    if not is_big(command):
        started, before = time.time(), _spent()
        answer = agent.run(command)  # the agent loop still checks the budget before every AI call
        try:
            _remember_quick(command, answer, started, before)
        except Exception as e:
            print(f"[harness] quick remember: {e}")
        return answer
    return run_graph(agent, command)


@observe(name="vani-job")
def run_graph(agent, command: str) -> str:
    """Run one bigger job through the graph and return the spoken answer."""
    graph = getattr(agent, "_job_graph", "unset")
    if graph == "unset":
        graph = agent._job_graph = build(agent)
    s: Job = {"id": uuid.uuid4().hex[:8], "command": command, "tries": 0, "started": time.time(),
              "spent_before": _spent()}
    _span(input=command)
    agent._harness_acted = False
    try:
        out: dict[str, Any] = graph.invoke(s) if graph is not None else _plain(agent, s)
    except Exception as e:  # a harness bug must never lose the job (nor run it twice)
        print(f"[harness] graph failed ({type(e).__name__}: {e})")
        if agent._harness_acted and agent.history:
            return agent.history[-1]["content"]
        return agent.run(command)
    _span(output=out.get("answer", ""), metadata={"outcome": out.get("outcome"), "usd": out.get("cost"),
                                                    "cache_hits": out.get("cache_hits", 0)})
    return out.get("answer", "Done.")
