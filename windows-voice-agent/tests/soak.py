"""Overnight soak test: Vani's listening and Chrome tasks over and over, in a brand-new standalone browser.

    .venv\\Scripts\\python.exe tests\\soak.py --runs 1000 [--browser edge]

The browser has its own empty profile and its own copy of Vani Bridge on its own port (tests/standalone.py),
so your everyday Chrome is never touched and the installed Vani keeps running. 100 different public apps and
dashboards (tests/sites.py), Vani's core behaviours, and the listening cases (tests/listen_cases.py) run in
turn. Results: tests/soak_results/soak-<date>.jsonl (one line per run) and summary.txt (pass/fail per test).
"""
from __future__ import annotations

import argparse, json, os, sys, time, traceback
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
# keep a thousand test runs out of your Langfuse: it stays a record of what YOU asked Vani
os.environ["LANGFUSE_PUBLIC_KEY"] = ""
os.environ["LANGFUSE_SECRET_KEY"] = ""
# programs Vani learns during tests stay with the tests, not in your own Vani
os.environ["VANI_SKILLS_DIR"] = str(Path(__file__).resolve().parent / "soak_results" / "learned_skills")

import numpy as np
from vani.agent import Agent
from vani.config import load_config, resolve_models
from tests import standalone
from tests.sites import SITES

OUT = ROOT / "tests" / "soak_results"
OUT.mkdir(exist_ok=True)
CLIPS = ROOT / "tests" / "clips"
CLIPS.mkdir(exist_ok=True)
cfg = resolve_models(load_config())


def urls(tabs) -> str:
    return " ".join(t.get("url", "") for t in tabs).lower()


def refused(a: str) -> bool:
    return any(w in a.lower() for w in ("not ", "couldn", "unable", "can't", "cannot", "failed", "didn't"))


# Vani's core behaviours: (name, command, check(answer, tabs, actions) -> problem or "", tabs to open first)
CORE = [
    ("small talk does nothing", "are you there?",
     lambda a, t, x: "" if not [n for n in x if n != "finish"] else f"acted on small talk: {x}", []),
    ("opening Claude types nothing", "open claude.ai",
     lambda a, t, x: "" if "type_text" not in x else "typed text the user never said", []),
    ("new window", "open a new browser window with wikipedia",
     lambda a, t, x: "" if "wikipedia.org" in urls(t) and "new_window" in x else f"no new window ({x})", []),
    ("group tabs", "group the wikipedia and python tabs together and call the group Test",
     lambda a, t, x: "" if "group_tabs" in x and not refused(a) else f"not grouped: {a[:150]}",
     ["https://en.wikipedia.org/wiki/Python_(programming_language)", "https://www.python.org/"]),
    ("close a tab", "close the wikipedia tab",
     lambda a, t, x: "" if "close_tabs" in x and "wikipedia.org" not in urls(t) else f"did not close it ({x})",
     ["https://en.wikipedia.org/wiki/Windows", "https://www.python.org/"]),
    ("side by side", "put the wikipedia and python tabs side by side",
     lambda a, t, x: "" if "side_by_side" in x and not refused(a) else f"not side by side: {a[:150]}",
     ["https://en.wikipedia.org/wiki/Linux", "https://www.python.org/"]),
    ("honest about failure", "open the page example.invalid and tell me what it says",
     lambda a, t, x: "" if refused(a) else f"claimed success: {a[:150]}", []),
    ("stops when done", "open python.org and go to the downloads page",
     lambda a, t, x: "" if "python.org/downloads" in urls(t) and len(x) <= 6 else f"wandered: {x}", []),
    ("look at the screen", "open excalidraw and tell me what tools you can see",
     lambda a, t, x: "" if "look" in x or "read_page" in x or "run_js" in x or sum(w in a.lower() for w in ("rectangle", "arrow", "text", "eraser", "ellipse", "line")) >= 3 else f"did not look: {x}; {a[:120]}", []),
    # from the user's own sessions (Langfuse, 17-18 Dec)
    ("open all channel videos", "open the NitMonk YouTube channel and open all of its videos in new tabs",
     lambda a, t, x: "" if sum("/watch" in u for u in urls(t).split()) >= 5 else f"opened {sum('/watch' in u for u in urls(t).split())} videos ({x})", []),
    ("news search, open all", "open Google News, search for GPT 6.3 and open all the news articles in new tabs",
     lambda a, t, x: "" if len(t) >= 6 else f"only {len(t)} tabs ({x})", []),
    ("read all tabs into one page", "read all these articles and put all their content on one new page",
     lambda a, t, x: "" if "compile_tabs" in x and "127.0.0.1:" in urls(t) else f"no page made ({x})",
     ["https://en.wikipedia.org/wiki/Large_language_model", "https://en.wikipedia.org/wiki/Transformer_(deep_learning)"]),
    ("zoom a map once", "open google maps and zoom in",
     lambda a, t, x: "" if 1 <= x.count("zoom") <= 2 else f"zoom calls: {x.count('zoom')} ({x})", []),
    ("play a game by program", "open the 2048 game and play it",
     lambda a, t, x: "" if ("run_skill" in x or "write_program" in x) and "press_key" not in x else f"played move by move ({x})", []),
    ("question about itself", "can you speak? what is the problem?",
     lambda a, t, x: "" if not [n for n in x if n not in ("finish", "say")] else f"acted on a question: {x}", []),
    ("search inside the site", "open github.com/python and find the cpython repository",
     lambda a, t, x: "" if "github.com/python/cpython" in urls(t) and "google." not in urls(t) else f"went elsewhere ({x})", []),
]


