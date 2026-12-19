"""What worked before in each Windows app, so Vani doesn't have to explore the app again.

After a task in an app succeeds, its steps are kept by element NAME (not by number, numbers change):
"click Edit 'Prompt'", "keys ctrl+v", "type at cursor". The next time Vani opens or switches to that app,
the steps for the most similar earlier tasks come back with the app's state. Kept in
%LOCALAPPDATA%\\Vani\\app_memory.json, at most 8 tasks per app. Typed text itself is never stored.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

FILE = Path(os.environ.get("LOCALAPPDATA", ".")) / "Vani" / "app_memory.json"
_lock = threading.Lock()


def _load() -> dict:
    try:
        return json.loads(FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def app_key(window_title: str, process: str = "") -> str:
    """'PLAN.md - project - Visual Studio Code' -> 'visual studio code'; uses the app part of the title."""
    t = (process or window_title or "").lower()
    parts = re.split(r" [-—–] ", window_title.lower()) if window_title else []
    return (parts[-1] if parts else t).strip()[:60] or t[:60]


def save(app: str, task: str, steps: list[str]) -> None:
    if not app or not steps:
        return
    with _lock:
        data = _load()
        items = [i for i in data.get(app, []) if i.get("task") != task]
        items.append({"task": task[:200], "steps": steps[:25], "when": time.strftime("%Y-%m-%d")})
        data[app] = items[-8:]
        try:
            FILE.parent.mkdir(parents=True, exist_ok=True)
            FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass
    from . import cloud, vector_memory
    cloud.push_app(app, data[app])      # Firestore: the user's own copy (background; no-op when off)
    vector_memory.add(app, task, steps)  # Pinecone: the global app index, searchable by meaning (background)


def merge_from_cloud() -> int:
    """Start-up: add apps and tasks known in the cloud (another PC) to the local file. Returns tasks added."""
    from . import cloud
    remote = cloud.pull_apps()
    if not remote:
        return 0
    added = 0
    with _lock:
        data = _load()
        for app, items in remote.items():
            have = {i.get("task") for i in data.get(app, [])}
            new = [i for i in items if i.get("task") not in have]
            if new:
                data[app] = (data.get(app, []) + new)[-8:]
                added += len(new)
        if added:
            FILE.parent.mkdir(parents=True, exist_ok=True)
            FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return added


def recall(app: str, task: str, n: int = 2) -> str:
    """Local first (instant). Only when nothing local shares a word with the task, ask Pinecone by meaning."""
    items = _load().get(app, [])
    words = set(re.findall(r"\w{3,}", task.lower()))
    overlap = lambda i: len(words & set(re.findall(r"\w{3,}", i["task"].lower())))  # noqa: E731
    items = sorted(items, key=overlap, reverse=True)[:n]
    if items and overlap(items[0]) > 0:
        return "\n".join(f"(earlier in this app, for '{i['task'][:80]}', these steps worked: {' -> '.join(i['steps'])})"
                         for i in items)
    from . import vector_memory
    hits = vector_memory.search(app, task, k=n)
    if hits:
        return "\n".join(f"(a similar task in this app, '{h['task'][:80]}', worked with: {h['steps']})" for h in hits)
    return "\n".join(f"(earlier in this app, for '{i['task'][:80]}', these steps worked: {' -> '.join(i['steps'])})"
                     for i in items)
