"""Debug test for Vani's event loop: several commands at once, each with its own agent and tab, in the
standalone test browser (never your own Chrome). Checks that parallel jobs both finish with their own
answers, that a follow-up goes into the task it is about, and that "stop N" stops only that task.

    .venv\\Scripts\\python.exe tests\\parallel_test.py
"""
from __future__ import annotations

import sys, threading, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from vani import app as vapp
from vani.config import load_config, resolve_models
from tests import standalone


class _Sig:
    def emit(self, *a): pass


class _Bridge:
    def __getattr__(self, name): return _Sig()


cfg = load_config()
resolve_models(cfg)
b = standalone.launch("chrome", fresh=True)
w = vapp.Worker(cfg, _Bridge())
w.speak = False
w.browser = b
w.agent = w._new_agent(0)
answers: dict[str, str] = {}
orig_reply = w._reply
w._reply = lambda text, block=False: answers.__setitem__(threading.current_thread().name, text)
peak = [0]
_start = w._start_task
w._start_task = lambda text: (_start(text), peak.__setitem__(0, max(peak[0], len(w.tasks))))
threading.Thread(target=lambda: [w._start_task(w.jobs.get()[1]) for _ in iter(int, 1)], daemon=True).start()


def wait_idle(limit=150):
    end = time.time() + limit
    time.sleep(1)
    while w.busy.is_set() and time.time() < end:
        time.sleep(0.5)
    return not w.busy.is_set()


results = []
# 1) two separate jobs at once
w._dispatch("open en.wikipedia.org/wiki/Python_(programming_language) and tell me who designed Python")
time.sleep(3)
w._dispatch("open news.ycombinator.com and tell me the title of the top story")
time.sleep(1)
both_running = peak[0] >= 2
ok = wait_idle()
a = list(answers.values())
tabs = [t.get("url", "") for t in b._call("tabs")["tabs"]]
results.append(("two jobs run at once", both_running and ok and len(a) == 2
                and any("guido" in x.lower() for x in a)
                and any("wikipedia" in u for u in tabs) and any("ycombinator" in u for u in tabs),
                f"running together={both_running}; answers={a}; tabs={tabs}"))

# 2) a follow-up goes into the running task, not a new one
answers.clear()
w._dispatch("open en.wikipedia.org/wiki/Main_Page and then search wikipedia for Ada Lovelace")
time.sleep(4)
n_before = len(w.tasks)
w._dispatch("actually search for Alan Turing instead")
time.sleep(1)
routed_in = len(w.tasks) == n_before == 1
wait_idle()
a = " ".join(answers.values()).lower()
results.append(("follow-up joins its task", routed_in and "turing" in a, f"one task={routed_in}; answer={a[:200]}"))

# 3) "stop task 1" stops only that one
answers.clear()
w._dispatch("open quotes.toscrape.com and read every page of quotes, one page at a time, up to page 10, then count the authors")
time.sleep(3)
w._dispatch("open example.com and tell me its heading")
time.sleep(2)
ids = sorted(w.tasks)
w._dispatch("stop the quotes task")
wait_idle()
a = list(answers.items())
results.append(("stop one, the other finishes", len(ids) == 2 and any("example domain" in v.lower() for _, v in a),
                f"tasks={ids}; answers={a}"))

for name, ok, info in results:
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {info[:400]}")
print("\nALL PASSED" if all(r[1] for r in results) else "\nSOME FAILED")
standalone.stop("chrome")
