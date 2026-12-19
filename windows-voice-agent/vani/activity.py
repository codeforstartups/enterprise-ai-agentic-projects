"""A plain-English diary of what Vani did, for anyone to read (no technical detail).

    %LOCALAPPDATA%\\Vani\\activity.txt

    18 Dec  22:41  Vani woke up
    18 Dec  22:41  You asked: "open Gmail and search YouTube for Parker ink"
    18 Dec  22:41  Job 1 started: Open Gmail
    18 Dec  22:41  Job 2 started: Search YouTube for Parker pen ink
    18 Dec  22:41  Job 1 done (6 s): Gmail is open, 3 new emails.
    18 Dec  22:42  Vani said: "Gmail is open, you have 3 new emails."

Only what was said to Vani is written down; talk in the room is not.
"""
from __future__ import annotations

import os
import threading
import time
from pathlib import Path

PATH = Path(os.environ.get("LOCALAPPDATA", ".")) / "Vani" / "activity.txt"
_lock = threading.Lock()


def note(text: str) -> None:
    line = f"{time.strftime('%d %b  %H:%M')}  {' '.join(str(text).split())[:400]}"
    try:
        with _lock:
            PATH.parent.mkdir(parents=True, exist_ok=True)
            with open(PATH, "a", encoding="utf-8") as f:
                f.write(line + "\n")
    except OSError:
        pass
    try:
        from . import cloud
        cloud.note(' '.join(str(text).split())[:400])  # batched copy to Firebase (no-op when off)
    except Exception:
        pass


def open_in_notepad() -> None:
    if not PATH.exists():
        note("Activity log started")
    os.startfile(str(PATH))
