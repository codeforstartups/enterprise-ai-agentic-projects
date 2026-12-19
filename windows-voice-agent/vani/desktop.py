"""Windows apps for Vani: Filmora, VS Code, terminals, Notepad, Explorer… anything with a window.

No screenshots. Like a web page's DOM, every Windows app exposes an accessibility tree (UI Automation):
buttons, menus, text boxes, lists, tabs, with their names and states. Vani reads that tree from the
app in front, numbers the elements, and acts on them: invoke a button the way a screen reader does,
or a real mouse click / real keystrokes when an app only reacts to those.

Terminals: commands are typed into a visible PowerShell window (you see everything Vani runs) and the
output is read back from the window. Commands that delete, format, shut down, change accounts or
install from the internet need your yes first.
"""
from __future__ import annotations

import os
import re
import subprocess
import threading
import time
from pathlib import Path

import uiautomation as auto

# what is worth showing the AI (the rest is layout noise)
_ACTIONABLE = {"ButtonControl", "MenuItemControl", "EditControl", "ComboBoxControl", "CheckBoxControl",
               "RadioButtonControl", "TabItemControl", "ListItemControl", "TreeItemControl", "HyperlinkControl",
               "SplitButtonControl", "SliderControl", "SpinnerControl", "DataItemControl", "MenuBarControl",
               "DocumentControl", "ToolBarControl"}
_TEXTY = {"TextControl", "HeaderItemControl", "TitleBarControl", "StatusBarControl"}
_MAX_ELEMENTS = 220

