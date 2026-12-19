"""The spending guard, tested offline (no Gemini calls, no money): python tests/budget_test.py

Replays today's real runaway (camera pictures piling up in the Live context) through the guard and checks
it would have reset the memory and then stopped, and that the Live setup always caps the context.
"""
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from vani import usage  # noqa: E402

fails = 0


def check(name, ok, detail=""):
    global fails
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))


usage.LOG = Path(tempfile.mkdtemp()) / "cost.csv"
usage._to_langfuse = lambda *a, **k: None  # offline
os.environ.update(VANI_DAILY_BUDGET="3", VANI_HOURLY_BUDGET="1", VANI_LIVE_HARD_TOKENS="40000")

# 1. a normal turn: fine
u = {"promptTokenCount": 2700, "responseTokenCount": 80}
c = usage.live_turn("gemini-4-live", u, "hi", "hello")
check("normal turn passes", usage.check_turn(u, c)[0] == "ok", f"${c:.4f}")

# 2. today's runaway turn: 101k camera + 115k text remembered -> reset the memory at once
u = {"promptTokenCount": 216000, "responseTokenCount": 300,
     "promptTokensDetails": [{"modality": "IMAGE", "tokenCount": 101000}, {"modality": "TEXT", "tokenCount": 115000}]}
c = usage.live_turn("gemini-4-live", u, "", "")
action, why = usage.check_turn(u, c)
check("runaway turn resets the context", action == "reset", why)

# 3. keep spending past the hourly cap -> stop, and waking is refused
for _ in range(4):
    c = usage.live_turn("gemini-4-live", u, "", "")
action, why = usage.check_turn(u, c)
check("hourly budget stops the conversation", action == "stop", why)
check("waking is refused while over budget", bool(usage.blocked()), usage.blocked())

# 4. yesterday's spending doesn't count today
yday = time.strftime("%Y-%m-%d", time.localtime(time.time() - 86400))
usage.LOG.write_text("time,model,audio_in,text_in,audio_out,text_out,usd\n"
                     f"{yday} 10:00:00,gemini-4-live,0,0,0,0,50.0\n", encoding="utf-8")
check("a new day starts with a fresh budget", usage.blocked() == "")

# 5. agent (GPT-6.3 Astra) calls count against the same budget
usage.LOG.write_text("time,model,audio_in,text_in,audio_out,text_out,usd\n", encoding="utf-8")
for _ in range(80):  # 80 decision steps of ~6k tokens
    usage.agent_call("gpt-6.3-astra", 6000, 100)
check("agent spending is counted", usage.spent() > 1.0, f"${usage.spent():.2f}")
check("agent spending trips the hourly budget", "hourly" in usage.blocked(), usage.blocked())

# 6. a job stops at its next step once a budget is used up (no decision call is made)
from vani.agent import Agent  # noqa: E402
a = Agent.__new__(Agent)
calls = []
a._complete_raw = lambda m: calls.append(1)
import threading, queue  # noqa: E401,E402
a.stop_event, a.inbox, a.history, a.max_steps, a.smart, a.smart_always = threading.Event(), queue.Queue(), [], 5, None, False
a.backends, a._main_failed_at, a.browser = [(None, "x")], 0.0, object()
try:
    ans = Agent.run.__wrapped__(a, "open notepad") if hasattr(Agent.run, "__wrapped__") else Agent.run(a, "open notepad")
except Exception as e:
    ans = f"(error {e})"
check("a job stops when over budget, without calling the AI", "budget" in str(ans) and not calls, str(ans)[:120])

# 7. the Live setup always carries the context cap
from vani.conversation import Conversation  # noqa: E402
conv = Conversation.__new__(Conversation)
conv.model, conv.voice, conv._handle = "gemini-4-live", "Kore", None
cw = conv._setup()["setup"].get("contextWindowCompression", {})
check("Live setup caps the remembered context",
      cw.get("triggerTokens", 0) > 0 and cw.get("slidingWindow", {}).get("targetTokens", 0) > 0, str(cw))

print(f"\n{'all passed' if not fails else f'{fails} failed'}")
sys.exit(1 if fails else 0)
