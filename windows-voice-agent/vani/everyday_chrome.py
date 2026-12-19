"""Control the user's everyday Chrome (their profile, logins and tabs) through the Vani Bridge extension.

Vani runs a WebSocket server on 127.0.0.1. The extension in chrome-extension/ connects to
it and relays commands; only that extension's origin is accepted, so a web page cannot
connect. Page reading and input use the Chrome DevTools Protocol through the extension,
so clicks and typing are real input.

Same methods as browser.Browser, so the agent works with either.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import os
import pathlib
import re
import subprocess
import threading
import time

import websockets

from .browser import _READ_JS, _SNAPSHOT_JS, READ_LIMIT, _to_url, find_chrome

EXTENSION_ID = "alikbddldjhebacepahamffibgafpkln"  # fixed by the "key" in chrome-extension/manifest.json
DEFAULT_PORT = 47821

INSTALL_HELP = (
    "Vani can't reach your Chrome. Install the Vani Bridge extension once: open chrome://extensions, "
    "turn on Developer mode, click 'Load unpacked' and choose the windows-voice-agent\\chrome-extension folder."
)

_KEYS = {  # key name -> (key, code, windows virtual key code, text)
    "enter": ("Enter", "Enter", 13, "\r"), "escape": ("Escape", "Escape", 27, ""), "tab": ("Tab", "Tab", 9, ""),
    "backspace": ("Backspace", "Backspace", 8, ""), "delete": ("Delete", "Delete", 46, ""),
    "arrowdown": ("ArrowDown", "ArrowDown", 40, ""), "arrowup": ("ArrowUp", "ArrowUp", 38, ""),
    "arrowleft": ("ArrowLeft", "ArrowLeft", 37, ""), "arrowright": ("ArrowRight", "ArrowRight", 39, ""),
    "pagedown": ("PageDown", "PageDown", 34, ""), "pageup": ("PageUp", "PageUp", 33, ""),
    "home": ("Home", "Home", 36, ""), "end": ("End", "End", 35, ""), "space": (" ", "Space", 32, " "),
}
_MODS = {"alt": 1, "control": 2, "ctrl": 2, "meta": 4, "shift": 8}


class _Conn:
    def __init__(self, ws):
        self.ws = ws
        self.email = ""
        self.profile_id = ""
        self.focused_at = 0.0

    @property
    def key(self) -> str:
        return self.email or self.profile_id


class _Link:
    """WebSocket server on its own asyncio thread. One connection per Chrome profile
    (the extension is installed per profile); call() is a blocking request/response
    to the chosen profile."""

    def __init__(self, port: int):
        self.port = port
        self.loop = asyncio.new_event_loop()
        self.conns: list[_Conn] = []
        self.changed = threading.Condition()
        self.pending: dict[int, asyncio.Future] = {}
        self.ids = itertools.count(1)
        self._started = threading.Event()
        self._error: Exception | None = None
        threading.Thread(target=self._run, daemon=True, name="vani-bridge").start()
        self._started.wait(10)
        if self._error:
            raise self._error

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._serve())
        except Exception as e:  # e.g. port already in use
            self._error = e
            self._started.set()

    async def _serve(self) -> None:
        async with websockets.serve(self._handler, "127.0.0.1", self.port,
                                    origins=[f"chrome-extension://{EXTENSION_ID}"], max_size=16 * 2**20):
            self._started.set()
            await asyncio.Future()

    def _notify(self) -> None:
        with self.changed:
            self.changed.notify_all()

    async def _handler(self, ws) -> None:
        conn = _Conn(ws)
        try:
            async for raw in ws:
                msg = json.loads(raw)
                kind = msg.get("type")
                if kind == "ping":
                    continue
                if kind == "hello":
                    conn.email, conn.profile_id = msg.get("email", ""), msg.get("profileId", "")
                    conn.focused_at = time.time() if msg.get("focused") else 0.0
                    self.conns = [c for c in self.conns if c.key != conn.key] + [conn]
                    self._notify()
                    continue
                if kind == "focus":
                    if msg.get("focused"):
                        conn.focused_at = time.time()
                    continue
                fut = self.pending.pop(msg.get("id"), None)
                if fut and not fut.done():
                    if msg.get("ok"):
                        fut.set_result(msg.get("result"))
                    else:
                        fut.set_exception(RuntimeError(msg.get("error", "Chrome error")))
        except websockets.ConnectionClosed:
            pass
        finally:
            self.conns = [c for c in self.conns if c is not conn]
            self._notify()

    def wait_for(self, pred, timeout: float) -> _Conn | None:
        end = time.time() + timeout
        with self.changed:
            while True:
                hit = next((c for c in self.conns if pred(c)), None)
                if hit or time.time() >= end:
                    return hit
                self.changed.wait(max(0.05, end - time.time()))

    async def _send(self, conn: _Conn, payload: dict):
        fut = self.loop.create_future()
        self.pending[payload["id"]] = fut
        await conn.ws.send(json.dumps(payload))
        return await fut

    def call(self, conn: _Conn, op: str, timeout: float = 30, **kw):
        payload = {"id": next(self.ids), "op": op, **kw}
        return asyncio.run_coroutine_threadsafe(self._send(conn, payload), self.loop).result(timeout)


SKILLS_DIR = pathlib.Path(__file__).with_name("page_skills")
LEARNED_DIR = pathlib.Path(os.environ.get("VANI_SKILLS_DIR") or pathlib.Path(os.environ.get("LOCALAPPDATA", ".")) / "Vani" / "skills")


PAGES_DIR = pathlib.Path(os.environ.get("LOCALAPPDATA", ".")) / "Vani" / "pages"
_pages_server = None


def pages_url(path: pathlib.Path) -> str:
    """A web address for a page Vani made. Chrome won't show file:// pages opened by an extension, so Vani serves
    its own pages folder (only that folder, only to this PC) on 127.0.0.1."""
    global _pages_server
    import functools
    import http.server
    if _pages_server is None:
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def list_directory(self, path):
                self.send_error(404)
                return None
        handler = functools.partial(Quiet, directory=str(PAGES_DIR))
        for port in (47823, 0):
            try:
                _pages_server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
                break
            except OSError:
                continue
        threading.Thread(target=_pages_server.serve_forever, daemon=True, name="vani-pages").start()
    from urllib.parse import quote
    return f"http://127.0.0.1:{_pages_server.server_address[1]}/{quote(path.name)}"


def _skill_files() -> list[pathlib.Path]:
    return [*SKILLS_DIR.glob("*.js"), *(LEARNED_DIR.glob("*.js") if LEARNED_DIR.exists() else [])]


def save_learned_skill(host: str, goal: str, code: str) -> str:
    """Keep a page program that reached its goal, so the next time on this site it starts instantly."""
    import re as _re
    LEARNED_DIR.mkdir(parents=True, exist_ok=True)
    name = _re.sub(r"[^a-z0-9]+", "-", f"{host} {goal}".lower()).strip("-")[:60]
    goal = " ".join(goal.split())[:200]
    script = f"(() => {{ try {{ const r = (() => {{\n{code}\n}})(); return JSON.stringify(r === undefined ? 'ok' : r).slice(0, 3000); }} catch (e) {{ return 'ERROR: ' + e; }} }})()"
    (LEARNED_DIR / f"{name}.js").write_text(f"// match: {host}\n// goal: {goal}\n{script}", encoding="utf-8")
    return name


def _skill_meta() -> dict[str, list[str]]:
    """Page programs: shipped ones (page_skills/) and ones Vani learned (LOCALAPPDATA/Vani/skills),
    first line `// match: host-or-word|...`."""
    out = {}
    for f in _skill_files():
        first = f.read_text(encoding="utf-8").splitlines()[0]
        m = re.match(r"//\s*match:\s*(.+)", first)
        out[f.stem] = [w.strip().lower() for w in m.group(1).split("|")] if m else [f.stem.lower()]
    return out


def page_skills_for(url: str) -> list[str]:
    u = (url or "").lower()
    return [name for name, words in _skill_meta().items() if any(w and w in u for w in words)]


def page_skill_code(name: str) -> str:
    stem = pathlib.Path(name).stem
    f = next((f for f in _skill_files() if f.stem == stem), None)
    return f.read_text(encoding="utf-8") if f else ""


def _host(url: str) -> str:
    from urllib.parse import urlparse
    h = urlparse(url).hostname or ""
    return h[4:] if h.startswith("www.") else h


# window title endings of the browsers Vani can drive (Edge's title has an invisible space)
BROWSER_TITLES = ("Google Chrome", "Microsoft\u200b Edge", "Microsoft Edge")


def _raise_chrome_window(tab_title: str) -> None:
    """Put the Chrome window Vani is working in in front of whatever app you are using.

    The window is found by its tab title; while a page is still loading the title may not match
    yet, so it retries briefly and then falls back to the top-most Chrome window (the one the
    bridge just focused). Windows only lets the active app change the front window: a quick Alt
    tap plus attaching to the front window's input thread lifts that lock.
    """
    try:
        import win32api
        import win32con
        import win32gui
        import win32process

        def chrome_windows():
            found = []

            def each(hwnd, _):
                if win32gui.IsWindowVisible(hwnd) and win32gui.GetClassName(hwnd) == "Chrome_WidgetWin_1":
                    t = win32gui.GetWindowText(hwnd)
                    if t and t.endswith(BROWSER_TITLES):
                        found.append((hwnd, t))
            win32gui.EnumWindows(each, None)  # top-most first
            return found

        fg = win32gui.GetForegroundWindow()
        if fg and win32gui.GetClassName(fg) == "Chrome_WidgetWin_1" and \
                win32gui.GetWindowText(fg).endswith(BROWSER_TITLES):
            return  # the browser is already in front
        hwnd = None
        for _ in range(8):
            found = chrome_windows()
            hwnd = next((h for h, t in found if tab_title and t.startswith(tab_title[:40])), None)
            if hwnd or not found:
                break
            time.sleep(0.2)
        if hwnd is None:
            found = chrome_windows()
            if not found:
                return
            hwnd = found[0][0]
        if win32gui.GetForegroundWindow() == hwnd:
            return
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        fg = win32gui.GetForegroundWindow()
        me = win32api.GetCurrentThreadId()
        fg_thread = win32process.GetWindowThreadProcessId(fg)[0] if fg else 0
        attached = False
        try:
            if fg_thread and fg_thread != me:
                try:
                    win32process.AttachThreadInput(me, fg_thread, True)
                    attached = True
                except Exception:
                    pass  # not allowed for some windows; the Alt tap below still works
            win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
            win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
            win32gui.BringWindowToTop(hwnd)
            try:
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                pass  # Windows' focus lock said no; the fallbacks below still get it in front
        finally:
            if attached:
                win32process.AttachThreadInput(me, fg_thread, False)
        if win32gui.GetForegroundWindow() == hwnd:
            return
        # Fallback 1: pin Chrome on top for a moment, which Windows always allows, so it is at
        # least visible above the other app even if it cannot take the keyboard focus.
        flags = win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_SHOWWINDOW
        win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST, 0, 0, 0, 0, flags)
        win32gui.SetWindowPos(hwnd, win32con.HWND_NOTOPMOST, 0, 0, 0, 0, flags)
        # Fallback 2: a window restored from minimised is given the focus by Windows itself.
        placement = win32gui.GetWindowPlacement(hwnd)
        was_max = placement[1] == win32con.SW_SHOWMAXIMIZED
        win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
        win32gui.ShowWindow(hwnd, win32con.SW_SHOWMAXIMIZED if was_max else win32con.SW_RESTORE)
        try:
            win32gui.SetForegroundWindow(hwnd)
        except Exception:
            pass
        if win32gui.GetForegroundWindow() != hwnd:
            print("[chrome] Chrome is on top but Windows kept the keyboard focus on the other app")
    except Exception as e:
        print(f"[chrome] could not bring the window to the front: {e}")


def _chrome_running() -> bool:
    out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq chrome.exe", "/NH"], capture_output=True, text=True,
                         creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    return "chrome.exe" in out.lower()


class EverydayChrome:
    def __init__(self, port: int = DEFAULT_PORT, profile: str = ""):
        self.port = port
        self.link: _Link | None = None
        self._mine: set = set()    # tabs Vani opened (it may reuse these; your own tabs are never replaced)
        self.wanted = profile      # profile from .env or "use my X profile"; "" = the Chrome you're looking at
        self.pinned: str = ""      # connection key of the chosen profile
        self.exe: str = ""         # browser program; "" = the installed Google Chrome (tests use a standalone one)
        self.launch_args: list[str] = []  # extra arguments for every launch (tests: their own profile folder)

    def _exe(self) -> str:
        return self.exe or str(find_chrome())

    # ---------- lifecycle ----------
    def start(self) -> None:
        if self.link is None:
            self.link = _Link(self.port)
        if self.wanted and not self.pinned:
            msg = self.use_profile(self.wanted)
            if not self.pinned:
                raise ConnectionError(msg)
            return
        if self.link.wait_for(lambda c: True, 3):
            return
        # Chrome is closed, or runs in the background with no window: open a window (your own Chrome, last used
        # profile). If Chrome is already running this just adds a window, which also wakes the Vani Bridge.
        print("[chrome] not answering: opening Chrome")
        subprocess.Popen([self._exe(), *self.launch_args, "--silent-debugger-extension-api"])
        if not self.link.wait_for(lambda c: True, 25):
            raise ConnectionError("Chrome opened but the Vani Bridge did not answer. " + INSTALL_HELP)

    def open_link(self) -> None:
        """Start listening for the Chrome extension right away, so it is connected before the first command."""
        if self.link is None:
            self.link = _Link(self.port)

    def close(self) -> None:
        pass  # your Chrome stays open; the bridge keeps listening for the next command

    def _conn(self) -> _Conn:
        if self.link is None:
            self.start()
        conns = self.link.conns
        if self.pinned:
            c = next((c for c in conns if c.key == self.pinned), None)
            if c:
                return c
            if self.wanted:  # chosen profile's window was closed: reopen it
                self.pinned = ""
                self.start()
                return self._conn()
        if not conns:
            self.start()
            conns = self.link.conns
        return max(conns, key=lambda c: c.focused_at)  # the Chrome window you used last

    # ---------- several agents at once: each works in its own tab ----------
    # Every agent runs on its own thread. The tab it works in is kept per thread, and every tab
    # command (page reads, clicks, typing, navigation) goes to that tab, not to whichever tab is in front.
    _TAB_OPS = ("cdp", "navigate", "tab_info", "back")

    @property
    def _tl(self) -> threading.local:
        tl = self.__dict__.get("_tl_store")
        if tl is None:
            tl = self.__dict__["_tl_store"] = threading.local()
        return tl

    @property
    def _labels(self) -> dict:
        if not hasattr(self._tl, "labels"):
            self._tl.labels = {}
        return self._tl.labels

    @_labels.setter
    def _labels(self, value: dict) -> None:
        self._tl.labels = value

    def _owners(self) -> dict:
        return self.__dict__.setdefault("_owners_store", {})

    def begin_task(self) -> None:
        """A new agent starts on this thread: it starts from the tab in front, until it opens its own."""
        self._tl.tab = None

    def end_task(self) -> None:
        me = threading.get_ident()
        for t, o in list(self._owners().items()):
            if o == me:
                self._owners().pop(t, None)
        self._tl.tab = None

    def _claim(self, tab_id) -> None:
        if tab_id:
            self._tl.tab = tab_id
            self._owners()[tab_id] = threading.get_ident()

    def tab_in_use(self, tab_id) -> bool:
        """Another running agent is working in this tab."""
        o = self._owners().get(tab_id)
        return o is not None and o != threading.get_ident()

    def _call(self, op: str, **kw):
        tab = getattr(self._tl, "tab", None)
        if tab and op in self._TAB_OPS and "tabId" not in kw:
            kw["tabId"] = tab
        try:
            r = self._call_raw(op, **kw)
        except RuntimeError as e:
            if not (tab and kw.get("tabId") == tab and re.search(r"no tab with id", str(e), re.I)):
                raise
            self.end_task()  # this agent's tab was closed: carry on in the tab in front
            kw.pop("tabId")
            r = self._call_raw(op, **kw)
        if op == "tabs" and isinstance(r, dict) and tab and any(t.get("id") == tab for t in r.get("tabs", [])):
            r = {**r, "active": tab}  # "the current tab" means this agent's tab
        if op in ("new_tab", "new_window", "navigate") and isinstance(r, dict) and kw.get("active", True) is not False:
            self._claim(r.get("tabId"))
        elif op == "activate":
            self._claim(kw.get("tabId"))
        return r

    def _call_raw(self, op: str, **kw):
        if not self.link:
            self.start()
        try:
            return self.link.call(self._conn(), op, **kw)
        except RuntimeError as e:
            if "Unknown command" in str(e) and op not in ("reload", "new_tab"):
                # Chrome still runs an older Vani Bridge: update it ourselves, then do the job
                self._upgrade_bridge()
                return self.link.call(self._conn(), op, **kw)
            if "No Chrome tab" not in str(e):
                raise
            # Chrome is running in the background with no window: open one and carry on
            from .chrome_profiles import list_profiles
            conn = self._conn()
            prof = next((p for p in list_profiles() if conn and p.email and p.email == conn.email), None)
            args = [self._exe(), *self.launch_args, "--silent-debugger-extension-api"]
            if prof:
                args.append(f"--profile-directory={prof.dir}")
            subprocess.Popen(args)
            for _ in range(20):
                time.sleep(0.5)
                try:
                    return self.link.call(self._conn(), op, **kw)
                except RuntimeError as e2:
                    if "No Chrome tab" not in str(e2):
                        raise
            raise

    def _profile_args(self) -> list[str]:
        from .chrome_profiles import list_profiles
        conn = self._conn() if self.link and self.link.conns else None
        prof = next((p for p in list_profiles() if conn and p.email and p.email == conn.email), None)
        return [f"--profile-directory={prof.dir}"] if prof else []

    def history_hints(self, command: str) -> list[tuple[str, str]]:
        """Sites from your own Chrome history that fit the command (read on this PC; only matches are used)."""
        from .chrome_profiles import list_profiles
        from .history import History
        if not hasattr(self, "_history"):
            self._history = History()
        conn = self._conn() if self.link and self.link.conns else None
        prof = next((p for p in list_profiles() if conn and p.email and p.email == conn.email), None)
        if prof is None or self.exe:  # unknown profile, or a standalone test browser: no history to use
            return []
        return self._history.matches(command, prof.dir)

    def _upgrade_bridge(self) -> None:
        """Load the newest Vani Bridge into Chrome without the user doing anything.

        Newer bridges reload themselves. An older one can't, so Chrome is restarted with chrome://restart,
        which reopens every window and tab the user had.
        """
        print("[chrome] the Vani Bridge in Chrome is out of date; updating it")
        try:
            self.link.call(self._conn(), "reload")
        except Exception:
            try:
                self.link.call(self._conn(), "new_tab", url="chrome://restart")
            except Exception as e:
                print(f"[chrome] could not restart Chrome: {e}")
        time.sleep(3)
        for _ in range(40):  # wait for Chrome (and the bridge) to come back
            try:
                if self.link.conns:
                    self.link.call(self._conn(), "tabs")
                    return
            except Exception:
                pass
            time.sleep(0.5)
        raise RuntimeError("Chrome did not come back after updating the Vani Bridge")

    # ---------- profiles ----------
    def profiles_text(self) -> str:
        from .chrome_profiles import list_profiles
        live = {c.email for c in (self.link.conns if self.link else [])}
        current = self._conn().email if self.link and self.link.conns else ""
        rows = []
        for p in list_profiles():
            tag = " (current)" if p.email and p.email == current else (" (Vani connected)" if p.email in live and p.email else "")
            rows.append(f"- {p.label()}{tag}")
        return "Chrome profiles:\n" + "\n".join(rows)

    def use_profile(self, query: str) -> str:
        """Switch to a Chrome profile by email or name; opens its window if needed."""
        from .chrome_profiles import find_profiles
        if self.link is None:
            self.link = _Link(self.port)
        hits = find_profiles(query)
        if not hits:
            return f"No Chrome profile matches '{query}'. " + self.profiles_text()
        if len(hits) > 1 and len({h.email for h in hits}) > 1:
            return f"Several profiles match '{query}': " + "; ".join(h.label() for h in hits) + ". Say the email."
        prof = hits[0]
        self.wanted = prof.email or prof.name
        conn = next((c for c in self.link.conns if prof.email and c.email == prof.email), None)
        if conn is None:
            subprocess.Popen([self._exe(), *self.launch_args, f"--profile-directory={prof.dir}", "--silent-debugger-extension-api"])
            conn = self.link.wait_for(lambda c: prof.email and c.email == prof.email, 20)
            if conn is None and not prof.email:  # profile with no Google account: take the window that just connected
                before = time.time()
                conn = self.link.wait_for(lambda c: not c.email and c.focused_at >= before - 25, 1)
        if conn is None:
            return (f"Opened Chrome profile {prof.label()}, but Vani Bridge isn't installed in it yet. "
                    "In that window open chrome://extensions, turn on Developer mode, click Load unpacked and choose "
                    "windows-voice-agent\\chrome-extension.")
        self.pinned = conn.key
        try:
            self.link.call(conn, "focus")
        except Exception:
            pass
        return f"Now using Chrome profile {prof.label()}."

    def _cdp(self, method: str, params: dict | None = None, tab_id: int | None = None):
        return self._call("cdp", method=method, params=params or {}, **({"tabId": tab_id} if tab_id else {}))

    def run_js(self, code: str) -> str:
        """Run a small JavaScript program inside the page (Vani's fast path: decide once, then act at page speed).

        The program may read the page (DOM, canvas pixels, local storage) and act on it (clicks, keys, typing).
        It may not send data anywhere, change the address, read cookies or submit forms; such code is refused.
        A long-running program must loop with setTimeout/setInterval, store its progress in window.__vani, and
        stop when window.__vaniStop is true.
        """
        import re as _re
        banned = _re.search(r"\b(fetch|XMLHttpRequest|sendBeacon|WebSocket|EventSource|importScripts|eval|Function)\s*\(|"
                            r"document\.cookie|location\s*(\.href)?\s*=|location\.(assign|replace)|window\.open|"
                            r"\.submit\s*\(|navigator\.credentials|indexedDB\.deleteDatabase|localStorage\.clear", code)
        if banned:
            return (f"Refused: the program uses '{banned.group(0)}'. Programs may only read and act on this page; "
                    "rewrite it without that. To put collected data on a new page, store it in window.__vani.result "
                    "(array of row objects) and then call page_from_program; to open links use open_links.")
        self._front()
        wrapped = ("(() => { window.__vaniStop = false; try { const r = (() => {\n" + code + "\n})();"
                   " return JSON.stringify(r === undefined ? 'ok' : r).slice(0, 3000); }"
                   " catch (e) { return 'ERROR: ' + e; } })()")
        try:
            return str(self._eval(wrapped, retries=1, timeout_ms=4000))
        except Exception as e:
            return f"FAILED: {e}"

    def program_status(self) -> str:
        try:
            return str(self._eval("JSON.stringify(window.__vani === undefined ? 'no program running' : window.__vani).slice(0, 2000)"))
        except Exception as e:
            return f"FAILED: {e}"

    def stop_program(self) -> str:
        self._watch_id = getattr(self, "_watch_id", 0) + 1
        try:
            self._eval("window.__vaniStop = true; 'stopped'")
            return "Stopped the page program."
        except Exception as e:
            return f"FAILED: {e}"

    def _eval(self, expression: str, retries: int = 4, timeout_ms: int = 0):
        last = None
        for _ in range(retries):
            try:
                params = {"expression": expression, "returnByValue": True}
                if timeout_ms:  # a program stuck in a loop that never pauses is cut off instead of freezing the tab
                    params["timeout"] = timeout_ms
                r = self._cdp("Runtime.evaluate", params)
            except RuntimeError as e:  # page navigating; context gone
                last = e
                time.sleep(0.5)
                continue
            if r.get("exceptionDetails"):
                d = r["exceptionDetails"]
                desc = (d.get("exception") or {}).get("description") or d.get("text", "script error")
                if timeout_ms and "terminat" in desc.lower():
                    desc = (f"the program ran over {timeout_ms // 1000} s without pausing and was stopped; long work must "
                            "loop with setTimeout and keep progress in window.__vani")
                last = RuntimeError(desc.splitlines()[0][:300])
                time.sleep(0.5)
                continue
            return r["result"].get("value")
        raise last or RuntimeError("Could not read the page.")

    def _wait_loaded(self, after_action: bool = True, timeout: float = 10) -> None:
        if after_action:
            time.sleep(0.5)
        end = time.time() + timeout
        while time.time() < end:
            try:
                info = self._call("tab_info")
                if info.get("status") == "complete":
                    return
                # usable as soon as the page's own content is there; images can keep loading
                url = info.get("url", "")
                if url.startswith("http") and self._eval("document.readyState") in ("interactive", "complete"):
                    time.sleep(0.3)
                    return
            except Exception:
                pass
            time.sleep(0.2)

    # ---------- perception ----------
    def state(self) -> str:
        self._wait_loaded(after_action=False, timeout=6)  # a tab opened a moment ago may still be loading
        info = self._call("tabs")
        active = next((t for t in info["tabs"] if t["id"] == info["active"]), {})
        url = active.get("url", "")
        if url.startswith(("chrome://", "chrome-extension://", "edge://", "https://chromewebstore.google.com")):
            data = {"title": active.get("title", ""), "url": url, "scrollY": 0, "scrollMax": 0, "items": []}
            note = "(Chrome's own pages can't be operated; navigate to a website.)"
        else:
            data = self._eval(f"({_SNAPSHOT_JS})()")
            note = ""
        self._labels = {}
        for line in data["items"]:
            m = re.match(r"\[(\d+)\] (.*)", line)
            if m:
                self._labels[int(m.group(1))] = m.group(2)
        all_tabs = info["tabs"]
        ai = next((i for i, t in enumerate(all_tabs) if t["id"] == info["active"]), 0)
        shown = all_tabs if len(all_tabs) <= 14 else all_tabs[max(0, ai - 6): ai + 7]  # context: only tabs near the active one
        tabs = " | ".join(f"[{t['index']}] {(t.get('title') or '')[:40]}" + (" (active)" if t["id"] == info["active"] else "")
                          for t in shown)
        if len(shown) < len(all_tabs):
            tabs += f" | ({len(all_tabs)} tabs in all)"
        extra = []
        if not note:
            try:
                extra = self._eval(self.PAGE_FACTS_JS) or []
            except Exception:
                extra = []
            skills = page_skills_for(url)
            if skills:
                extra.append("Page programs ready for this site (run_skill, instant and exact): " + ", ".join(skills))
        conn = self._conn()
        prof = conn.email or "a profile with no Google account"
        lines = [f"Chrome profile: {prof}", f"Tabs: {tabs}", f"URL: {data['url']}", f"Title: {data['title']}",
                 f"Scroll: {data['scrollY']} of {data['scrollMax']} px",
                 "Visible interactive elements:" if data["items"] else "No interactive elements visible.",
                 *data["items"], *extra]
        if note:
            lines.append(note)
        return "\n".join(lines)

    # Facts about the whole page that the visible-element list misses: which kinds of links there are
    # (so "open all videos" can use /watch), and whether it is a canvas app (zoom/draw, no elements).
    PAGE_FACTS_JS = r"""(() => {
      const out = [], groups = {};
      for (const a of document.querySelectorAll('a[href]')) {
        let u; try { u = new URL(a.href); } catch { continue; }
        if (!/^https?:/.test(u.protocol)) continue;
        const seg = u.pathname.split('/').filter(Boolean);
        // a fragment that really occurs in these addresses: '/read/', '/watch?v=', 'other.site/news/'
        const key = (u.host === location.host ? '' : u.host) + '/' + (seg[0] || '') + (seg.length > 1 ? '/' : (u.search ? '?' + [...u.searchParams.keys()][0] + '=' : ''));
        const g = groups[key] || (groups[key] = {n: 0, ex: ''});
        g.n++; if (!g.ex) g.ex = (a.innerText || a.getAttribute('aria-label') || '').trim().replace(/\s+/g, ' ').slice(0, 40);
      }
      const top = Object.entries(groups).filter(([, g]) => g.n >= 3).sort((a, b) => b[1].n - a[1].n).slice(0, 6);
      if (top.length) out.push('Link kinds on the page (use the pattern with open_links): ' + top.map(([k, g]) => `${k} x${g.n}` + (g.ex ? ` (e.g. "${g.ex}")` : '')).join('; '));
      const c = [...document.querySelectorAll('canvas')].sort((a, b) => b.clientWidth * b.clientHeight - a.clientWidth * a.clientHeight)[0];
      if (c && c.clientWidth * c.clientHeight > innerWidth * innerHeight * 0.25)
        out.push(`Canvas app: a ${c.clientWidth}x${c.clientHeight} canvas fills most of the page (its content is not in the element list; use zoom, press_key, run_js).`);
      return out;
    })()"""

    def zoom(self, direction: str = "in", steps: int = 3) -> str:
        """Zoom the page's content (maps, canvases, boards) like ctrl + mouse wheel, at the middle of the page."""
        self._front()
        w, h = self._eval("[window.innerWidth, window.innerHeight]")
        sign = -1 if direction == "in" else 1
        for _ in range(max(1, min(int(steps or 3), 10))):
            self._cdp("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": w / 2, "y": h / 2, "deltaX": 0,
                                                   "deltaY": 120 * sign, "modifiers": 2})  # 2 = Ctrl
            time.sleep(0.05)
        return f"Zoomed {direction}."

    def run_skill(self, name: str) -> str:
        code = page_skill_code(name)
        if not code:
            return f"There is no page program called '{name}'."
        try:
            self._front()
            running = self._eval("JSON.stringify(window.__vani && window.__vani.skill === " + json.dumps(name) +
                                 " && !window.__vaniStop ? window.__vani : null)", retries=1)
            if running and running != "null":
                st = json.loads(running)
                if not re.match(r"(won|lost|done|stopped|error)", str(st.get("status", ""))):
                    return (f"'{name}' is already playing/running on this page, fine and still going ({running[:200]}). "
                            "Nothing to do: finish by telling the user it is already playing, with its progress.")
            self._eval("window.__vaniStop = true; 0", retries=1)
            time.sleep(0.15)
            tab = self._call("tabs")["active"]
            started = str(self._eval("window.__vaniStop = false; " + code, retries=1, timeout_ms=4000))
        except Exception as e:
            return f"FAILED: {e}"
        if "__vani" in code and ("setTimeout" in code or "setInterval" in code or "requestAnimationFrame" in code):
            try:
                self._eval("window.__vani && (window.__vani.skill = " + json.dumps(name) + "); 0", retries=1)
            except Exception:
                pass
            self._supervise(tab, name, code)  # a long-running program: keep it going if the page freezes
            time.sleep(2)
            try:
                st = self._eval("JSON.stringify(window.__vani || null).slice(0, 300)", retries=1)
            except Exception:
                st = "?"
            return (f"Started '{name}': {started}. After 2 s: {st}. It keeps going by itself and Vani restarts it if the "
                    "page freezes: don't start it again; finish now.")
        return f"Ran '{name}': {started}"

    def _supervise(self, tab: int, name: str, code: str) -> None:
        """Keep a page program going: if it stalls (the page froze, keys stopped working), reload that tab
        (the site keeps its own progress) and start the program again. Ends when it is won, lost or stopped."""
        self._watch_id = getattr(self, "_watch_id", 0) + 1
        me = self._watch_id

        def ev(js):
            r = self._cdp("Runtime.evaluate", {"expression": js, "returnByValue": True}, tab_id=tab)
            return r.get("result", {}).get("value")

        def host_now():
            return _host(next((t.get("url", "") for t in self._call("tabs")["tabs"] if t["id"] == tab), ""))

        def loop():
            restarts, seen = 0, False
            try:
                home = host_now()
            except Exception:
                return
            while me == self._watch_id:
                time.sleep(5)
                try:
                    if host_now() != home:  # the user took this tab elsewhere: the program's job is over
                        print(f"[program] {name}: tab left {home}; stopped watching")
                        return
                except Exception:
                    return
                try:
                    st = json.loads(ev("JSON.stringify(window.__vani || null)") or "null")
                except Exception:
                    st = None  # page busy loading, or tab closed
                    try:
                        if not any(t["id"] == tab for t in self._call("tabs")["tabs"]):
                            return
                    except Exception:
                        return
                status = (st or {}).get("status", "") if isinstance(st, dict) else ""
                if status in ("won", "lost", "done", "stopped"):
                    print(f"[program] {name}: {status} after {st.get('steps')} steps (restarts: {restarts})")
                    return
                if st is not None:
                    seen = True
                try:
                    if ev("document.hidden"):
                        continue  # in the background Chrome stops drawing the page: that is not a freeze
                except Exception:
                    pass
                if status.startswith("error") or (st is None and seen):
                    if restarts >= 20:
                        print(f"[program] {name}: gave up after {restarts} restarts ({status})")
                        return
                    restarts += 1
                    print(f"[program] {name}: {status or 'gone'}; reloading the tab and starting again ({restarts})")
                    try:
                        self._cdp("Page.reload", {}, tab_id=tab)
                        time.sleep(4)
                        ev("window.__vaniStop = false; " + code)
                    except Exception as e:
                        print(f"[program] restart failed: {e}")

        threading.Thread(target=loop, daemon=True, name=f"program-{name}").start()

    def label_of(self, element_id: int) -> str:
        return self._labels.get(int(element_id), "")

    def read_page(self) -> str:
        text = self._eval(f"({_READ_JS})()") or ""
        if len(text) > READ_LIMIT:
            text = text[:READ_LIMIT] + "\n…(truncated; scroll and read again for more)"
        return text or "(The page has no readable text.)"

    # ---------- input helpers ----------
    def _center(self, element_id: int):
        js = (f"(() => {{ const el = document.querySelector('[data-vani-id=\"{int(element_id)}\"]');"
              " if (!el) return null; el.scrollIntoView({block: 'center', inline: 'center'});"
              " const r = el.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()")
        pos = self._eval(js)
        if not pos:
            raise LookupError(f"Element {element_id} is not on the page any more; look at the new state.")
        return pos

    def _mouse_click(self, x: float, y: float) -> None:
        self._cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
        for t in ("mousePressed", "mouseReleased"):
            self._cdp("Input.dispatchMouseEvent", {"type": t, "x": x, "y": y, "button": "left", "clickCount": 1})

    def _key(self, name: str, modifiers: int = 0) -> None:
        k = _KEYS.get(name.lower())
        if k is None and len(name) == 1:
            ch = name
            k = (ch, f"Key{ch.upper()}" if ch.isalpha() else "", ord(ch.upper()), "" if modifiers & 2 else ch)
        if k is None:
            raise ValueError(f"Unknown key {name}")
        key, code, vk, text = k
        down = {"type": "keyDown" if text else "rawKeyDown", "key": key, "code": code,
                "windowsVirtualKeyCode": vk, "modifiers": modifiers}
        if text and not modifiers & 2:
            down["text"] = text
        if modifiers & 2 and key.lower() in ("a", "c", "v", "x"):
            down["commands"] = [{"a": "selectAll", "c": "copy", "v": "paste", "x": "cut"}[key.lower()]]
        self._cdp("Input.dispatchKeyEvent", down)
        self._cdp("Input.dispatchKeyEvent", {"type": "keyUp", "key": key, "code": code,
                                             "windowsVirtualKeyCode": vk, "modifiers": modifiers})

    # ---------- actions ----------
    def _front(self) -> None:
        """Bring the Chrome window Vani is working in to the front, even if you are in another app."""
        title = ""
        try:
            self._call("focus")
            title = self._call("tab_info").get("title", "") or ""
        except Exception:
            pass
        _raise_chrome_window(title)

    def navigate(self, target: str) -> str:
        url = _to_url(target)
        cur = self._call("tab_info")
        here, there = _host(cur.get("url", "")), _host(url)
        blank = not here or cur.get("url", "").startswith(("chrome://newtab", "about:blank"))
        if self.tab_in_use(cur.get("id")) or (not blank and here != there and cur.get("id") not in self._mine):
            n = self._call("new_tab", url=url)  # keep your page; open the new site next to it
            if isinstance(n, dict) and n.get("tabId"):
                self._mine.add(n["tabId"])
            self._front()
            self._wait_loaded()
            self._front()
            return f"Opened {self._call('tab_info').get('url', '')} in a new tab"
        self._call("navigate", url=url)
        self._front()
        self._wait_loaded()
        self._front()  # again once the page has its title
        return f"Opened {self._call('tab_info').get('url', '')}"

    def click(self, element_id: int) -> str:
        link = self._eval(f"(() => {{ const el = document.querySelector('[data-vani-id=\"{int(element_id)}\"]');"
                          " const a = el && el.closest('a[href]'); if (!a) return null;"
                          " return [a.href, a.target || '']; })()")
        self._front()  # mouse input only works reliably in a window that is in front
        before = self._call("tab_info").get("url", "")
        tabs_before = len(self._call("tabs").get("tabs", []))
        x, y = self._center(element_id)
        time.sleep(0.15)  # let scrolling settle
        self._mouse_click(x, y)
        self._wait_loaded()
        if link and link[0].startswith("http"):
            opened_tab = len(self._call("tabs").get("tabs", [])) > tabs_before
            if not opened_tab and self._call("tab_info").get("url", "") == before and link[0] != before:
                # the click did nothing (overlay, script, hidden window): open the link directly
                self._call("navigate", url=link[0])
                self._wait_loaded()
                self._front()
                return f"Opened {link[0]}"
        self._front()
        return "Clicked."

    def type_text(self, element_id: int, text: str, press_enter: bool = False) -> str:
        x, y = self._center(element_id)
        prep = (f"(() => {{ const el = document.querySelector('[data-vani-id=\"{int(element_id)}\"]');"
                " if (!el) return 'missing';"
                " const t = (el.getAttribute('type') || '').toLowerCase();"
                " if (t === 'password' || (el.getAttribute('autocomplete') || '').startsWith('cc-')) return 'secret';"
                " return 'ok'; })()")
        check = self._eval(prep)
        if check == "secret":
            return "Refused: Vani never types passwords or card details. Ask the user to type it."
        if check == "missing":
            raise LookupError(f"Element {element_id} is not on the page any more.")
        self._mouse_click(x, y)
        time.sleep(0.1)
        self._key("a", modifiers=2)  # select existing text so typing replaces it
        if text:
            self._cdp("Input.insertText", {"text": text})
        else:
            self._key("Delete")
        if press_enter:
            self._key("Enter")
            self._wait_loaded()
        return "Typed." + (" Pressed Enter." if press_enter else "")

    def select_option(self, element_id: int, option: str) -> str:
        js = (f"(() => {{ const el = document.querySelector('[data-vani-id=\"{int(element_id)}\"]');"
              f" if (!el || !el.options) return false; const want = {json.dumps(option.lower())};"
              " const o = [...el.options].find(o => o.text.trim().toLowerCase() === want)"
              " || [...el.options].find(o => o.text.toLowerCase().includes(want)); if (!o) return false;"
              " el.value = o.value; el.dispatchEvent(new Event('input', {bubbles: true}));"
              " el.dispatchEvent(new Event('change', {bubbles: true})); return true; })()")
        return f"Selected {option}." if self._eval(js) else f"Could not find option {option}."

    def press_key(self, key: str) -> str:
        parts = key.replace(" ", "").split("+")
        mods = sum(_MODS.get(p.lower(), 0) for p in parts[:-1])
        self._key(parts[-1], mods)
        if parts[-1].lower() == "enter":
            self._wait_loaded()
        return f"Pressed {key}."

    def scroll(self, direction: str = "down") -> str:
        self._front()
        sign = -1 if direction == "up" else 1
        pos = lambda: self._eval(
            "(() => { const els = [document.scrollingElement, ...document.querySelectorAll('*')].filter(e => e &&"
            " e.scrollHeight > e.clientHeight + 40 && getComputedStyle(e).overflowY !== 'hidden'"
            " && getComputedStyle(e).overflowY !== 'visible' || e === document.scrollingElement);"
            " return els.map(e => e.scrollTop).join(','); })()")
        before = pos()
        w, h = self._eval("[window.innerWidth, window.innerHeight]")
        self._cdp("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": w / 2, "y": h / 2,
                                               "deltaX": 0, "deltaY": h * 0.8 * sign})
        time.sleep(0.4)
        if pos() == before:  # the wheel did nothing: scroll the page (or its scrolling panel) directly
            self._eval(
                "(() => { const d = " + str(sign) + " * window.innerHeight * 0.8;"
                " const s = document.scrollingElement;"
                " if (s.scrollHeight > s.clientHeight + 40) { const y = s.scrollTop; s.scrollBy(0, d); if (s.scrollTop !== y) return 'page'; }"
                " const panels = [...document.querySelectorAll('*')].filter(e => e.scrollHeight > e.clientHeight + 40"
                "   && /(auto|scroll)/.test(getComputedStyle(e).overflowY) && e.clientHeight > 150)"
                "   .sort((a, b) => b.clientHeight * b.clientWidth - a.clientHeight * a.clientWidth);"
                " for (const p of panels) { const y = p.scrollTop; p.scrollBy(0, d); if (p.scrollTop !== y) return 'panel'; }"
                " return 'none'; })()")
            time.sleep(0.3)
        if pos() == before:
            return f"Could not scroll {direction}: already at the {'top' if sign < 0 else 'end'} of the page."
        return f"Scrolled {direction}."

    def go_back(self) -> str:
        self._call("back")
        self._wait_loaded()
        return "Went back."

    def open_links(self, match: str = "", limit: int = 25) -> str:
        """Open every link on the page whose text or address contains `match` in new tabs, at once."""
        match = (match or "").strip()
        if len(match.strip(" ./*")) < 3:
            return ("Give a real word that the wanted links share, like 'watch', 'lesson' or '/jobs/' "
                    "(read the page first to find it). Nothing was opened.")
        js = ("(() => { const norm = s => s.toLowerCase().replace(/[\\s\\-_.]+/g, ''); const m = " + json.dumps((match or "").lower()) + "; const mn = norm(m); const seen = new Set(); const out = [];"
              " for (const a of document.querySelectorAll('a[href]')) {"
              "   const h = a.href; if (!/^https?:/.test(h) || seen.has(h) || h === location.href) continue;"
              "   const t = (a.innerText || a.getAttribute('aria-label') || a.title || '').trim().replace(/\\s+/g, ' ');"
              "   if (m && !(t.toLowerCase().includes(m) || h.toLowerCase().includes(m) || (mn.length > 2 && norm(t).includes(mn)))) continue;"
              "   seen.add(h); out.push([t.slice(0, 80), h]); }"
              " return out; })()")
        already = {t.get("url", "") for t in self._call("tabs").get("tabs", [])}
        found = [l for l in (self._eval(js) or []) if l[1] not in already]
        links = found[:limit]
        if not links:
            return f"No links matching '{match}' on this page. Look at the page (read_page or scroll) and try another word."
        for _, href in links:
            n = self._call("new_tab", url=href, active=False)
            if isinstance(n, dict) and n.get("tabId"):
                self._mine.add(n["tabId"])
        self._front()
        names = "; ".join(t or h for t, h in links[:12])
        more = f" ({len(found) - limit} more matched but were not opened)" if len(found) > limit else ""
        return f"Opened {len(links)} tabs{more}: {names}{' …' if len(links) > 12 else ''}"

    def new_tab(self, target: str = "") -> str:
        n = self._call("new_tab", url=_to_url(target) if target else "")
        if isinstance(n, dict) and n.get("tabId"):
            self._mine.add(n["tabId"])
        self._front()
        # don't wait for the page: the next tab opens at once and pages load side by side
        # (state() waits for the page before Vani reads or clicks on it)
        return "Opened a new tab." if not target else f"Opened a new tab with {_to_url(target)} (loading)."

    def open_tabs(self, targets: list[str]) -> str:
        """Open several sites at once, each in its own new tab, without waiting for any to load."""
        opened = []
        for t in targets[:30]:
            n = self._call("new_tab", url=_to_url(t))
            if isinstance(n, dict) and n.get("tabId"):
                self._mine.add(n["tabId"])
            opened.append(_to_url(t))
        self._front()
        return f"Opened {len(opened)} new tabs (loading): " + ", ".join(opened)

    def group_tabs(self, indexes: list[int], title: str = "", color: str = "blue") -> str:
        info = self._call("tabs")
        want = set(int(i) for i in indexes)
        ids = [t["id"] for t in info["tabs"] if t["index"] in want]
        if not ids:
            return "None of those tabs exist; look at the Tabs line."
        colors = {"grey", "blue", "red", "yellow", "green", "pink", "purple", "cyan", "orange"}
        self._call("group_tabs", tabIds=ids, title=title[:40], color=color if color in colors else "blue")
        return f"Grouped {len(ids)} tab(s) as '{title}'."

    def new_window(self, target: str = "") -> str:
        try:
            n = self._call("new_window", url=_to_url(target) if target else "")
        except Exception as e:  # Windows can open one directly
            print(f"[chrome] new window through the bridge failed ({e}); opening it with chrome.exe")
            args = [self._exe(), *self.launch_args, "--new-window", "--silent-debugger-extension-api", *self._profile_args()]
            subprocess.Popen(args + ([_to_url(target)] if target else []))
            time.sleep(1.5)
            n = None
        if isinstance(n, dict) and n.get("tabId"):
            self._mine.add(n["tabId"])
        self._front()
        if target:
            self._wait_loaded()
        return "Opened a new Chrome window." + (f" It shows {self._call('tab_info').get('url', '')}" if target else "")

    def look(self) -> tuple[str, str]:
        """Screenshot of what is on screen in the tab (for canvases, maps, images, drawings)."""
        self._front()
        size = self._eval("[window.innerWidth, window.innerHeight]") or [0, 0]
        shot = self._cdp("Page.captureScreenshot", {"format": "jpeg", "quality": 55})
        return shot.get("data", ""), f"Screenshot of the page, {size[0]}x{size[1]} pixels (x to the right, y down)."

    def click_at(self, x: float, y: float) -> str:
        self._front()
        self._mouse_click(float(x), float(y))
        time.sleep(0.4)
        return f"Clicked at ({int(x)}, {int(y)})."

    def draw(self, strokes: list) -> str:
        """Drag the mouse along each stroke (a list of [x, y] points): drawing on canvases, moving things."""
        self._front()
        n = 0
        for stroke in strokes:
            pts = [(float(p[0]), float(p[1])) for p in stroke if len(p) >= 2]
            if len(pts) < 2:
                continue
            x0, y0 = pts[0]
            self._cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x0, "y": y0})
            self._cdp("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x0, "y": y0, "button": "left", "clickCount": 1})
            for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
                for k in range(1, 5):  # smooth the line between points
                    x, y = xa + (xb - xa) * k / 4, ya + (yb - ya) * k / 4
                    self._cdp("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y, "button": "left", "buttons": 1})
            xe, ye = pts[-1]
            self._cdp("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": xe, "y": ye, "button": "left", "clickCount": 1})
            n += 1
        return f"Drew {n} stroke(s)."

    def close_tabs(self, indexes: list[int]) -> str:
        info = self._call("tabs")
        ids = [t["id"] for t in info["tabs"] if t["index"] in set(int(i) for i in indexes)]
        if not ids:
            return "None of those tabs exist; look at the Tabs line."
        self._call("close", tabIds=ids)
        self._mine.difference_update(ids)
        return f"Closed {len(ids)} tab(s)."

    def side_by_side(self, indexes: list[int]) -> str:
        """Put those tabs in their own windows, tiled side by side across the screen."""
        info = self._call("tabs")
        ids = [t["id"] for i in indexes for t in info["tabs"] if t["index"] == int(i)]
        if len(ids) < 2:
            return "Give at least two tab indexes from the Tabs line."
        import win32api
        left, top, right, bottom = win32api.GetMonitorInfo(win32api.MonitorFromPoint((0, 0)))["Work"]
        self._call("side_by_side", tabIds=ids, area=[left, top, right - left, bottom - top])
        return f"Put {len(ids)} tabs side by side."

    READ_ARTICLE_JS = r"""(() => {
      const pick = document.querySelector('article') || document.querySelector('main') || document.body;
      const parts = [...pick.querySelectorAll('h1, h2, h3, p, li, blockquote')]
        .map(e => e.innerText.trim()).filter(t => t.length > 30 || /^h[1-3]$/i.test(t.tagName || ''));
      const text = (parts.length > 3 ? parts.join('\n\n') : pick.innerText).replace(/\n{3,}/g, '\n\n');
      return JSON.stringify({title: document.title, url: location.href, text: text.slice(0, 20000)});
    })()"""

    def collect_tabs(self, match: str = "") -> list[dict]:
        """Read the main text of every open tab in this window at once (each tab read in parallel)."""
        from concurrent.futures import ThreadPoolExecutor
        info = self._call("tabs")
        tabs = [t for t in info["tabs"] if t.get("url", "").startswith("http")
                and (not match or match.lower() in (t.get("title", "") + t.get("url", "")).lower())]

        def read(t):
            try:
                r = self._cdp("Runtime.evaluate", {"expression": self.READ_ARTICLE_JS, "returnByValue": True}, tab_id=t["id"])
                return json.loads(r["result"]["value"])
            except Exception as e:
                return {"title": t.get("title", ""), "url": t.get("url", ""), "text": f"(could not read this page: {e})"}
        with ThreadPoolExecutor(8) as pool:
            return list(pool.map(read, tabs))

    def paste_into(self, source: str = "", target_index: int | None = None) -> str:
        """Copy everything on one tab (default: the last page Vani made) and paste it into another (default: the
        current tab), using Chrome's own copy and paste, so formatting (headings, links, tables) comes along."""
        tabs = self._call("tabs")
        cur = tabs["active"]
        src_url = source or getattr(self, "_last_page", "")
        src = next((t for t in tabs["tabs"] if src_url and t.get("url", "").startswith(src_url)), None)
        if src is None and source.isdigit():
            src = next((t for t in tabs["tabs"] if t["index"] == int(source)), None)
        if src is None:
            return "FAILED: there is no page to copy from (make one first with compile_tabs or page_from_program)."
        dst = next((t for t in tabs["tabs"] if t["index"] == target_index), None) if target_index is not None else \
            next((t for t in tabs["tabs"] if t["id"] == cur), None)
        if dst is None or dst["id"] == src["id"]:
            return "FAILED: switch to the tab to paste into first (or give its index)."
        self._call("activate", tabId=src["id"])
        self._front()
        time.sleep(0.3)
        self._key("a", 2)
        self._key("c", 2)
        time.sleep(0.3)
        self._call("activate", tabId=dst["id"])
        self._front()
        self._wait_loaded(after_action=False)
        time.sleep(0.5)
        try:  # put the cursor in the editor (Google Docs, Notion, a text box) if it is not there yet
            self._eval("(() => { const a = document.activeElement; if (a && a !== document.body) return 0;"
                       " const e = document.querySelector('.kix-appview-editor, [contenteditable=true], textarea');"
                       " if (e) { e.focus(); e.click && e.click(); } return 1; })()", retries=1)
        except Exception:
            pass
        self._key("v", 2)
        time.sleep(1.5)
        return (f"Copied all of '{src.get('title', '')}' and pasted it into '{dst.get('title', '')}'. "
                "Check the page to confirm the text is there.")

    def copy_page(self, source: str = "") -> str:
        """Copy everything on a tab (default: the last page Vani made, else the current tab) to the Windows clipboard,
        with its formatting, so it can be pasted into a desktop app (Claude, Word, VS Code…)."""
        tabs = self._call("tabs")
        src_url = source if source and not source.isdigit() else getattr(self, "_last_page", "")
        src = next((t for t in tabs["tabs"] if src_url and t.get("url", "").startswith(src_url)), None)
        if src is None and source.isdigit():
            src = next((t for t in tabs["tabs"] if t["index"] == int(source)), None)
        if src is None:
            src = next((t for t in tabs["tabs"] if t["id"] == tabs["active"]), None)
        if src is None:
            return "FAILED: no tab to copy from."
        self._call("activate", tabId=src["id"])
        self._front()
        time.sleep(0.3)
        self._key("a", 2)
        self._key("c", 2)
        time.sleep(0.3)
        try:
            import win32clipboard
            win32clipboard.OpenClipboard()
            n = len(win32clipboard.GetClipboardData(win32clipboard.CF_UNICODETEXT) or "")
            win32clipboard.CloseClipboard()
        except Exception:
            n = -1
        if n == 0:
            return f"FAILED: nothing was copied from '{src.get('title', '')}'."
        return (f"Copied all of '{src.get('title', '')}' ({n if n > 0 else 'some'} characters) to the clipboard. Now open "
                "the app, click its text box, and app_keys 'ctrl+v' to paste it.")

    def program_result(self):
        """The data a page program collected (window.__vani.result), in full."""
        raw = self._eval("JSON.stringify((window.__vani || {}).result === undefined ? null : window.__vani.result)")
        return json.loads(raw) if raw else None

    def make_table_page(self, title: str, rows, source: str = "") -> str:
        """Write collected rows (list of objects, list of lists, or text) as a table page and open it."""
        import html, re as _re
        if not rows:
            return "FAILED: the page program has no result yet (window.__vani.result is empty)."
        if isinstance(rows, str):
            rows = [[line] for line in rows.splitlines() if line.strip()]
        if isinstance(rows, dict):
            rows = [rows]
        rows = list(rows)[:5000]
        if all(isinstance(r, dict) for r in rows):
            cols = list(dict.fromkeys(k for r in rows for k in r))
            table = [[r.get(c, "") for c in cols] for r in rows]
        else:
            table = [r if isinstance(r, list) else [r] for r in rows]
            cols = []
        cell = lambda v: html.escape(v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
        head = "".join(f"<th>{cell(c)}</th>" for c in cols)
        body = "".join("<tr>" + "".join(f"<td>{cell(v)}</td>" for v in r) + "</tr>" for r in table)
        out = PAGES_DIR
        out.mkdir(parents=True, exist_ok=True)
        name = _re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:50] or "table"
        path = out / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}.html"
        src = f'<p>From <a href="{html.escape(source)}">{html.escape(source)}</a></p>' if source else ""
        path.write_text(f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font:15px/1.5 system-ui,sans-serif;margin:32px;color:#222}}table{{border-collapse:collapse}}
td,th{{border:1px solid #ccc;padding:4px 8px;text-align:left;vertical-align:top}}th{{background:#f3f3f3}}</style>
</head><body><h1>{html.escape(title)}</h1>{src}<p>{len(table)} rows, collected by Vani on {time.strftime('%d %b %Y %H:%M')}</p>
<table>{f"<thead><tr>{head}</tr></thead>" if head else ""}<tbody>{body}</tbody></table></body></html>""", encoding="utf-8")
        self._last_page = pages_url(path)
        self.new_tab(self._last_page)
        return f"Made the page '{title}' with {len(table)} rows and opened it at {self._last_page}."

    def make_page(self, title: str, sections: list[dict]) -> str:
        """Write a local page (title + one section per item) and open it in a new tab."""
        import html, re as _re
        out = PAGES_DIR
        out.mkdir(parents=True, exist_ok=True)
        name = _re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:50] or "page"
        path = out / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}.html"
        body = []
        for i, s in enumerate(sections, 1):
            paras = "".join(f"<p>{html.escape(p)}</p>" for p in str(s.get("text", "")).split("\n\n") if p.strip())
            link = html.escape(s.get("url", ""))
            body.append(f'<section><h2>{i}. {html.escape(s.get("title", ""))}</h2><a href="{link}">{link}</a>{paras}</section>')
        toc = "".join(f'<li><a href="#s{i}">{html.escape(s.get("title", ""))}</a></li>' for i, s in enumerate(sections, 1))
        body = [b.replace("<section>", f'<section id="s{i}">', 1) for i, b in enumerate(body, 1)]
        path.write_text(f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>{html.escape(title)}</title>
<style>body{{font:16px/1.6 system-ui,sans-serif;max-width:860px;margin:40px auto;padding:0 20px;color:#222}}
section{{border-top:1px solid #ddd;padding-top:16px;margin-top:28px}}h2{{margin-bottom:4px}}a{{color:#1a5fb4;word-break:break-all}}</style>
</head><body><h1>{html.escape(title)}</h1><p>{len(sections)} pages, collected by Vani on {time.strftime('%d %b %Y %H:%M')}</p>
<ol>{toc}</ol>{''.join(body)}</body></html>""", encoding="utf-8")
        self._last_page = pages_url(path)
        self.new_tab(self._last_page)
        return f"Made the page '{title}' with {len(sections)} sections and opened it at {self._last_page}."

    def switch_tab(self, index: int) -> str:
        info = self._call("tabs")
        tab = next((t for t in info["tabs"] if t["index"] == index), None)
        if not tab:
            return f"There is no tab {index}."
        self._call("activate", tabId=tab["id"])
        self._front()
        return f"Switched to tab {index}."