START_MENUS = [Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
               Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs"]

ALIASES = {  # what people say -> a Start Menu name or a command
    "vs code": "Visual Studio Code", "vscode": "Visual Studio Code", "code": "Visual Studio Code",
    "visual studio code": "Visual Studio Code", "filmora": "Wondershare Filmora", "wondershare": "Wondershare Filmora",
    "notepad": "cmd:notepad.exe", "calculator": "cmd:calc.exe", "explorer": "cmd:explorer.exe",
    "file explorer": "cmd:explorer.exe", "files": "cmd:explorer.exe", "paint": "cmd:mspaint.exe",
    "terminal": "terminal", "powershell": "terminal", "command prompt": "cmd:cmd.exe", "cmd": "cmd:cmd.exe",
    "settings": "cmd:ms-settings:", "task manager": "cmd:taskmgr.exe",
    # speech-to-text hears "Claude" as "cloud"/"clod"; the desktop app is meant, never an AWS tab
    "cloud": "Claude", "clod": "Claude", "claude": "Claude", "claude desktop": "Claude", "claude code": "Claude",
    "cloud code": "Claude", "claude app": "Claude", "cloud app": "Claude",
    "chrome": "Google Chrome", "google chrome": "Google Chrome", "browser": "Google Chrome",
    "word": "Word", "excel": "Excel", "powerpoint": "PowerPoint", "outlook": "Outlook",
}
_BROWSERS = ("chrome", "msedge", "firefox", "brave", "opera")

# apps that show no controls to Vani: what their keyboard can do
APP_SHORTCUTS = {
    "filmora": "Filmora shows no elements, but you may LOOK at it: app_look (a picture of the Filmora window, read by "
               "the decider) gives what is on screen and screen points; then app_drag / app_point_click at those points, "
               "and app_look again to check. To put a clip on the timeline: drag its media thumbnail to just right of "
               "the Video 1 track's start (the 'track drop area'); if Filmora asks to match the project to the media, "
               "click 'Match to media'. Prefer keys where a key exists. On its start screen first press ctrl+n (new project) to get to the editor. To bring a video in: find it "
               "with find_files, press ctrl+i (import: opens a normal Windows file dialog), then app_pick_file with its "
               "path. After each key, Filmora's own log says whether the command ran. ctrl+o open project, ctrl+s save, "
               "space play/pause, ctrl+b split at the playhead, delete removes the "
               "selected clip, ctrl+z undo, ctrl+y redo, ctrl+c / ctrl+v copy/paste a clip, ctrl+e export (the export "
               "window is not readable either: tell the user to check it)",
}

# terminal commands that need the user's yes
RISKY_COMMAND = re.compile(
    r"\b(rm|rmdir|del|erase|rd|remove-item|format|diskpart|shutdown|restart-computer|stop-computer|reg\s+delete|"
    r"remove-itemproperty|net\s+user|set-executionpolicy|takeown|icacls|cipher|bcdedit|clear-disk|"
    r"remove-partition|uninstall|winget\s+(un)?install|choco\s+install|pip\s+uninstall|npm\s+(un)?install\s+-g|"
    r"git\s+(push|reset\s+--hard|clean)|kill|taskkill|stop-process|drop\s+(table|database)|"
    r"invoke-webrequest|iwr|curl|wget|invoke-expression|iex)\b", re.I)


class Desktop:
    """The app windows on this PC, as elements Vani can read and act on."""

    def __init__(self):
        self._els: dict[int, auto.Control] = {}
        self._window: auto.Control | None = None
        self._terminal_hwnd = 0
        self._lock = threading.Lock()

    # ---- windows ----
    @staticmethod
    def _top_windows() -> list[auto.Control]:
        import win32gui, win32con
        hs = []

        def keep(h, _):
            if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h) and not win32gui.GetWindow(h, win32con.GW_OWNER):
                ex = win32gui.GetWindowLong(h, win32con.GWL_EXSTYLE)
                if not ex & win32con.WS_EX_TOOLWINDOW:
                    l, t, r, b = win32gui.GetWindowRect(h)
                    if r - l > 120 and b - t > 80:
                        hs.append(h)
        win32gui.EnumWindows(keep, None)
        out = []
        for h in hs:
            try:
                out.append(auto.ControlFromHandle(h))
            except Exception:
                pass
        return out

    def windows(self) -> str:
        lines = [f"- {w.Name[:90]}  ({_app_of(w)})" for w in self._top_windows()
                 if w.Name.strip() and w.Name not in ("Program Manager", "Vani", "Microsoft Text Input Application")]
        return "Open windows:\n" + "\n".join(lines[:30])

    def focus(self, title: str) -> str:
        w = self._find_window(title)
        if not w:
            return f"FAILED: no open window matches '{title}'. {self.windows()}"
        _bring_front(w)
        self._window = w
        return f"In front: {w.Name}"

    def _find_window(self, title: str, app_only: bool = False) -> auto.Control | None:
        """app_only: looking for an app, so a browser window whose TAB title happens to contain the words
        (an AWS page titled 'Cloud Computing…') doesn't count, unless the browser itself is wanted."""
        t = title.lower().strip()
        wins = self._top_windows()
        if app_only and not any(b in t for b in ("chrome", "edge", "firefox", "brave", "opera", "browser")):
            wins = [w for w in wins if _app_of(w).lower() not in _BROWSERS]
        if app_only:  # the app's own process name first ('Claude' -> claude.exe)
            for w in wins:
                if _app_of(w).lower() == t.replace(" ", ""):
                    return w
        for w in wins:  # exact-ish first, then contains, then by app
            if w.Name.lower() == t:
                return w
        for w in wins:
            if t in w.Name.lower():
                return w
        for w in wins:
            if t in _app_of(w).lower():
                return w
        return None

    def open_app(self, name: str, target: str = "") -> str:
        """Start an app (or bring it to the front if it is already open). target: a file or folder to open in it."""
        key = name.lower().strip()
        alias = ALIASES.get(key, name)
        if alias == "terminal":
            return self._open_terminal(target)
        if alias == "Visual Studio Code" and target:
            path = _resolve_path(target)
            if not path:  # never let VS Code make a new file out of a folder name it can't find
                note = self.open_app(name)
                return (f"{note} No file or folder called '{target}' was found on this PC, so nothing was opened in it: "
                        "look for it in VS Code's Explorer tree, or ask for the full path.")
            subprocess.Popen(["cmd", "/c", "code", str(path)], creationflags=subprocess.CREATE_NO_WINDOW)
            return self._wait_window(path.name, 20)
        if not target:  # already open: bring it forward
            w = self._find_window(alias if not alias.startswith("cmd:") else key, app_only=True)
            if w:
                _bring_front(w)
                self._window = w
                return f"{w.Name} was already open; it is in front now."
        if alias.startswith("cmd:"):
            os.startfile(alias[4:]) if not target else subprocess.Popen([alias[4:], target])
            return self._wait_window(key, 15)
        lnk = _find_shortcut(alias)
        if lnk:
            os.startfile(str(lnk))
            title = lnk.stem
        else:  # every app in the Start menu, Store apps too (Settings, Photos, Calculator, Mail…)
            app = _find_start_app(alias)
            if not app:
                return f"FAILED: no app called '{name}' is installed. Installed apps include: {', '.join(list_apps()[:60])}"
            title, app_id = app
            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"])
        words = [x for x in re.findall(r"[A-Za-z]{3,}", title) if x.lower() not in ("wondershare", "microsoft")]
        return self._wait_window(words[0] if words else title, 60)

    def _wait_window(self, title: str, seconds: float) -> str:
        end = time.time() + seconds
        while time.time() < end:
            w = self._find_window(title, app_only=True)
            if w:
                time.sleep(1.0)  # let it finish drawing its controls
                _bring_front(w)
                self._window = w
                return f"Opened: {w.Name}"
            time.sleep(0.5)
        return f"Started {title}, but its window has not appeared yet (it may still be loading)."

    # ---- reading ----
    def _current(self) -> auto.Control | None:
        fg = auto.GetForegroundControl()
        try:
            top = fg.GetTopLevelControl() if fg else None
        except Exception:
            top = None
        if top and top.Name and "Vani" not in top.Name[:5]:
            try:  # a popup in front: work from the app's main window (the popup is reported with it)
                import win32gui
                main = win32gui.GetAncestor(top.NativeWindowHandle, 3)
                # (a readable dialog in front, like the file picker, stays the window Vani works in)
                if main and main != top.NativeWindowHandle and top.ClassName != "#32770":
                    top = auto.ControlFromHandle(main)
            except Exception:
                pass
            self._window = top
        return self._window

    def state(self) -> str:
        """The app in front: its window title and its elements, numbered, like a web page's elements."""
        w = self._current()
        if not w:
            return "No app window is in front. " + self.windows()
        s = self._state(w)
        if s.count("\n") < 12 and w.ClassName.startswith("Chrome_WidgetWin"):
            time.sleep(1.5)  # VS Code, Slack, Teams… build their element tree on first request
            s = self._state(w)
        return s

    def _state(self, w: auto.Control) -> str:
        secret = _secret_window(w)
        with self._lock:
            self._els = {}
            lines = [f"App in front: {w.Name}  ({_app_of(w)})"]
            if secret:
                lines.append("(a secrets file is open here: its contents are hidden from Vani)")
            n, prev = 0, ""
            deadline = time.time() + 2.5
            for c, depth in auto.WalkControl(w, maxDepth=30):
                if n >= _MAX_ELEMENTS or time.time() > deadline:
                    lines.append("(more elements not listed)")
                    break
                try:
                    kind = c.ControlTypeName
                    if kind not in _ACTIONABLE and kind not in _TEXTY:
                        continue
                    if c.IsOffscreen:
                        continue
                    name = (c.Name or "").strip().replace("\n", " ")
                    extra = ""
                    if kind in _TEXTY and name == prev:  # the label of the item just listed
                        continue
                    prev = name
                    if kind in ("EditControl", "ComboBoxControl", "DocumentControl") and not (secret and kind != "ComboBoxControl"):
                        v = _value(c)
                        if v:
                            extra = f" value={v[:80]!r}"
                    if kind in ("CheckBoxControl",):
                        extra += " checked" if _toggled(c) else " unchecked"
                    if kind in ("TabItemControl", "ListItemControl", "TreeItemControl") and _selected(c):
                        extra += " selected"
                    if not name and not extra and kind not in ("EditControl", "DocumentControl"):
                        continue
                    if kind in _TEXTY and len(name) < 2:
                        continue
                    n += 1
                    self._els[n] = c
                    lines.append(f"[{n}] {kind.replace('Control', '')} {name[:70]!r}{extra}")
                except Exception:
                    continue
            self._blind = n == 0
            if n == 0:
                hint =APP_SHORTCUTS.get(next((k for k in APP_SHORTCUTS if k in w.Name.lower()), ""), "")
                lines.append("(this app draws its own controls and shows none to Vani: work it with app_keys"
                             + (f". Its shortcuts: {hint}" if hint else " and its usual keyboard shortcuts") + ")")
        pops = _popups(w)
        if pops:
            sizes = ", ".join(f"'{t or 'untitled'}' {wd}x{ht}" for _, t, wd, ht in pops)
            lines.append(f"(a popup window is open on top of this app: {sizes}. Keys go to it, not the app. "
                         "If it is an ad, update offer, tip or sign-in prompt, close it with app_close_popup first.)")
        return "\n".join(lines)

    def pick_file(self, path: str) -> str:
        """In an Open/Save/Import file dialog (any app): choose this file by its full path and press Enter."""
        since = time.time()
        p = _resolve_path(path)
        if not p:
            return f"FAILED: no file '{path}' was found. Use find_files to look for it."
        w, box = _file_dialog()
        if not box:
            return "FAILED: no file dialog is open (open one first, e.g. ctrl+o or ctrl+i in the app)."
        _bring_front(w)
        try:
            box.GetValuePattern().SetValue(str(p))
        except Exception:
            box.Click(simulateMove=False)
            _paste_text(str(p))
        time.sleep(0.2)
        import keyboard
        box.SetFocus()
        keyboard.send("enter")
        time.sleep(1.5)
        still = _file_dialog()[1] is not None
        if not still:
            self._window = None  # back to the app the dialog belonged to
        note = ""
        if "filmora" in _app_of(w).lower():
            for _ in range(10):
                if "media imported" in filmora_events(since):
                    note = " Filmora confirms the media was imported (it is in the project's media)."
                    break
                time.sleep(0.5)
            else:
                note = " Filmora's log does not show the import finishing yet."
        return f"Chose {p}" + (" but the dialog is still open: read the state" if still else "; the dialog closed.") + note

    def find_files(self, query: str, kind: str = "") -> str:
        """Files on this PC whose name contains query (newest first), from the usual folders."""
        exts = {"video": (".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"), "audio": (".mp3", ".wav", ".m4a", ".aac"),
                "image": (".png", ".jpg", ".jpeg", ".webp", ".gif"), "document": (".pdf", ".docx", ".xlsx", ".pptx", ".txt", ".md")}
        want = exts.get(kind.lower(), ())
        home = Path.home()
        roots = [home / d for d in ("Desktop", "Downloads", "Videos", "Documents", "Pictures", "Music", "OneDrive")]
        q = [w for w in query.lower().split() if w not in ("the", "a", "my", "video", "file")]
        hits = []
        for root in roots:
            if not root.exists():
                continue
            for dirpath, dirs, files in os.walk(root):
                dirs[:] = [d for d in dirs if not d.startswith((".", "node_modules", "AppData"))]
                if dirpath.count(os.sep) - str(root).count(os.sep) > 3:
                    dirs[:] = []
                for f in files:
                    fl = f.lower()
                    if (not want or fl.endswith(want)) and all(w in fl for w in q):
                        fp = os.path.join(dirpath, f)
                        try:
                            hits.append((os.path.getmtime(fp), fp))
                        except OSError:
                            pass
        if not hits:
            return f"No {kind or ''} files matching '{query}' in Desktop, Downloads, Videos, Documents, Pictures, Music."
        hits.sort(reverse=True)
        return "Files (newest first):\n" + "\n".join(
            f"- {fp}  ({time.strftime('%d %b %Y', time.localtime(t))})" for t, fp in hits[:15])

    def close_popups(self) -> str:
        """Close the small windows an app put on top of itself (update offers, tips, ads): like pressing their X."""
        import win32gui, win32con
        w = self._current()
        pops = _popups(w) if w else []
        if not pops:
            return "No popup is open on top of the app in front."
        for h, t, wd, ht in pops:
            win32gui.PostMessage(h, win32con.WM_CLOSE, 0, 0)
        time.sleep(0.8)
        left = _popups(w)
        if left:
            import keyboard
            keyboard.send("esc")
            time.sleep(0.5)
            left = _popups(w)
        _bring_front(w)
        return f"Closed {len(pops) - len(left)} popup(s)" + (f"; {len(left)} would not close" if left else "") + "."

    def read(self) -> str:
        """All the text in the app in front (documents, terminal output, editor text)."""
        w = self._current()
        if not w:
            return "No app window is in front."
        if _secret_window(w):
            return "Refused: a secrets file (.env, keys, credentials) is open in this window; Vani never reads those."
        texts = []
        for c, _ in auto.WalkControl(w, maxDepth=30):
            try:
                tp = c.GetPattern(auto.PatternId.TextPattern) if c.ControlTypeName in (
                    "DocumentControl", "EditControl", "PaneControl", "TextControl") else None
                if tp:
                    t = tp.DocumentRange.GetText(-1)
                    if t and t.strip():
                        texts.append(t.strip())
                elif c.ControlTypeName in ("EditControl", "DocumentControl") and _value(c):
                    texts.append(_value(c))
                elif c.ControlTypeName == "TextControl" and c.Name:
                    texts.append(c.Name)
            except Exception:
                continue
        text = "\n".join(dict.fromkeys(texts))
        return text[-6000:] if text else "(no readable text in this window)"

    # ---- acting ----
    def _el(self, i: int) -> auto.Control:
        c = self._els.get(int(i))
        if c is None:
            raise KeyError(f"no element [{i}] in the latest app state")
        return c

    def click_name(self, name: str, double: bool = False) -> str:
        """Click an element by its name (as remembered from an earlier task), without listing the app first."""
        w = self._current()
        want = name.lower().strip().strip("'\"")
        kind_want = ""
        m = re.match(r"(\w+) '(.+)'$", name.strip())
        if m:
            kind_want, want = m.group(1).lower(), m.group(2).lower()
        best = None
        for c, _ in auto.WalkControl(w, maxDepth=30) if w else []:
            n = (c.Name or "").strip().lower()
            if n and (n == want or (best is None and want in n)) and not c.IsOffscreen:
                if kind_want and not c.ControlTypeName.lower().startswith(kind_want):
                    continue
                best = c
                if n == want:
                    break
        if not best:
            return f"FAILED: no element named '{name}' here; read the state and click by id."
        self._els[0] = best
        return self.click(0, double)

    # ---- eyes, Filmora only (the user allowed pictures of Filmora's window and nothing else) ----
    def _filmora(self):
        w = self._current()
        if not w or ("filmora" not in _app_of(w).lower() and "filmora" not in (w.Name or "").lower()):
            return None
        return w

    def look(self, question: str) -> str:
        w = self._filmora()
        if not w:
            return "Refused: app_look works only on the Filmora window (other apps are read without pictures)."
        from . import filmora_eyes
        return filmora_eyes.look(w, question)

    def point_drag(self, x1, y1, x2, y2) -> str:
        if not self._filmora():
            return "Refused: app_drag works only in Filmora."
        from . import filmora_eyes
        return filmora_eyes.drag(x1, y1, x2, y2)

    def point_click(self, x, y, double=False) -> str:
        if not self._filmora():
            return "Refused: app_point_click works only in Filmora."
        from . import filmora_eyes
        return filmora_eyes.click(x, y, double)

    def app_name(self) -> str:
        w = self._window or self._current()
        return _app_of(w) if w else ""

    def label_of(self, i: int) -> str:
        c = self._els.get(int(i))
        return f'{c.ControlTypeName.replace("Control", "")} "{c.Name[:60]}"' if c else ""

    def click(self, i: int, double: bool = False) -> str:
        c = self._el(i)
        label = f"{c.ControlTypeName.replace('Control', '')} {c.Name[:50]!r}"
        if not double:
            for pid, act in ((auto.PatternId.InvokePattern, lambda p: p.Invoke()),
                             (auto.PatternId.TogglePattern, lambda p: p.Toggle()),
                             (auto.PatternId.SelectionItemPattern, lambda p: p.Select()),
                             (auto.PatternId.ExpandCollapsePattern, lambda p: p.Expand())):
                try:
                    p = c.GetPattern(pid)
                    if p:
                        act(p)
                        time.sleep(0.4)
                        return f"Clicked {label}"
                except Exception:
                    continue
        try:  # the app only reacts to a real click
            c.DoubleClick(simulateMove=False) if double else c.Click(simulateMove=False)
            time.sleep(0.4)
            return f"{'Double-clicked' if double else 'Clicked'} {label}"
        except Exception as e:
            return f"FAILED: could not click {label}: {e}"

    def type_into(self, i: int | None, text: str, enter: bool = False) -> str:
        if i:
            c = self._el(i)
            try:
                c.SetFocus()
            except Exception:
                c.Click(simulateMove=False)
            vp = None
            try:
                vp = c.GetPattern(auto.PatternId.ValuePattern)
            except Exception:
                pass
            if vp and not getattr(vp, "IsReadOnly", True) and c.ControlTypeName == "EditControl" and "\n" not in text:
                try:
                    vp.SetValue(text)
                    if enter:
                        auto.SendKeys("{Enter}", waitTime=0.05)
                    return f"Typed into {c.Name[:40]!r}"
                except Exception:
                    pass
        _paste_text(text)  # real typing via the clipboard: any language, any length
        if enter:
            time.sleep(0.1)
            auto.SendKeys("{Enter}", waitTime=0.05)
        return "Typed" + (" and pressed Enter" if enter else "")

    def keys(self, keys: str) -> str:
        """Keyboard shortcuts like 'ctrl+shift+p', 'alt+f4', 'enter', 'ctrl+s' (several separated by spaces)."""
        since = time.time()
        import keyboard
        for combo in keys.split():
            keyboard.send(combo.replace("control", "ctrl"))
            time.sleep(0.15)
        w = self._window
        if w and "filmora" in (w.Name or "").lower():
            ran = []
            for _ in range(6):  # Filmora writes its log a moment after acting
                time.sleep(0.4)
                ran = filmora_events(since)
                if ran or _file_dialog()[1] is not None:
                    break
            if _file_dialog()[1] is not None:
                ran = ["a file dialog opened (use app_pick_file)"]
            done = [r for r in ran if not r.startswith("(")]
            refused = [r.strip("()") for r in ran if r.startswith("(")]
            if done or refused:
                return (f"Pressed {keys}." + (f" Filmora confirms it ran: {', '.join(done)}." if done else "")
                        + (f" Not done: {'; '.join(refused)}." if refused else ""))
            return (f"Pressed {keys}, but Filmora's log shows no command ran (wrong panel in focus, a popup on top, or "
                    "nothing selected). Try another way, or tell the user it did not work.")
        if getattr(self, "_blind", False):
            return (f"Pressed {keys}. This app can't be read back, so it is not known whether it worked: tell the user "
                    "which shortcut you pressed, not that it is done.")
        return f"Pressed {keys}"

    # ---- terminal ----
    def _open_terminal(self, folder: str = "") -> str:
        cwd = folder or str(Path.home())
        subprocess.Popen(["powershell.exe", "-NoExit", "-NoLogo", "-Command",
                          "$Host.UI.RawUI.WindowTitle = 'Vani terminal'"],
                         cwd=cwd if Path(cwd).is_dir() else None, creationflags=subprocess.CREATE_NEW_CONSOLE)
        return self._wait_window("Vani terminal", 15)

    def run_command(self, command: str) -> str:
        """Type a command into the Vani terminal (opened if needed), press Enter, and read the output back."""
        w = self._find_window("Vani terminal")
        if not w:
            self._open_terminal()
            w = self._find_window("Vani terminal")
            if not w:
                return "FAILED: could not open a terminal."
        _bring_front(w)
        self._window = w
        ready = time.time() + 12
        while time.time() < ready and not re.search(r"PS [^\n>]*>\s*$", self._console_text(w)):
            time.sleep(0.3)  # a new PowerShell takes a moment to show its prompt
        before = self._console_text(w)
        _paste_text(command)
        auto.SendKeys("{Enter}", waitTime=0.05)
        last, stable_since, end = "", time.time(), time.time() + 60
        while time.time() < end:  # wait until the output stops changing (or the prompt is back)
            time.sleep(0.5)
            now = self._console_text(w)
            if now != last:
                last, stable_since = now, time.time()
            elif time.time() - stable_since > 1.5 and re.search(r"PS [^\n>]*>\s*$", now):
                break
        new = last[len(before):] if last.startswith(before[:200]) and len(last) >= len(before) else last[-3000:]
        return "Output:\n" + (new.strip()[-3000:] or "(no output)")

    @staticmethod
    def _console_text(w: auto.Control) -> str:
        for c, _ in auto.WalkControl(w, maxDepth=6):
            try:
                tp = c.GetPattern(auto.PatternId.TextPattern)
                if tp:
                    return "\n".join(l.rstrip() for l in tp.DocumentRange.GetText(-1).splitlines()).rstrip()
            except Exception:
                continue
        return ""


