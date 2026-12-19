"""Chrome control over the Chrome DevTools Protocol (CDP).

Vani runs Chrome with its own profile (Chrome refuses remote debugging on the
default profile), connects with Playwright, and describes each page to the AI as a
short numbered list of the visible clickable/typeable elements instead of a
screenshot.

All methods must be called from the thread that called start() (Playwright's
sync API is single-threaded).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
import urllib.parse
import urllib.request
from pathlib import Path

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, sync_playwright

CHROME_CANDIDATES = [
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Google/Chrome/Application/chrome.exe",
    Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
]
DEFAULT_PROFILE = Path(os.environ.get("LOCALAPPDATA", ".")) / "Vani" / "chrome-profile"
MAX_ELEMENTS = 150
READ_LIMIT = 8000

# Marks the visible interactive elements with data-vani-id and returns one line each.
_SNAPSHOT_JS = r"""
() => {
  const sel = 'a[href],button,input:not([type=hidden]),textarea,select,summary,' +
    '[role=button],[role=link],[role=tab],[role=menuitem],[role=checkbox],[role=radio],' +
    '[role=combobox],[role=textbox],[role=option],[role=switch],[contenteditable=""],[contenteditable=true]';
  document.querySelectorAll('[data-vani-id]').forEach(e => e.removeAttribute('data-vani-id'));
  const vw = window.innerWidth, vh = window.innerHeight;
  const out = []; let n = 0;
  for (const el of document.querySelectorAll(sel)) {
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    if (r.bottom < 0 || r.top > vh || r.right < 0 || r.left > vw) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || parseFloat(cs.opacity) === 0) continue;
    if (el.disabled) continue;
    const tag = el.tagName.toLowerCase();
    const type = (el.getAttribute('type') || '').toLowerCase();
    const role = el.getAttribute('role') ||
      (tag === 'a' ? 'link' : tag === 'textarea' ? 'textbox' : tag === 'input' ? (type || 'text') : tag);
    let label = el.getAttribute('aria-label') || el.innerText || el.getAttribute('placeholder') ||
      el.getAttribute('title') || el.getAttribute('alt') || el.getAttribute('name') || '';
    if (!label && tag === 'input' && (type === 'submit' || type === 'button')) label = el.value || '';
    if (!label) { const img = el.querySelector('img[alt]'); if (img) label = img.alt; }
    label = label.replace(/\s+/g, ' ').trim().slice(0, 80);
    let extra = '';
    const isText = (tag === 'textarea') || (tag === 'input' && !['checkbox','radio','submit','button','file','range','color'].includes(type));
    if (isText) {
      const v = (el.value || '').slice(0, 40);
      if (v) extra += ` value="${v}"`;
      const ph = el.getAttribute('placeholder');
      if (ph && ph.trim() !== label) extra += ` placeholder="${ph.slice(0, 40)}"`;
    }
    if (type === 'checkbox' || type === 'radio') extra += el.checked ? ' checked' : ' unchecked';
    // state of custom widgets (Gmail, Google apps, React UIs): ticked / selected / open / pressed
    const ac = el.getAttribute('aria-checked');
    if (ac !== null && type !== 'checkbox' && type !== 'radio') extra += ac === 'true' ? ' checked' : ac === 'mixed' ? ' partly-checked' : ' unchecked';
    if (el.getAttribute('aria-selected') === 'true') extra += ' selected';
    if (el.getAttribute('aria-pressed') === 'true') extra += ' pressed';
    const ae = el.getAttribute('aria-expanded');
    if (ae !== null) extra += ae === 'true' ? ' expanded' : ' collapsed';
    // a checkbox or button inside a list row: say which row it belongs to (e.g. which email)
    if (['checkbox', 'radio', 'switch', 'button'].includes(role)) {
      const row = el.closest('tr,[role=row],li,[role=listitem],[role=option]');
      if (row && row !== el) {
        const rt = (row.innerText || '').replace(/\s+/g, ' ').trim().slice(0, 70);
        if (rt && rt !== label) extra += ` (in row: "${rt}")`;
      }
    }
    if (tag === 'select' && el.selectedOptions.length) extra += ` selected="${el.selectedOptions[0].text.slice(0, 40)}"`;
    if (!label && !extra && (role === 'link' || role === 'div' || role === 'span')) continue;
    n++;
    el.setAttribute('data-vani-id', String(n));
    out.push(`[${n}] ${role} "${label}"${extra}`);
    if (n >= __MAX__) break;
  }
  return {
    title: document.title, url: location.href,
    scrollY: Math.round(window.scrollY),
    scrollMax: Math.max(0, Math.round(document.documentElement.scrollHeight - vh)),
    items: out,
  };
}
""".replace("__MAX__", str(MAX_ELEMENTS))

_READ_JS = r"""
() => {
  const root = document.querySelector('main') || document.body;
  return (root ? root.innerText : '').replace(/\n\s*\n+/g, '\n').trim();
}
"""


def find_chrome() -> Path:
    for p in CHROME_CANDIDATES:
        if p.is_file():
            return p
    raise FileNotFoundError("Google Chrome was not found. Install Chrome and try again.")


def _cdp_alive(port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/version", timeout=1) as r:
            return "webSocketDebuggerUrl" in json.loads(r.read())
    except Exception:
        return False


def _to_url(target: str) -> str:
    t = target.strip()
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", t) or re.match(r"^(about|data|chrome):", t):
        return t
    if " " not in t and "." in t:
        return "https://" + t
    return "https://www.google.com/search?q=" + urllib.parse.quote_plus(t)


class Browser:
    def __init__(self, port: int = 9222, profile_dir: Path | None = None):
        self.port = port
        self.profile_dir = Path(profile_dir or DEFAULT_PROFILE)
        self._pw = None
        self._browser = None
        self._ctx = None
        self.page: Page | None = None
        self._labels: dict[int, str] = {}

    # ---------- lifecycle ----------
    def start(self) -> None:
        if not _cdp_alive(self.port):
            self.profile_dir.mkdir(parents=True, exist_ok=True)
            subprocess.Popen(
                [
                    str(find_chrome()),
                    f"--remote-debugging-port={self.port}",
                    f"--user-data-dir={self.profile_dir}",
                    "--no-first-run",
                    "--no-default-browser-check",
                    "--start-maximized",
                ],
                creationflags=getattr(subprocess, "DETACHED_PROCESS", 0),
            )
            deadline = time.time() + 20
            while not _cdp_alive(self.port):
                if time.time() > deadline:
                    raise RuntimeError("Chrome did not open its debugging port in time.")
                time.sleep(0.3)
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.connect_over_cdp(f"http://127.0.0.1:{self.port}")
        self._ctx = self._browser.contexts[0] if self._browser.contexts else self._browser.new_context()
        self._ctx.on("page", self._on_new_page)
        pages = [p for p in self._ctx.pages if not p.url.startswith("devtools://")]
        self.page = pages[-1] if pages else self._ctx.new_page()

    def close(self) -> None:
        """Disconnect from Chrome (Chrome itself stays open for the user)."""
        try:
            if self._pw:
                self._pw.stop()
        finally:
            self._pw = self._browser = self._ctx = self.page = None

    def _on_new_page(self, page: Page) -> None:
        # A click that opens a new tab: follow it, as a person would.
        self.page = page

    def _active(self) -> Page:
        if self._ctx is None:
            self.start()
        if self.page is None or self.page.is_closed():
            pages = self._ctx.pages
            self.page = pages[-1] if pages else self._ctx.new_page()
        return self.page

    def _settle(self, page: Page, timeout: int = 5000, after_action: bool = False) -> None:
        if after_action:
            time.sleep(0.8)  # let a click/Enter start its navigation before we wait for it
            page = self.page or page
        try:
            page.wait_for_load_state("domcontentloaded", timeout=timeout)
        except PlaywrightError:
            pass

    # ---------- perception ----------
    def state(self) -> str:
        page = self._active()
        data = None
        for _ in range(4):
            self._settle(page)
            try:
                data = page.evaluate(_SNAPSHOT_JS)
                break
            except PlaywrightError:
                time.sleep(0.5)  # page navigated mid-read; try again
        if data is None:
            return f"URL: {page.url}\n(The page is still loading.)"
        self._labels = {}
        for line in data["items"]:
            m = re.match(r"\[(\d+)\] (.*)", line)
            if m:
                self._labels[int(m.group(1))] = m.group(2)
        tabs = []
        for i, p in enumerate(self._ctx.pages):
            try:
                title = p.title()[:50]
            except PlaywrightError:
                title = "?"
            tabs.append(f"[{i}] {title}" + (" (active)" if p is page else ""))
        lines = [
            "Tabs: " + " | ".join(tabs),
            f"URL: {data['url']}",
            f"Title: {data['title']}",
            f"Scroll: {data['scrollY']} of {data['scrollMax']} px",
            "Visible interactive elements:" if data["items"] else "No interactive elements visible.",
            *data["items"],
        ]
        return "\n".join(lines)

    def label_of(self, element_id: int) -> str:
        return self._labels.get(int(element_id), "")

    def read_page(self) -> str:
        page = self._active()
        self._settle(page)
        text = page.evaluate(_READ_JS)
        if len(text) > READ_LIMIT:
            text = text[:READ_LIMIT] + "\n…(truncated; scroll and read again for more)"
        return text or "(The page has no readable text.)"

    # ---------- actions ----------
    def _el(self, element_id: int):
        loc = self._active().locator(f'[data-vani-id="{int(element_id)}"]')
        if loc.count() == 0:
            raise LookupError(f"Element {element_id} is not on the page any more; look at the new state.")
        return loc.first

    def navigate(self, target: str) -> str:
        page = self._active()
        url = _to_url(target)
        page.goto(url, wait_until="domcontentloaded", timeout=30000)
        page.bring_to_front()
        return f"Opened {page.url}"

    def click(self, element_id: int) -> str:
        page = self._active()
        self._el(element_id).click(timeout=7000)
        self._settle(page, after_action=True)
        return "Clicked."

    def type_text(self, element_id: int, text: str, press_enter: bool = False) -> str:
        el = self._el(element_id)
        if (el.get_attribute("type") or "").lower() == "password" or (el.get_attribute("autocomplete") or "").startswith("cc-"):
            return "Refused: Vani never types passwords or card details. Ask the user to type it."
        try:
            el.fill(text, timeout=5000)
        except PlaywrightError:
            el.click(timeout=5000)
            self._active().keyboard.type(text, delay=10)
        if press_enter:
            el.press("Enter")
            self._settle(self._active(), after_action=True)
        return "Typed." + (" Pressed Enter." if press_enter else "")

    def select_option(self, element_id: int, option: str) -> str:
        self._el(element_id).select_option(label=option, timeout=5000)
        return f"Selected {option}."

    def press_key(self, key: str) -> str:
        self._active().keyboard.press(key)
        return f"Pressed {key}."

    def scroll(self, direction: str = "down") -> str:
        page = self._active()
        w, h = page.evaluate("() => [window.innerWidth, window.innerHeight]")
        page.mouse.move(w / 2, h / 2)
        page.mouse.wheel(0, (h * 0.8) * (-1 if direction == "up" else 1))
        time.sleep(0.4)
        return f"Scrolled {direction}."

    def go_back(self) -> str:
        page = self._active()
        page.go_back(wait_until="domcontentloaded", timeout=15000)
        return "Went back."

    def new_tab(self, target: str = "") -> str:
        self._active()
        self.page = self._ctx.new_page()
        self.page.bring_to_front()
        return self.navigate(target) if target else "Opened a new tab."

    def switch_tab(self, index: int) -> str:
        pages = self._active().context.pages
        if not 0 <= index < len(pages):
            return f"There is no tab {index}."
        self.page = pages[index]
        self.page.bring_to_front()
        return f"Switched to tab {index}."