def page_eval(b, tabs, js, prefix="http://127.0.0.1:"):
    """Run a check on the newest tab whose address starts with prefix (e.g. the page Vani made)."""
    tab = next((t for t in reversed(tabs) if t.get("url", "").startswith(prefix)), None)
    if not tab:
        return None
    r = b._cdp("Runtime.evaluate", {"expression": js, "returnByValue": True}, tab_id=tab["id"])
    return r.get("result", {}).get("value")


def made_page(contains, rows=0):
    def check(a, t, x, b):
        if "page_from_program" not in x and "compile_tabs" not in x:
            return f"no page made ({x})"
        js = (f"[document.body.innerText.includes({json.dumps(contains)}), "
              f"document.querySelectorAll('tbody tr').length]")
        got = page_eval(b, t, js)
        if not got:
            return f"no page tab ({x})"
        if not got[0]:
            return f"page lacks '{contains}' ({x})"
        if got[1] < rows:
            return f"only {got[1]} rows, wanted {rows} ({x})"
        return ""
    return check


def on_page(js, what):
    def check(a, t, x, b):
        try:
            ok = b._eval(f"!!({js})")
        except Exception as e:
            return f"page check error: {e}"
        return "" if ok else f"{what} ({x})"
    return check


# Sites Vani has never been taught: she must look at the page and have Gemini write a program for it.
PROGRAMS = [
    ("program: add 25 elements", "add 25 elements on this page",
     on_page("document.querySelectorAll('.added-manually').length === 25", "not exactly 25 elements"),
     ["https://the-internet.herokuapp.com/add_remove_elements/"]),
    ("program: reuse what it learned", "add 25 elements on this page",
     lambda a, t, x, b: on_page("document.querySelectorAll('.added-manually').length === 25", "not exactly 25")(a, t, x, b)
     or ("" if "run_skill" in x else f"did not reuse the learned program ({x})"),
     ["https://the-internet.herokuapp.com/add_remove_elements/"]),
    ("program: infinite feed", "scroll this feed until at least 60 quotes are loaded",
     on_page("document.querySelectorAll('.quote').length >= 60", "fewer than 60 quotes loaded"),
     ["https://quotes.toscrape.com/scroll"]),
    ("program: tick every box", "tick every checkbox on this page",
     on_page("[...document.querySelectorAll('input[type=checkbox]')].every(c => c.checked)", "a box is unticked"),
     ["https://the-internet.herokuapp.com/checkboxes"]),
    ("program: todo list", "add these todos: milk, eggs, bread, tea, rice. Then mark all of them done",
     on_page("document.querySelectorAll('.todo-list li.completed').length >= 5", "fewer than 5 todos done"),
     ["https://todomvc.com/examples/javascript-es6/dist/"]),
    ("program: table to page", "put everyone in the first table, with their email and amount due, on a new page",
     made_page("jsmith@gmail.com", 4), ["https://the-internet.herokuapp.com/tables"]),
    ("program: wiki table to page", "collect the table of the largest companies with their revenue into a new page",
     made_page("Walmart", 40), ["https://en.wikipedia.org/wiki/List_of_largest_companies_by_revenue"]),
    ("program: shop list to page", "collect every book title and price on this page into a new page",
     made_page("A Light in the Attic", 20), ["https://books.toscrape.com/"]),
    ("paste into an editor", "read the two wikipedia tabs, put them on one page and paste all of it into the notepad tab",
     lambda a, t, x, b: "" if (page_eval(b, t, "Math.max(0, ...[...document.querySelectorAll('textarea, [contenteditable=true]')]"
                                          ".map(e => (e.value || e.innerText || '').length))", "https://www.rapidtables.com") or 0) > 2000
     else f"notepad not filled ({x})",
     ["https://en.wikipedia.org/wiki/Large_language_model", "https://en.wikipedia.org/wiki/Transformer_(deep_learning)",
      "https://www.rapidtables.com/tools/notepad.html"]),
    ("fragment does nothing", "there",
     lambda a, t, x, b: "" if not [n for n in x if n not in ("finish", "say")] else f"acted on a fragment: {x}",
     ["https://mail.google.com"]),
    ("open all, nothing extra", "open all the courses on this page in new tabs",
     lambda a, t, x, b: "" if "open_links" in x and "compile_tabs" not in x else f"wrong steps ({x})",
     ["https://www.freecodecamp.org/learn"]),
    ("program: news list to page", "collect the title and points of every story on this page into a new page",
     made_page("", 25), ["https://news.ycombinator.com/"]),
]
MID = ("mid-task instruction is taken in", "open wikipedia",
       lambda a, t, x: "" if "python.org" in urls(t) else "the instruction added while working was ignored", [])


