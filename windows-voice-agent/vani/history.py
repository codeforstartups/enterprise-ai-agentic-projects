"""Your own browsing history, used to know which site you mean ("Claude Academy", "NIT Monk dashboard").

Chrome's history file is read on this PC only. For each command Vani picks the two or three sites from it that
match the words you said, and only those few go to the AI as a hint. Your full history never leaves the PC.
"""
from __future__ import annotations

import math, re, shutil, sqlite3, tempfile, threading, time
from pathlib import Path
from urllib.parse import urlsplit

from .chrome_profiles import USER_DATA

_STOP = {"the", "and", "open", "please", "can", "you", "for", "with", "from", "into", "that", "this", "tab", "tabs",
         "new", "page", "site", "website", "go", "to", "my", "me", "show", "all", "some", "then", "also", "could",
         "would", "will", "a", "an", "of", "on", "in", "at", "it", "is", "are", "be", "hey", "vani", "now", "just",
         "search", "find", "click", "close", "chrome", "browser", "window", "app", "there", "here", "what", "want"}


class History:
    def __init__(self, ttl: float = 600):
        self.ttl = ttl
        self._rows: dict[str, list[tuple[str, str, int]]] = {}
        self._loaded: dict[str, float] = {}
        self._lock = threading.Lock()

    def _load(self, profile_dir: str) -> list[tuple[str, str, int]]:
        with self._lock:
            if time.time() - self._loaded.get(profile_dir, 0) < self.ttl:
                return self._rows.get(profile_dir, [])
            src = USER_DATA / profile_dir / "History"
            rows: list[tuple[str, str, int]] = []
            if src.exists():
                tmp = Path(tempfile.gettempdir()) / f"vani_history_{profile_dir.replace(' ', '_')}"
                try:
                    shutil.copyfile(src, tmp)  # Chrome keeps the file locked: read a copy
                    con = sqlite3.connect(f"file:{tmp}?mode=ro", uri=True)
                    rows = con.execute(
                        "SELECT url, title, visit_count + typed_count * 3 FROM urls "
                        "WHERE url LIKE 'http%' AND hidden = 0 ORDER BY last_visit_time DESC LIMIT 20000").fetchall()
                    con.close()
                except Exception as e:
                    print(f"[history] could not read Chrome history: {e}")
                finally:
                    try:
                        tmp.unlink()
                    except OSError:
                        pass
            self._rows[profile_dir], self._loaded[profile_dir] = rows, time.time()
            return rows

    def matches(self, command: str, profile_dir: str = "Default", limit: int = 3) -> list[tuple[str, str]]:
        """(title, url) of the sites you visit that best fit the words in the command."""
        words = [w for w in re.findall(r"[a-z0-9]+", command.lower()) if len(w) >= 3 and w not in _STOP]
        if not words:
            return []
        best: dict[str, tuple[float, str, str]] = {}
        for url, title, visits in self._load(profile_dir):
            parts = urlsplit(url)
            host = parts.netloc.lower().removeprefix("www.")
            hay = f"{host} {parts.path.lower()} {(title or '').lower()}"
            hits = sum(1 for w in words if w in hay)
            if not hits:
                continue
            # all the words matching counts most; then how often you go there; a site's main pages beat deep links
            score = hits / len(words) * 10 + math.log1p(visits or 0) - parts.path.count("/") * 0.3
            key = host + parts.path.rstrip("/")
            if key not in best or score > best[key][0]:
                best[key] = (score, title or host, url)
        top = sorted(best.values(), key=lambda x: -x[0])
        return [(t, u) for s, t, u in top[:limit] if s >= 6]  # at least most of the words must match