# ---- helpers ----
_SECRET_FILE = re.compile(r"(?:^|[\s\\/●•])(?:\.env(?!\.example)(?:\.[\w-]+)?|credentials[\w.-]*|secrets?[\w.-]*|"
                          r"id_rsa\w*|[\w.-]+\.(?:pem|key|pfx|p12|kdbx))(?:\s|$| -)", re.I)


def _secret_window(w: auto.Control) -> bool:
    """A window showing a secrets file (VS Code tab ".env - project - Visual Studio Code", Notepad…)."""
    return bool(_SECRET_FILE.search(w.Name or ""))

def _app_of(w: auto.Control) -> str:
    try:
        import win32process, win32api, win32con
        _, pid = win32process.GetWindowThreadProcessId(w.NativeWindowHandle)
        h = win32api.OpenProcess(win32con.PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        import win32process as wp
        return Path(wp.GetModuleFileNameEx(h, 0)).stem
    except Exception:
        return w.ClassName or "app"


def _bring_front(w: auto.Control) -> None:
    try:
        import win32gui, win32con
        h = w.NativeWindowHandle
        if win32gui.IsIconic(h):
            win32gui.ShowWindow(h, win32con.SW_RESTORE)
        try:
            win32gui.SetForegroundWindow(h)
        except Exception:  # Windows refuses focus changes from background apps: the Alt trick allows it
            import keyboard
            keyboard.send("alt")
            win32gui.SetForegroundWindow(h)
        time.sleep(0.3)
    except Exception:
        try:
            w.SetFocus()
        except Exception:
            pass


_FILMORA_LOGS = Path(os.environ.get("LOCALAPPDATA", "")) / "Wondershare" / "Wondershare Filmora"
_FILMORA_STAMP = re.compile(r"\]\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\.\d+T")


def filmora_events(since: float) -> list[str]:
    """What Filmora itself logged since `since` (its main log): commands it ran and media it imported.
    Filmora shows Vani no controls, so its log is how Vani checks that a shortcut actually did something."""
    try:
        logs = sorted(_FILMORA_LOGS.glob("*/log/APP@MAIN_*.log"), key=lambda p: p.stat().st_mtime)
        if not logs:
            return []
        with open(logs[-1], "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 200_000))
            tail = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    out, pending = [], None
    for line in tail:
        m = _FILMORA_STAMP.search(line)
        if not m or time.mktime(time.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")) < since - 1:
            continue
        k = re.search(r'SHORTCUT:ACTIVATED\] shortcutKey: "([^"]+)"', line)
        if k:
            if pending:
                out.append(f"({pending} is a Filmora shortcut but could not run here: select a clip or click the right panel first)")
            pending = k.group(1)
        c = re.search(r'SHORTCUT:TRIGGER\] commandId: "sccd(\w+)"', line)
        if c:
            out.append(re.sub(r"(?<!^)(?=[A-Z])", " ", c.group(1)).lower())
            pending = None
        elif "importFinished" in line:
            out.append("media imported")
    if pending:
        out.append(f"({pending} is a Filmora shortcut but could not run here: select a clip or click the right panel first)")
    return list(dict.fromkeys(out))


def _file_dialog():
    """The open Open/Save/Import dialog (a standard Windows dialog, in any app) and its File name box."""
    import win32gui
    found = []

    def keep(h, _):
        if win32gui.IsWindowVisible(h) and win32gui.GetClassName(h) == "#32770":
            found.append(h)
    win32gui.EnumWindows(keep, None)
    for h in found:
        try:
            d = auto.ControlFromHandle(h)
            for c, _ in auto.WalkControl(d, maxDepth=12):
                if c.ControlTypeName == "EditControl" and (c.Name or "").lower().startswith("file name"):
                    return d, c
        except Exception:
            continue
    return None, None


def _popups(w) -> list[tuple[int, str, int, int]]:
    """Visible windows owned by app window w (popups, update offers, dialogs): (hwnd, title, width, height).
    Readable dialogs (file pickers, message boxes) are left out: those show up as elements."""
    import win32gui, win32con
    try:
        owner = win32gui.GetAncestor(w.NativeWindowHandle, 3)  # GA_ROOTOWNER: the main window, even if w is the popup
    except Exception:
        return []
    out = []

    def keep(h, _):
        if win32gui.IsWindowVisible(h) and win32gui.GetWindow(h, win32con.GW_OWNER) == owner:
            cls = win32gui.GetClassName(h)
            if cls == "#32770" or cls.endswith(("ToolSaveBits", "PopupSaveBits")):  # readable dialog / tooltip, menu
                return
            l, t, r, b = win32gui.GetWindowRect(h)
            if r - l > 150 and b - t > 100:
                out.append((h, win32gui.GetWindowText(h), r - l, b - t))
    try:
        win32gui.EnumWindows(keep, None)
    except Exception:
        pass
    return out


def _resolve_path(target: str) -> Path | None:
    """A full path as given, or a file/folder with that name in the usual places (home, project drives)."""
    p = Path(os.path.expandvars(os.path.expanduser(target.strip().strip('"'))))
    if p.is_absolute():
        return p if p.exists() else None
    roots = [Path.home(), Path.home() / "Documents", Path.home() / "Desktop", Path.cwd(), Path.cwd().parent]
    roots += [Path(f"{d}:\\") for d in "DEFG" if Path(f"{d}:\\").exists()]
    for root in roots:
        if (root / p).exists():
            return root / p
    want = p.name.lower()
    for root in roots:  # two levels down: E:\projects\<name>
        try:
            for a in root.iterdir():
                if a.name.lower() == want:
                    return a
                if a.is_dir() and not a.name.startswith((".", "$")):
                    for b in a.iterdir():
                        if b.name.lower() == want:
                            return b
        except OSError:
            continue
    return None


_START_APPS: list[tuple[str, str]] = []


def _start_apps() -> list[tuple[str, str]]:
    """(name, AppID) of every app in the Start menu, as Windows lists them (Get-StartApps)."""
    if not _START_APPS:
        try:
            out = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                                  "Get-StartApps | ForEach-Object { $_.Name + '|' + $_.AppID }"],
                                 capture_output=True, text=True, timeout=20,
                                 creationflags=subprocess.CREATE_NO_WINDOW).stdout
            _START_APPS.extend(tuple(l.split("|", 1)) for l in out.splitlines() if "|" in l)
        except Exception:
            pass
    return _START_APPS


def list_apps() -> list[str]:
    skip = re.compile(r"uninstall|readme|help|documentation|release notes|web ?site|manual|license|faq", re.I)
    return sorted({n for n, _ in _start_apps() if not skip.search(n)}, key=str.lower)


def _find_start_app(name: str) -> tuple[str, str] | None:
    want = name.lower().strip()
    apps = _start_apps()
    for n, i in apps:
        if n.lower() == want:
            return n, i
    hits = [(n, i) for n, i in apps if want in n.lower() and "uninstall" not in n.lower()]
    if hits:
        return min(hits, key=lambda a: len(a[0]))
    import difflib
    close = difflib.get_close_matches(want, [n.lower() for n, _ in apps], n=1, cutoff=0.75)
    return next(((n, i) for n, i in apps if close and n.lower() == close[0]), None)


def _find_shortcut(name: str) -> Path | None:
    want = name.lower()
    best = None
    for root in START_MENUS:
        for p in root.rglob("*.lnk"):
            stem = p.stem.lower()
            if stem == want:
                return p
            if want in stem and "uninstall" not in stem and (best is None or len(p.stem) < len(best.stem)):
                best = p
    return best


def _value(c: auto.Control) -> str:
    try:
        p = c.GetPattern(auto.PatternId.ValuePattern)
        return (p.Value or "").replace("\n", " ") if p else ""
    except Exception:
        return ""


def _toggled(c: auto.Control) -> bool:
    try:
        return c.GetPattern(auto.PatternId.TogglePattern).ToggleState == 1
    except Exception:
        return False


def _selected(c: auto.Control) -> bool:
    try:
        return bool(c.GetPattern(auto.PatternId.SelectionItemPattern).IsSelected)
    except Exception:
        return False


def _paste_text(text: str) -> None:
    """Type text through the clipboard (fast, works for Hindi too), then put the old clipboard back."""
    import win32clipboard as cb
    old = None
    try:
        cb.OpenClipboard()
        try:
            old = cb.GetClipboardData(cb.CF_UNICODETEXT)
        except Exception:
            old = None
        cb.EmptyClipboard()
        cb.SetClipboardData(cb.CF_UNICODETEXT, text)
    finally:
        cb.CloseClipboard()
    auto.SendKeys("{Ctrl}v", waitTime=0.1)
    time.sleep(0.2)
    if old is not None:
        try:
            cb.OpenClipboard()
            cb.EmptyClipboard()
            cb.SetClipboardData(cb.CF_UNICODETEXT, old)
        finally:
            cb.CloseClipboard()