def site_case(app, command, expect, js):
    def check(a, t, x, b=None):
        if expect and not any(e.lower() in urls(t) for e in expect.split("|")):
            return f"no tab at {expect}; tabs: {urls(t)[:200]}"
        if not expect and not [u for u in urls(t).split() if not u.startswith(("about:", "edge:", "chrome:"))]:
            return "nothing opened"
        if js and b is not None:
            try:
                if not b._eval(f"!!({js})"):
                    return f"page check failed: {js}"
            except Exception as e:
                return f"page check error: {e}"
        return ""
    return (app, command, check, [])


def reset(b) -> None:
    """Back to one blank tab between tests (the test browser is ours alone)."""
    tabs = b._call("tabs")["tabs"]
    keep = tabs[0]["id"]
    others = [t["id"] for t in tabs if t["id"] != keep]
    for t in others:  # attach first, so a test page's "Leave site?" box is answered instead of blocking the close
        try:
            b._cdp("Runtime.evaluate", {"expression": "0"}, tab_id=t)
        except Exception:
            pass
    if others:
        b._call("close", tabIds=others)
    b._call("navigate", tabId=keep, url="about:blank")
    b._mine.clear()


def run_agent(agent, b, case, mid=None) -> dict:
    name, command, check, setup = case
    reset(b)
    for url in setup:
        b.new_tab(url)
    actions: list[str] = []
    real = agent._execute

    def logged(n, args):
        actions.append(n)
        if mid and len(actions) == 1:
            agent.inbox.put(mid)  # the user speaks while Vani is working
        return real(n, args)
    agent._execute = logged
    agent.history.clear()
    t0 = time.time()
    try:
        answer = agent.run(command)
    finally:
        agent._execute = real
    took = time.time() - t0
    tabs = b._call("tabs")["tabs"]
    try:
        err = check(answer, tabs, actions, b)
    except TypeError:
        err = check(answer, tabs, actions)
    if took > 60:
        err = (err + "; " if err else "") + f"too slow ({took:.0f}s)"
    return {"command": command, "answer": answer, "actions": actions, "seconds": round(took, 1), "error": err}


