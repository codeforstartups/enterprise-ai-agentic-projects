"""Vani's global app index in Pinecone: "what worked in which app", searchable by meaning.

Local app memory (app_memory.json) stays the fast first stop: an exact lookup by app name, no network.
Pinecone is for the fuzzy part: a new way of saying a task ("drop the clip on the timeline" ~ "put video in
editor"), or an app this PC hasn't used yet but another one has. Pinecone embeds the text itself
(llama-text-embed-v2, integrated), so there is no separate embedding model or key.

Index "vani-memory" (VANI_PINECONE_INDEX), serverless aws/us-east-1, cosine. One namespace per app
("app-filmora", "app-notepad", ...). A record: _id, text = "<app>: <task>", steps (joined), when. Typed text and
secrets are never stored (only element names and keys, like app memory). Off when PINECONE_API_KEY is unset
or VANI_PINECONE=off. Every call is short and failures only print once.
"""
from __future__ import annotations

import hashlib
import os
import re
import threading
import time

INDEX = os.environ.get("VANI_PINECONE_INDEX", "vani-memory")
MODEL = "llama-text-embed-v2"
_state = {"index": None, "off": ""}
_lock = threading.Lock()


def enabled() -> bool:
    return bool(os.environ.get("PINECONE_API_KEY")) and os.environ.get("VANI_PINECONE", "on").lower() != "off" \
        and not _state["off"]


def _off(why: str) -> None:
    if not _state["off"]:
        print(f"[pinecone] off: {why}")
    _state["off"] = why


def namespace(app: str) -> str:
    return "app-" + (re.sub(r"[^a-z0-9]+", "-", app.lower()).strip("-")[:60] or "unknown")


def index():
    """The index (created once, the first time, with Pinecone's own embedding model)."""
    with _lock:
        if _state["index"] is not None:
            return _state["index"]
        from pinecone import Pinecone
        pc = Pinecone(api_key=os.environ["PINECONE_API_KEY"])
        if not pc.has_index(INDEX):
            print(f"[pinecone] creating index {INDEX} ({MODEL})")
            pc.create_index_for_model(name=INDEX, cloud="aws", region="us-east-1",
                                      embed={"model": MODEL, "field_map": {"text": "text"}})
            for _ in range(60):
                if pc.describe_index(INDEX).status.get("ready"):
                    break
                time.sleep(1)
        _state["index"] = pc.Index(INDEX)
        return _state["index"]


def add(app: str, task: str, steps: list[str]) -> None:
    """Store one task that worked in an app (background)."""
    if not (enabled() and app and task and steps):
        return

    def go():
        try:
            rid = hashlib.sha1(f"{app}|{task}".lower().encode()).hexdigest()[:24]
            index().upsert_records(namespace=namespace(app), records=[{
                "_id": rid, "text": f"{app}: {task}"[:500], "app": app[:80],
                "steps": " -> ".join(steps)[:2000], "when": time.strftime("%Y-%m-%d")}])
        except Exception as e:
            _off(f"{type(e).__name__}: {str(e)[:160]}")
    threading.Thread(target=go, daemon=True, name="pinecone-add").start()


def backfill(memory: dict) -> int:
    """Put everything in local app memory into the index (same ids, so running it again changes nothing)."""
    if not enabled():
        return 0
    n = 0
    for app, items in memory.items():
        recs = [{"_id": hashlib.sha1(f"{app}|{i['task']}".lower().encode()).hexdigest()[:24],
                 "text": f"{app}: {i['task']}"[:500], "app": app[:80], "steps": " -> ".join(i["steps"])[:2000],
                 "when": i.get("when", "")} for i in items if i.get("task") and i.get("steps")]
        if recs:
            index().upsert_records(namespace=namespace(app), records=recs)
            n += len(recs)
    return n


def search(app: str, task: str, k: int = 2, min_score: float = 0.35) -> list[dict]:
    """Tasks in this app most like `task`: [{task, steps, score}]. [] when off, empty or slow."""
    if not (enabled() and app and task):
        return []
    try:
        r = index().search(namespace=namespace(app), query={"inputs": {"text": f"{app}: {task}"}, "top_k": k},
                           fields=["text", "steps"])
        out = []
        for h in r.result.hits:
            f = h.fields or {}
            if h.score_ >= min_score and f.get("steps"):
                out.append({"task": str(f.get("text", "")).split(": ", 1)[-1], "steps": f["steps"],
                            "score": round(h.score_, 3)})
        return out
    except Exception as e:
        _off(f"{type(e).__name__}: {str(e)[:160]}")
        return []


# ---- past jobs: one namespace "jobs" across all apps, so a known job starts with what worked last time ----
JOBS_NS = "jobs"
_search_cache: dict[str, tuple[float, list]] = {}  # query -> (time, hits): no repeat Pinecone call for 10 minutes
CACHE_SECONDS = 600


def add_job(command: str, answer: str) -> None:
    """A job that finished well: its request and how it ended (background). Same request = same record."""
    if not (enabled() and command and answer):
        return

    def go():
        try:
            rid = hashlib.sha1(command.lower().strip().encode()).hexdigest()[:24]
            index().upsert_records(namespace=JOBS_NS, records=[{
                "_id": rid, "text": command[:500], "result": answer[:1000], "when": time.strftime("%Y-%m-%d")}])
            _search_cache.clear()
        except Exception as e:
            _off(f"{type(e).__name__}: {str(e)[:160]}")
    threading.Thread(target=go, daemon=True, name="pinecone-job").start()


def search_jobs(command: str, k: int = 2, min_score: float = 0.5) -> tuple[list[dict], bool]:
    """Earlier jobs most like this one: ([{task, result, score}], from_cache)."""
    if not (enabled() and command):
        return [], False
    key = command.lower().strip()
    hit = _search_cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1], True
    try:
        r = index().search(namespace=JOBS_NS, query={"inputs": {"text": command}, "top_k": k},
                           fields=["text", "result"])
        out = [{"task": (h.fields or {}).get("text", ""), "result": (h.fields or {}).get("result", ""),
                "score": round(h.score_, 3)} for h in r.result.hits if h.score_ >= min_score]
    except Exception as e:
        if "not found" in str(e).lower() or "404" in str(e):  # the namespace doesn't exist until the first job
            out = []
        else:
            _off(f"{type(e).__name__}: {str(e)[:160]}")
            return [], False
    _search_cache[key] = (time.time(), out)
    return out, False
