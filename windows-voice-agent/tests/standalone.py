"""A brand-new browser for tests: its own empty profile and its own copy of Vani Bridge on its own port.

Your everyday Chrome (and its profiles, logins and tabs) is never touched, and the installed Vani can keep
running, because the test bridge uses a different port.
"""
from __future__ import annotations

import os, re, shutil, subprocess, time
from pathlib import Path

from vani.everyday_chrome import EverydayChrome

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "tests" / ".soak"  # gitignored

BROWSERS = {
    "chrome": r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    "edge": r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
}
PORTS = {"chrome": 47831, "edge": 47832}          # test bridges (your everyday Vani uses 47821)
DEBUG_PORTS = {"chrome": 9333, "edge": 9334}


def _install_extension(debug_port: int, ext: Path) -> None:
    """Chrome 137+ ignores --load-extension, so install the unpacked test bridge through DevTools
    (Extensions.loadUnpacked, allowed with --enable-unsafe-extension-debugging in a non-default profile)."""
    import json, urllib.request
    from websockets.sync.client import connect
    for _ in range(80):
        try:
            ver = json.load(urllib.request.urlopen(f"http://127.0.0.1:{debug_port}/json/version", timeout=1))
            break
        except Exception:
            time.sleep(0.25)
    else:
        raise RuntimeError("the test browser did not start")
    with connect(ver["webSocketDebuggerUrl"], max_size=None) as ws:
        ws.send(json.dumps({"id": 1, "method": "Extensions.loadUnpacked", "params": {"path": str(ext)}}))
        reply = json.loads(ws.recv(timeout=20))
    if "error" in reply:
        raise RuntimeError(f"could not install the test Vani Bridge: {reply['error']}")


def launch(kind: str = "chrome", fresh: bool = True) -> EverydayChrome:
    port = PORTS[kind]
    ext = WORK / f"ext-{kind}"
    profile = WORK / f"profile-{kind}"
    if ext.exists():
        shutil.rmtree(ext)
    shutil.copytree(ROOT / "chrome-extension", ext)
    js = ext / "background.js"
    js.write_text(re.sub(r"const PORT = \d+;", f"const PORT = {port};", js.read_text(encoding="utf-8")), encoding="utf-8")
    stop(kind)
    if fresh and profile.exists():
        shutil.rmtree(profile, ignore_errors=True)
    debug = DEBUG_PORTS[kind]
    args = [f"--user-data-dir={profile}", f"--remote-debugging-port={debug}", "--enable-unsafe-extension-debugging",
            "--no-first-run", "--no-default-browser-check", "--disable-search-engine-choice-screen",
            "--silent-debugger-extension-api", "--window-size=1500,950"]
    b = EverydayChrome(port)
    b.exe, b.launch_args = BROWSERS[kind], [f"--user-data-dir={profile}"]
    b.open_link()  # listen for the bridge before the browser starts
    subprocess.Popen([BROWSERS[kind], *args, "about:blank"])
    _install_extension(debug, ext)
    if not b.link.wait_for(lambda c: True, 45):
        raise RuntimeError(f"The test {kind} did not connect to the Vani Bridge copy on port {port}")
    b.start()
    return b


def relaunch(b: EverydayChrome, kind: str = "chrome") -> None:
    """The test browser hung or lost the bridge: restart only the browser; the bridge server stays up."""
    stop(kind)
    profile, ext = WORK / f"profile-{kind}", WORK / f"ext-{kind}"
    debug = DEBUG_PORTS[kind]
    subprocess.Popen([BROWSERS[kind], f"--user-data-dir={profile}", f"--remote-debugging-port={debug}",
                      "--enable-unsafe-extension-debugging", "--no-first-run", "--no-default-browser-check",
                      "--disable-search-engine-choice-screen", "--silent-debugger-extension-api",
                      "--window-size=1500,950", "about:blank"])
    _install_extension(debug, ext)
    if not b.link.wait_for(lambda c: True, 45):
        raise RuntimeError(f"The test {kind} did not reconnect")
    b._mine.clear()


def stop(kind: str) -> None:
    """Close only the test browser (found by its own profile folder), never your everyday one."""
    profile = str(WORK / f"profile-{kind}")
    exe = Path(BROWSERS[kind]).name
    ps = ("Get-CimInstance Win32_Process -Filter \"Name='%s'\" | Where-Object { $_.CommandLine -like '*%s*' } | "
          "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }") % (exe, profile)
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    time.sleep(1)
