"""Offline checks of the LangGraph job harness (no AI, no cloud, no money): python tests/harness_test.py"""
import os
import sys
from pathlib import Path

os.environ.update({"VANI_PINECONE": "off", "FIREBASE_API_KEY": "", "LANGFUSE_PUBLIC_KEY": "", "LANGFUSE_SECRET_KEY": ""})
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from vani import harness, usage  # noqa: E402


class FakeAgent:
    def __init__(self, answers):
        self.answers, self.calls, self.history = list(answers), [], []

    def run(self, command, hint=""):
        self.calls.append((command, hint))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        self.history.append({"role": "assistant", "content": a})
        return a


ok = 0


def check(name, cond):
    global ok
    print(("PASS " if cond else "FAIL ") + name)
    ok += bool(cond)


usage.blocked = lambda: ""
a = FakeAgent(["Notepad has the text."])
check("graph is built with langgraph", harness.build(a) is not None)
check("a normal job returns the agent's answer", harness.run_graph(a, "write hello in notepad") == "Notepad has the text.")

a = FakeAgent([RuntimeError("network"), "Done on the second try."])
check("a crash gets exactly one retry", harness.run_graph(a, "open vs code") == "Done on the second try." and len(a.calls) == 2)

a = FakeAgent([RuntimeError("x"), RuntimeError("y"), "never"])
ans = harness.run_graph(a, "open filmora")
check("two crashes stop honestly, no third call", len(a.calls) == 2 and "error" in ans)

usage.blocked = lambda: "today's budget is used up"
a = FakeAgent(["should not run"])
ans = harness.run_graph(a, "open chrome")
check("budget blocked: no agent call at all", a.calls == [] and "budget" in ans)

s = harness.verify({"answer": "I couldn't find the file."})
check("verify marks an honest failure", s["outcome"] == "failed")
check("quick command skips the graph", not harness.is_big("open notepad") and not harness.is_big("volume to 40 percent"))
check("bigger job uses the graph", harness.is_big("research flights to Goa and then summarise them in notepad"))
usage.blocked = lambda: ""
a = FakeAgent(["Notepad is open."])
check("quick command answers straight from the agent", harness.run(a, "open notepad") == "Notepad is open." and a.calls == [("open notepad", "")])
print(f"{ok}/9 passed")
sys.exit(0 if ok == 9 else 1)