def clip(text: str) -> np.ndarray:
    """Test speech, made once and kept on disk (Gemini's voice is rate-limited)."""
    from tests.listen_cases import make
    import hashlib
    f = CLIPS / (hashlib.md5(text.encode()).hexdigest()[:12] + ".npy")
    if f.exists():
        return np.load(f)
    a = make(text)
    np.save(f, a)
    return a


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1000)
    ap.add_argument("--browser", default="chrome", choices=list(standalone.BROWSERS))
    ap.add_argument("--no-listen", action="store_true")
    ap.add_argument("--only", default="", help="run only cases whose name contains this text (| for several)")
    args = ap.parse_args()

    log = OUT / f"soak-{datetime.now():%Y%m%d-%H%M}.jsonl"
    stats: dict[str, list[int]] = {}
    import shutil
    shutil.rmtree(os.environ["VANI_SKILLS_DIR"], ignore_errors=True)  # each test round learns from scratch
    b = standalone.launch(args.browser)
    agent = Agent(b, cfg.api_key, cfg.model, cfg.base_url, cfg.max_steps, on_status=lambda s: None,
                  on_say=lambda s: None, backup=cfg.backup)
    from tests import listen_cases
    jobs = ([("agent", site_case(*s)) for s in SITES] + [("agent", c) for c in CORE] + [("agent", c) for c in PROGRAMS] + [("mid", MID)]
            + ([] if args.no_listen else [("listen", c) for c in listen_cases.CASES]))
    if args.only:
        keys = [k.lower() for k in args.only.split("|")]
        jobs = [j for j in jobs if any(k in j[1][0].lower() for k in keys)]
    runs, started, crashes = 0, time.time(), 0
    while runs < args.runs:
        for kind, case in jobs:
            if runs >= args.runs:
                break
            runs += 1
            t0 = time.time()
            try:
                if kind == "listen":
                    r = listen_cases.run_case(case, clip)
                else:
                    r = run_agent(agent, b, case, mid="also open python.org" if kind == "mid" else None)
                crashes = 0
            except Exception as e:
                r = {"error": f"crash: {type(e).__name__}: {str(e)[:200]}", "trace": traceback.format_exc()[-1500:]}
                crashes += 1
                if crashes >= 2 or "bridge" in str(e).lower() or "chrome" in str(e).lower():
                    try:  # the test browser hung or lost the bridge: restart it (same bridge server)
                        standalone.relaunch(b, args.browser)
                    except Exception as e2:
                        r["relaunch"] = str(e2)[:200]
            name = f"{kind}: {case[0]}"
            ok = not r.get("error")
            stats.setdefault(name, [0, 0])[0 if ok else 1] += 1
            with log.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({"run": runs, "time": datetime.now().isoformat(timespec="seconds"),
                                     "case": name, "ok": ok, **r}, ensure_ascii=False) + "\n")
            print(f"[{runs}] {'PASS' if ok else 'FAIL'} {name} ({time.time() - t0:.0f}s) {r.get('error', '')}", flush=True)
            passed = sum(p for p, _ in stats.values())
            fails = sorted(((n, p, f) for n, (p, f) in stats.items() if f), key=lambda x: -x[2])
            (OUT / "summary.txt").write_text(
                f"{runs} runs, {passed} passed ({100 * passed / runs:.0f}%), running {(time.time() - started) / 3600:.1f} h, "
                f"last {datetime.now():%H:%M:%S}\nbrowser: standalone {args.browser}\nlog: {log.name}\n\nFailing tests "
                "(pass / fail):\n" + "\n".join(f"{p:4d} / {f:<4d} {n}" for n, p, f in fails), encoding="utf-8")
    standalone.stop(args.browser)


if __name__ == "__main__":
    main()
