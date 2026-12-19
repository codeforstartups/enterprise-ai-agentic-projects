"""The user's Chrome profiles, read from Chrome's own Local State file."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

USER_DATA = Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "User Data"


@dataclass
class Profile:
    dir: str     # folder, e.g. "Profile 4" (what --profile-directory takes)
    name: str    # name shown in Chrome's profile menu
    email: str   # signed-in Google account, "" if none

    def label(self) -> str:
        return f"{self.name} ({self.email})" if self.email else self.name


def list_profiles() -> list[Profile]:
    try:
        data = json.loads((USER_DATA / "Local State").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    cache = data.get("profile", {}).get("info_cache", {})
    return [Profile(d, v.get("name", d), v.get("user_name", "")) for d, v in cache.items()]


def find_profiles(query: str) -> list[Profile]:
    """Best matches for what the user said: an email, part of one, or a profile name."""
    q = query.strip().lower()
    profiles = list_profiles()
    for test in (
        lambda p: p.email.lower() == q,
        lambda p: p.name.lower() == q or p.dir.lower() == q,
        lambda p: q and q in p.email.lower(),
        lambda p: q and q in p.name.lower(),
    ):
        hits = [p for p in profiles if test(p)]
        if hits:
            return hits
    # spoken names get misheard ("Lexlans" for lexlens): closest name or email word
    import difflib
    # a whole email said slightly wrong ("codeforstartup.certification" for codeforstartups.certifications)
    full = sorted(((difflib.SequenceMatcher(None, q.split("@")[0], p.email.lower().split("@")[0]).ratio(), i)
                   for i, p in enumerate(profiles) if p.email), reverse=True)
    if full and full[0][0] >= 0.85 and (len(full) == 1 or full[0][0] - full[1][0] > 0.05):
        return [profiles[full[0][1]]]
    words = {}
    for p in profiles:
        for w in {p.name.lower(), *p.email.lower().replace("@", " ").replace(".", " ").split(), p.name.lower().split(".")[0]}:
            if w:
                words.setdefault(w, []).append(p)
    close = difflib.get_close_matches(q.replace(" profile", "").strip(), list(words), n=1, cutoff=0.75)
    return words[close[0]] if close else []
