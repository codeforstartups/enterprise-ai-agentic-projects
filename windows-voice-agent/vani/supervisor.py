"""Keeps Vani running the whole time Windows is up.

Windows starts `pythonw -m vani --supervise` at sign-in. It runs Vani and, if she ever stops
(a crash, a frozen library, Windows closing the microphone driver), starts her again within
seconds and writes why into the log. Only "Quit Vani" from the tray stops her for good.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

DIR = Path(os.environ.get("LOCALAPPDATA", ".")) / "Vani"
QUIT_FLAG = DIR / "quit.flag"


def mark_quit() -> None:
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        QUIT_FLAG.write_text(time.strftime("%Y-%m-%d %H:%M:%S"))
    except OSError:
        pass


def _log(msg: str) -> None:
    try:
        DIR.mkdir(parents=True, exist_ok=True)
        with open(DIR / "vani.log", "a", encoding="utf-8") as f:
            f.write(f"[supervisor {time.strftime('%H:%M:%S')}] {msg}\n")
    except OSError:
        pass


def main() -> int:
    import win32api
    import win32event
    import winerror
    lock = win32event.CreateMutex(None, False, "Local\\VaniSupervisor")  # noqa: F841 (held while running)
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        return 0
    QUIT_FLAG.unlink(missing_ok=True)
    python = Path(sys.executable)
    pythonw = python.with_name("pythonw.exe") if python.with_name("pythonw.exe").exists() else python
    quick_fails = 0
    while True:
        started = time.time()
        code = subprocess.call([str(pythonw), "-m", "vani"], cwd=str(Path(__file__).resolve().parent.parent),
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                               env={**os.environ, "VANI_SUPERVISED": "1"})
        ran = time.time() - started
        if QUIT_FLAG.exists():
            QUIT_FLAG.unlink(missing_ok=True)
            _log("Vani was quit from the tray; not restarting")
            return 0
        quick_fails = quick_fails + 1 if ran < 30 else 0
        wait = min(60, 3 * 2 ** min(quick_fails, 4)) if quick_fails else 3
        _log(f"Vani stopped (exit code {code} after {ran / 60:.1f} min); starting her again in {wait} s")
        time.sleep(wait)
