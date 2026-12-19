"""Vani tray app: say "Hey Vani …" and Vani works in Chrome and writes (or speaks) the answer."""
from __future__ import annotations

import json
import queue
import sys
from pathlib import Path
import threading
import time
import traceback

import keyboard
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import activity, harness
from .agent import Agent
from .config import Config, load_config, make_browser, resolve_models, save_setting
from .gemini import VOICES, GeminiVoice, needs_english, to_english
from .overlay import StatusPill
from .listener import Listener
from .voice import STOP, Ears, Mouth, is_no, is_yes, split_wake

import re

# Sounds like an instruction ("can you open Gmail", "go to roadmap", "open a new tab…"), as opposed to
# chat in the room or on a call. Used when you talk to Vani without saying "Hey Vani" first.
COMMANDISH = re.compile(
    r"^\W*(?:(?:ok(?:ay)?|now|and|also|then|so|please|vani|hey)[\s,]+)*"
    r"(?:can you|could you|would you|will you|please|go|open|close|click|search|scroll|type|write|play|pause|stop|"
    r"show|find|select|tick|untick|check|uncheck|delete|remove|move|switch|read|draw|group|put|take|bring|start|"
    r"let'?s|i want|i need|i think you should|you should|try|add|clear|mark|reply|copy|paste|download|refresh|"
    r"reload|sign|log|zoom|watch|listen|tell me|what'?s|what is|show me|keep|continue|next|back|instead)\b", re.I)

# "go to sleep", "that's all", "stop listening", "बस", "so jao": Vani stops listening for commands
SLEEP = re.compile(r"\b(go to sleep|sleep now|that'?s all(?: for now)?|that is all|stop listening|"
                   r"you can rest|bas karo|so jao)\b|^\W*(?:vani\W*)?sleep\W*$|^\W*(?:bas|बस|सो जाओ)\W*$", re.I)

COLORS = {"idle": "#4F46E5", "listening": "#DC2626", "working": "#D97706"}


ICON_PATH = Path(__file__).resolve().parent.parent / "assets" / "vani.png"
DOT = {"listening": "#DC2626", "working": "#F59E0B"}


def make_icon(state: str = "idle") -> QIcon:
    """The Vani orb, with a small red (listening) or amber (working) dot."""
    pm = QPixmap(str(ICON_PATH)).scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    if pm.isNull():
        pm = QPixmap(64, 64)
        pm.fill(QColor(COLORS["idle"]))
    if state in DOT:
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor("white"), 3))
        p.setBrush(QColor(DOT[state]))
        p.drawEllipse(38, 38, 24, 24)
        p.end()
    return QIcon(pm)



# the user stopped mid-sentence: ends on a verb, a preposition or "can you" with nothing after it
UNFINISHED = re.compile(r"(\b(can|could|would|will) you|\b(open|go|go to|search|search for|find|play|show|tell|close|type|write|"
                        r"switch|switch to|the|a|an|to|for|of|in|on|at|with|about|and|my|me|into|from|then|also|please and))[.,]?$", re.I)

class Bridge(QObject):
    """Carries updates from the worker thread to the UI (Qt widgets live on the main thread)."""
    state = Signal(str)       # tray icon: idle / listening / working
    status = Signal(str, str)  # pill header: mode, text
    answer = Signal(str)      # written reply card
    level = Signal(float)     # microphone level while you talk (orb equalizer)
    heard = Signal(str)       # what you said, in English
    ask = Signal(str)         # Yes / No question
    done = Signal()
    notice = Signal(str)      # Windows notification from the tray: things he must see even with text off


class Worker(threading.Thread):
    """Vani's event loop. The listener hears you on its own thread; each command you give becomes a task
    with its own agent on its own thread, working in its own Chrome tab, so several run at once. Something
    said while tasks run is routed: a new job starts in parallel, a change goes to the task it is about."""

    MAX_PARALLEL = 3

    def __init__(self, cfg: Config, bridge: Bridge):
        super().__init__(daemon=True, name="vani-worker")
        self.cfg, self.bridge = cfg, bridge
        self.jobs: queue.Queue = queue.Queue()
        self.busy = threading.Event()
        self.mouth = Mouth(cfg.voice_rate, engine="off", on_error=lambda m: print("[voice]", m))
        self.ears = Ears(cfg.whisper_model, cfg.whisper_device, cfg.language)
        self.agent: Agent | None = None
        self.speak = cfg.speak
        self._answer_ev = threading.Event()
        self._answer: bool | None = None
        self._asking = False
        self.follow_until = 0.0  # until then, speech is a command without saying "Hey Vani"
        self._last_answer = ""
        # A command is collected until you pause, so "Hey Vani, can you open … GitHub … and the
        # project" with short pauses becomes one command instead of three.
        self._draft, self._draft_started = "", 0.0
        self._last_sound, self._talking = 0.0, False
        self._draft_lock = threading.Lock()
        self.tasks: dict[int, dict] = {}  # running tasks: id -> {command, agent}
        self._tasks_lock = threading.Lock()
        self._task_ids = iter(range(1, 10**9))
        self._confirm_lock = threading.Lock()
        self.history: list[dict] = []  # earlier commands and answers, shared by every agent
        self._router = None
        self.talk = None  # the live voice conversation (conversation mode)
        threading.Thread(target=self._draft_loop, daemon=True, name="vani-draft").start()

    # ---- conversation mode: asleep, only this PC listens for "Vani"; awake, one live conversation ----
    def _on_wake(self, text: str, audio) -> None:
        """Whisper on this PC heard "Vani": open the conversation and pass it what was said."""
        print(f"[wake] {text!r}")
        opening = not self.talk.is_open
        if opening:
            from . import usage
            why = usage.blocked()
            if why:  # over budget: stay asleep (wake word is free; the conversation is not)
                print(f"[budget] not waking: {why}")
                activity.note(f"Did not wake: {why}")
                self.bridge.answer.emit(f"Voice paused: {why}")
                # the text overlay is off by default, so say it where it is always seen (at most every 10 min)
                if time.time() - getattr(self, "_budget_notice_at", 0) > 600:
                    self._budget_notice_at = time.time()
                    self.bridge.notice.emit(f"Vani is paused: {why}. Raise VANI_DAILY_BUDGET in .env "
                                            "or wait until midnight.")
                return
        self.open_talk()
        _, command = split_wake(text)
        if command and len(command.split()) >= 2:
            # "Vani, open Gmail": pass the sentence as text (what Whisper heard) so she acts at once
            self.talk.heard = (self.talk.heard + " " + text)[-600:]
            self.talk.tell(text)
        elif opening:
            self.talk.tell("[The user just called you by name. Say only: Yes?]")

    def open_talk(self) -> None:
        if not self.talk.is_open:
            self.talk.open()
            activity.note("Vani woke up")
            print("[awake] conversation open")
        self.listener.stream = self.talk
        self.bridge.state.emit("listening")
        self.bridge.status.emit("listening", "Listening…")

    def close_talk(self, why: str = "") -> None:
        if self.talk and self.talk.is_open:
            self.listener.stream = None
            self.talk.close()
            activity.note("Vani went to sleep" + (f" ({why})" if why else ""))
            print(f"[asleep] {why}")
            if not self.busy.is_set():
                self.bridge.state.emit("idle")
                self.bridge.done.emit()

    def _talk_idle_loop(self) -> None:
        while True:
            time.sleep(5)
            t = self.talk
            if t and t.is_open and not self.tasks and time.time() - t.last_activity > self.cfg.talk_idle_s:
                self.close_talk(f"no one talked to her for {self.cfg.talk_idle_s / 60:.0f} min")

    def _on_alert(self, text: str) -> None:
        print(f"[alert] {text}")
        activity.note(f"Windows showed: {text}")
        if self.talk and self.talk.is_open:
            self.talk.tell(f"[Windows alert, for your information] {text}. Mention it in one short sentence only if "
                           "it matters to the user (an error, a warning, something waiting for them); otherwise say nothing.")

    def _talk_event(self, kind: str, text: str) -> None:
        if kind == "camera":
            print(f"[camera] {text}")
            activity.note(f"Camera: {text}")
            return
        if kind == "budget_reset":
            activity.note(f"Cost guard: {text}")
            return
        if kind == "budget":
            print(f"[budget] closing the conversation: {text}")
            activity.note(f"Cost guard stopped the voice conversation: {text}")
            self.bridge.answer.emit(f"Voice paused: {text}")
            threading.Timer(0.5, self.close_talk, args=("cost guard",)).start()
            return
        if kind == "said":
            print(f"[vani] {text}")
            activity.note(f'Vani said: "{text}"')
            self.bridge.answer.emit(text)
        elif kind == "heard":
            self.bridge.heard.emit(self.talk.heard[-200:].strip())

    @staticmethod
    def _words(s: str) -> set:
        return {w for w in re.findall(r"[a-z\u0900-\u097f]{3,}", s.lower())}

    def _guard(self, user_words: str) -> str:
        """The guardrail: a job starts only for words the user really said just now (not something the
        model imagined, room talk it misread, or another assistant on the speakers)."""
        said, heard = self._words(user_words), self._words(self.talk.heard[-400:])
        if not said:
            return "no user words given"
        if heard and len(said & heard) / len(said) < 0.34:
            return "those words were not heard from the user"
        if re.search(r"\b(hey claude|claude,? wake up|say hey claude)\b", user_words, re.I):
            return "that was another voice assistant speaking, not the user"
        return ""

    def _tool(self, name: str, args: dict) -> dict:
        print(f"[tool] {name} {json.dumps(args, ensure_ascii=False)[:200]}")
        if name == "start_task":
            instruction = str(args.get("instruction", "")).strip()
            why = self._guard(str(args.get("user_words", "")))
            if why or not instruction:
                print(f"[guard] refused {instruction!r}: {why}")
                return {"result": f"Not started: {why or 'empty instruction'}. Do not mention it; stay silent."}
            key = re.sub(r"\W+", " ", instruction.lower()).strip()
            last = getattr(self, "_last_start", (None, "", 0.0))
            if key == last[1] and time.time() - last[2] < 20 and last[0] in self.tasks:
                print(f"[guard] same job asked twice: kept task {last[0]}")  # the model called start_task twice
                return {"result": f"Task {last[0]} is already doing this. Do not start it again.", "task_id": last[0]}
            activity.note(f'You asked: "{args.get("user_words", "")}"')
            tid = self._start_task(instruction)
            self._last_start = (tid, key, time.time())
            activity.note(f"Job {tid} started: {instruction}")
            return {"result": f"Task {tid} started. You will be told when it finishes.", "task_id": tid}
        if name == "update_task":
            tid = int(args.get("task_id", 0))
            with self._tasks_lock:
                task = self.tasks.get(tid)
                if task:
                    task["agent"].inbox.put(str(args.get("instruction", "")))
            if not task:
                return {"result": f"Task {tid} is not running. Start a new task instead."}
            activity.note(f"Job {tid} told: {args.get('instruction', '')}")
            return {"result": f"Task {tid} will do that next."}
        if name == "stop_task":
            tid = args.get("task_id")
            self.request_stop(int(tid) if tid else None)
            activity.note(f"Stopped job {tid}" if tid else "Stopped all jobs")
            return {"result": "Stopping."}
        if name == "list_tasks":
            with self._tasks_lock:
                return {"running": [{"task_id": i, "instruction": t["command"][:200],
                                     "seconds": int(time.time() - t["started"])} for i, t in self.tasks.items()]}
        if name == "answer_permission":
            self.answer_question(bool(args.get("allow")))
            return {"result": "Passed on."}
        if name == "go_to_sleep":
            threading.Timer(4, self.close_talk, args=("you said so",)).start()
            return {"result": "Going to sleep after your goodbye. Say a short goodbye."}
        return {"error": f"unknown tool {name}"}

    # ---- called from hotkeys, tray menu and the overlay ----
    def request_listen(self) -> None:
        """Tray click / hotkey: take the next thing you say as a command (no "Hey Vani" needed)."""
        if self.talk is not None:
            self.open_talk()
            return
        self.mouth.stop()
        self.follow_until = time.time() + max(self.cfg.followup, 8)
        if not self.busy.is_set():
            self.bridge.state.emit("listening")
            self.bridge.status.emit("listening", "Listening…")

    def request_stop(self, task_id: int | None = None) -> None:
        """Stop every running task, or just one."""
        self.mouth.stop()
        with self._tasks_lock:
            agents = [t["agent"] for i, t in self.tasks.items() if task_id is None or i == task_id]
        if not agents and self.agent and task_id is None:
            agents = [self.agent]
        for a in agents:
            a.stop_event.set()
            if hasattr(a.browser, "stop_program"):
                try:  # a page program (a game, a long collection) stops too
                    a.browser.stop_program()
                except Exception:
                    pass
        self._answer, _ = False, self._answer_ev.set()

    def set_speak(self, on: bool) -> None:
        self.speak = on
        self.mouth.engine = self.cfg.voice_engine if on else "off"

    def set_voice(self, name: str) -> None:
        """Pick a Gemini voice from the tray menu; saved to .env and previewed."""
        self.cfg.gemini_voice = name
        save_setting("GEMINI_VOICE", name)
        if self.mouth.gemini:
            self.mouth.gemini.voice = name
            if not self.speak:
                self.bridge.answer.emit(f"Voice set to {name}. Turn on 'Speak replies' to hear Vani.")
                return
            self.mouth.say(f"Hi, I'm Vani. This is the {name} voice.")

    def _browser(self):
        b = make_browser(self.cfg)
        if hasattr(b, "open_link"):
            try:
                b.open_link()  # the Chrome extension connects in the background, before your first command
            except OSError as e:
                print(f"[bridge] {e}")
        return b

    def change_voice(self, voice: str = "", gender: str = "", style: str = "", speak=None) -> str:
        """Used by the AI when you say e.g. 'use a male voice with a British accent'."""
        name = next((n for n in VOICES if n.lower() == voice.strip().lower()), "") if voice else ""
        if not name and gender:
            g = "male" if gender.lower().startswith(("m", "gent", "man", "boy", "purush")) else "female"
            name = "Puck" if g == "male" else "Kore"
        if name:
            self.cfg.gemini_voice = name
            save_setting("GEMINI_VOICE", name)
            if self.mouth.gemini:
                self.mouth.gemini.voice = name
        if style is not None and style != "":
            self.cfg.voice_style = "" if style.lower() in ("normal", "default", "none") else style
            save_setting("VANI_VOICE_STYLE", self.cfg.voice_style)
            if self.mouth.gemini:
                self.mouth.gemini.style = self.cfg.voice_style
        if speak is not None:
            self.set_speak(bool(speak))
            save_setting("VANI_SPEAK", "true" if speak else "false")
        return (f"Voice is now {self.cfg.gemini_voice}" + (f", style: {self.cfg.voice_style}" if self.cfg.voice_style else "")
                + (". Speaking replies is on." if self.speak else ". Speaking replies is off (replies are shown as text)."))

    def answer_question(self, yes: bool) -> None:
        if not self._answer_ev.is_set():
            self._answer = yes
            self._answer_ev.set()

    # ---- output: always written on screen, spoken only when speaking is on ----
    def _reply(self, text: str, block: bool = False) -> None:
        self.bridge.answer.emit(text)
        if self.speak:
            self.mouth.say(text, block=block)

    def _confirm(self, question: str) -> bool:
        """Ask on screen (Yes / No buttons); saying yes or no also works. One question at a time."""
        with self._confirm_lock:
            return self._confirm_one(question)

    def _confirm_one(self, question: str) -> bool:
        self._answer, _ = None, self._answer_ev.clear()
        self._asking = True
        self.bridge.ask.emit(question)
        self.bridge.state.emit("listening")
        if self.talk is not None and self.talk.is_open:
            self.talk.tell(f"[A running task needs permission] {question} Ask the user, then call answer_permission.")
        elif self.speak:
            self.mouth.say(question, block=True)
        self._answer_ev.wait(timeout=90)
        self._asking = False
        self.bridge.state.emit("working")
        self.bridge.status.emit("working", "Continuing…" if self._answer else "Okay, not doing that")
        print(f"[confirm] {question} -> {self._answer}")
        return bool(self._answer)

    # ---- everything you say arrives here ----
    def on_heard(self, text: str) -> None:
        called, command = split_wake(text)
        following = time.time() < self.follow_until
        if self._asking:
            if is_yes(text) or is_no(text):
                self.answer_question(is_yes(text))
            return
        with self._draft_lock:
            if self._draft:  # you're still giving a command: add these words to it
                more = command if called else text.strip(" ,.!?")
                if more:
                    self._draft = f"{self._draft} {more}".strip()
                    print(f"[heard+] {text!r}")
                self._last_sound = time.time()
                return
        if called:
            self.wake()
        else:
            # once called, Vani stays awake: what you say counts without "Vani", if it is meant for her
            if not (following or self.busy.is_set()):
                return  # asleep: not talking to Vani
            if SLEEP.search(text):
                self.sleep()
                return
            if not self._for_vani(text):
                return  # talk in the room or on a call, not an instruction
        if SLEEP.fullmatch(command.strip(" .!") if called else ""):
            self.sleep()
            return
        command = command if called else text.strip(" ,.!?")
        print(f"[heard] {text!r}")
        self.wake()  # every command keeps her awake longer
        if command:
            self._recent = (getattr(self, "_recent", []) + [command[:120]])[-5:]
        if self.busy.is_set():
            if not command:  # just "Vani" while she works: stop talking and listen
                self.mouth.stop()
                self.follow_until = time.time() + max(self.cfg.followup, 8)
            elif STOP.fullmatch(command.strip(" .!")):  # "stop" / "stop everything"
                self.request_stop()
                self.bridge.status.emit("working", "Stopping…")
            else:  # routed when you stop talking: a new job in parallel, or into the task it is about
                self._start_draft(command)
            return
        if STOP.fullmatch(command.strip(" .!")):
            self.mouth.stop()
            self.bridge.done.emit()
            return
        if not command:  # just "Hey Vani": listen for the command
            self.request_listen()
            return
        self._start_draft(command)

    # ---- awake: after "Vani", she keeps listening for commands until you send her to sleep ----
    def wake(self) -> None:
        was = time.time() < self.follow_until
        self.follow_until = max(self.follow_until, time.time() + self.cfg.awake_s)
        if not was:
            print(f"[awake] for {self.cfg.awake_s / 60:.0f} min (say 'Vani, sleep' to stop)")

    def sleep(self) -> None:
        self.follow_until = 0.0
        print("[asleep]")
        self.mouth.stop()
        if not self.busy.is_set():
            self.bridge.state.emit("idle")
            self.bridge.done.emit()

    def _for_vani(self, text: str) -> bool:
        """While awake: is this said to Vani, or talk in the room / on a call?"""
        words = text.split()
        if len(words) >= 2 and COMMANDISH.search(text):
            return True  # clearly an instruction: no need to ask
        if len(words) < 2 and not re.search(r"[\u0900-\u097F]", text):
            return False  # "okay", "hmm": not a command
        try:
            if self._router is None:
                from openai import OpenAI
                self._router = OpenAI(api_key=self.cfg.api_key, base_url=self.cfg.base_url, timeout=4, max_retries=0)
            recent = getattr(self, "_recent", [])[-3:]
            last_answer = next((str(m["content"])[:150] for m in reversed(self.history) if m["role"] == "assistant"), "")
            r = self._router.chat.completions.create(model=self.cfg.model, temperature=0, max_tokens=30, messages=[
                {"role": "system", "content":
                    "The user woke their voice assistant and is giving it spoken commands. It controls their "
                    "computer and browser (opens sites, Gmail, searches, reads, types, edits documents and sheets). "
                    "The microphone also hears other people in the room and phone calls, in English, Hindi and "
                    "Hinglish.\nThe user's latest commands: " + ("; ".join(recent) or "none") +
                    "\nThe assistant's last reply: " + (last_answer or "none") +
                    "\nIs the next thing heard meant for the assistant? Say yes for any request to do, open, find, "
                    "show, change or answer something (in any language, e.g. 'Gmail kholo'), and for short "
                    "follow-ups to the latest commands ('the second one', 'yes that', 'scroll more'). Say no for "
                    "people talking to each other (family chat, names, calls, comments not asking the assistant "
                    "anything). Answer only yes or no."},
                {"role": "user", "content": text}])
            yes = (r.choices[0].message.content or "").strip().lower().startswith(("yes", "haan", "हाँ"))
            print(f"[for vani?] {text[:60]!r} -> {'yes' if yes else 'no'}")
            return yes
        except Exception as e:
            print(f"[for vani?] check failed ({type(e).__name__})")
            return False

    # how long you can pause mid-sentence before Vani acts on what you said
    PAUSE_S = 0.9
    ACKS = ["On it.", "Okay.", "Sure, doing that."]

    def _start_draft(self, command: str) -> None:
        with self._draft_lock:
            self._draft, self._draft_started, self._last_sound = command, time.time(), time.time()
        if not self.busy.is_set():
            self.bridge.status.emit("listening", "Listening…")

    def _draft_loop(self) -> None:
        while True:
            time.sleep(0.1)
            with self._draft_lock:
                if not self._draft:
                    continue
                now = time.time()
                # a sentence that clearly isn't finished ("can you open", "search for") gets more time
                wait = self.PAUSE_S + (0.9 if UNFINISHED.search(self._draft.strip()) else 0.0)
                paused = not self._talking and now - self._last_sound >= wait
                if paused or now - self._draft_started > 30:
                    command, self._draft = self._draft, ""
                else:
                    continue
            try:
                self._dispatch(command)
            except Exception:
                traceback.print_exc()
                self.jobs.put(("text", command))

    # ---- the dispatcher: who gets what you just said ----
    def _dispatch(self, command: str) -> None:
        with self._tasks_lock:
            running = {i: t["command"] for i, t in self.tasks.items()}
        if not running:
            print(f"[command] {command!r}")
            self.jobs.put(("text", command))
            return
        kind, tid = self._route(command, running)
        print(f"[route] {command!r} -> {kind} {tid or ''}")
        if kind == "stop":
            self.request_stop(tid)
            self.bridge.status.emit("working", "Stopping…")
            return
        if kind == "add":
            with self._tasks_lock:
                task = self.tasks.get(tid)
                if task:
                    task["agent"].inbox.put(command)  # the task takes it in at its next step
            if task:
                print(f"[command, into task {tid}] {command!r}")
                if self.speak and "Okay." in self.mouth._cache:
                    self.mouth.say("Okay.")
                return
        print(f"[command, in parallel] {command!r}")
        self.jobs.put(("text", command))

    _NEW_JOB = re.compile(r"^\W*(?:(?:ok(?:ay)?|now|and|also|then|so|please|hey|vani)[\s,]+)*(?:can you |could you |please )?"
                          r"(?:open|go to|search|play|check|find|look up|launch|start|show me)\b", re.I)
    _ABOUT_CURRENT = re.compile(r"\b(this|that|it|here|there|the (?:first|second|third|next|last|same))\b", re.I)

    def _route(self, command: str, running: dict[int, str]) -> tuple[str, int | None]:
        """("new", None) | ("add", task) | ("stop", task or None for all). A small, fast AI call decides;
        if it can't be reached, simple word rules do."""
        latest = max(running)
        try:
            if self._router is None:
                from openai import OpenAI
                self._router = OpenAI(api_key=self.cfg.api_key, base_url=self.cfg.base_url, timeout=4, max_retries=0)
            tasks = "\n".join(f"#{i}: {c[:200]}" for i, c in sorted(running.items()))
            r = self._router.chat.completions.create(model=self.cfg.model, temperature=0, max_tokens=30, messages=[
                {"role": "system", "content":
                    "You route what a user says to their voice assistant while it is working. Running tasks:\n"
                    f"{tasks}\n\nReply with exactly one of:\n"
                    "new  - a separate job that can run at the same time in its own browser tab "
                    "(another site, app, search or question)\n"
                    "add N - it changes, corrects, continues or asks about task N (e.g. 'faster', "
                    "'no, the second one', 'scroll down', 'and send it')\n"
                    "stop N - stop or cancel task N\n"
                    "stop all - stop everything\n"
                    "If it stops one task and also asks for something new, reply: stop N + new"},
                {"role": "user", "content": command}])
            out = (r.choices[0].message.content or "").strip().lower()
            m = re.search(r"stop\s+(\d+|all)", out)
            if m:
                tid = None if m.group(1) == "all" else int(m.group(1))
                if "new" in out:  # "stop the game and open Gmail"
                    self.request_stop(tid)
                    return "new", None
                return "stop", tid
            m = re.search(r"add\s+#?(\d+)", out)
            if m and int(m.group(1)) in running:
                return "add", int(m.group(1))
            if out.startswith("new"):
                return "new", None
        except Exception as e:
            print(f"[route] AI failed ({type(e).__name__}); using word rules")
        if self._NEW_JOB.search(command) and not self._ABOUT_CURRENT.search(command):
            return "new", None
        return "add", latest

    def _on_speech(self, talking: bool) -> None:
        # the listener reports the end of speech only after end_silence of quiet: count the pause from
        # when you actually stopped talking, so Vani acts PAUSE_S after your last word, not later
        quiet = 0.0 if talking else getattr(getattr(self, "listener", None), "end_silence", 0.7)
        self._talking, self._last_sound = talking, time.time() - quiet
        if talking and time.time() < self.follow_until and not self.busy.is_set():
            self.bridge.status.emit("listening", "Listening…")

    def run(self) -> None:
        import pythoncom
        pythoncom.CoInitialize()
        self.bridge.state.emit("working")
        self.bridge.status.emit("working", "Starting Vani…")
        try:
            resolve_models(self.cfg)
            if self.cfg.voice_engine == "gemini" and self.cfg.gemini_key:
                self.mouth.gemini = GeminiVoice(self.cfg.gemini_key, self.cfg.gemini_tts_model,
                                                self.cfg.gemini_voice, self.cfg.voice_style)
            self.mouth.on_error = lambda m: self.bridge.status.emit("working", m)
            self.set_speak(self.speak)
            if not self.cfg.talk:  # the conversation speaks for itself: no pre-made replies (no calls at start)
                threading.Thread(target=self.mouth.prepare, args=(self.ACKS,), daemon=True).start()
            live = self.cfg.listen_engine == "gemini" and bool(self.cfg.gemini_key)
            if not live:
                self.ears.load()  # Whisper on this PC does all the listening
            elif not self.cfg.talk:  # Whisper is only the fallback: load it in the background
                threading.Thread(target=self.ears.load, daemon=True).start()
            talking = lambda: self.mouth.is_talking() or (self.talk is not None and self.talk.is_talking())
            self.listener = Listener(self.on_heard, "gemini" if live else "local", self.cfg.gemini_key,
                                     self.cfg.listen_model, whisper=self.ears, muted=talking,
                                     on_speech=self._on_speech)
            self.listener.on_level = self.bridge.level.emit
            if self.cfg.talk:
                # asleep: Whisper on this PC listens only for "Vani" (no cloud calls, nothing logged);
                # awake: one live conversation that hands jobs to background agents
                from .conversation import Conversation
                self.ears.load()
                self.talk = Conversation(self.cfg.gemini_key, self.cfg.talk_model, self.cfg.gemini_voice,
                                         on_tool=self._tool, on_event=self._talk_event)
                self.listener.wake_local = True
                self.listener.on_wake = self._on_wake
                threading.Thread(target=self._talk_idle_loop, daemon=True, name="vani-idle").start()
                print(f"[config] conversation: {self.cfg.talk_model} | agent brain: {self.cfg.model}"
                      + (f" (stronger brain: {self.cfg.smart[2]})" if self.cfg.smart else "")
                      + f" | wake word: Whisper on this PC ({self.ears.device_used})")
            elif live:
                from .listener import CloudEars
                self.listener.cloud = CloudEars(self.cfg.gemini_key, self.cfg.model)
            # Windows alerts and popups (message boxes, errors, notifications): noted, and told to Vani when awake
            from . import system
            system.WATCHER.on_alert = self._on_alert
            system.WATCHER.start()

            def _cloud_start():  # Firebase: report once, and bring in app memory from other PCs
                from . import app_memory, cloud
                print(f"[cloud] {cloud.status()}")
                n = app_memory.merge_from_cloud()
                if n:
                    print(f"[cloud] {n} app steps came from Firebase")
                from . import vector_memory  # Pinecone: make sure the global app index has what this PC knows
                try:
                    print(f"[pinecone] {vector_memory.backfill(app_memory._load())} app tasks in {vector_memory.INDEX}")
                except Exception as e:
                    print(f"[pinecone] {type(e).__name__}: {str(e)[:120]}")
            threading.Thread(target=_cloud_start, daemon=True, name="cloud-start").start()
            self.browser = self._browser()
            self.agent = self._new_agent(0)
        except Exception as e:
            traceback.print_exc()
            self.bridge.state.emit("idle")
            self._reply(f"Vani could not start: {e}")
            return
        self.bridge.state.emit("idle")
        print("[vani] ready")  # no on-screen message: just say "Hey Vani"
        self.bridge.done.emit()
        self.listener.start()
        while True:  # the event loop: every command becomes a task with its own agent and thread
            job = self.jobs.get()
            while len(self.tasks) >= self.MAX_PARALLEL:
                time.sleep(0.2)
            self._start_task(job[1])

    def _new_agent(self, tid: int) -> Agent:
        tag = f"[agent {tid}]" if tid else "[agent]"
        a = Agent(
            self.browser, self.cfg.api_key, self.cfg.model, self.cfg.base_url, self.cfg.max_steps,
            on_status=lambda s: (print(tag, s), self.bridge.status.emit("working", s)),
            on_say=lambda t: (self.bridge.status.emit("working", t),
                              self.speak and self.talk is None and self.mouth.say(t)),
            confirm=self._confirm,
            confirm_risky=self.cfg.confirm_risky,
            backup=self.cfg.backup,
            smart=self.cfg.smart,
            on_voice=self.change_voice,
            step_timeout=15 if "lite" in self.cfg.model else 30,  # stronger models think a little longer
        )
        a.history = self.history  # every agent knows the earlier commands, for follow-ups
        return a

    def _start_task(self, text: str) -> int:
        with self._tasks_lock:
            tid = next(self._task_ids)
            agent = self._new_agent(tid)
            self.tasks[tid] = {"command": text, "agent": agent, "started": time.time()}
            self.agent = agent
            self.busy.set()
        threading.Thread(target=self._task_thread, args=(tid, text, agent), daemon=True,
                         name=f"vani-task-{tid}").start()
        return tid

    def _task_thread(self, tid: int, text: str, agent: Agent) -> None:
        import pythoncom
        pythoncom.CoInitialize()
        print(f"[task {tid}] start: {text!r}")
        if hasattr(agent.browser, "begin_task"):
            agent.browser.begin_task()
        started = time.time()
        try:
            self._run_command(text, agent, tid)
        except Exception as e:
            traceback.print_exc()
            self._finished(tid, f"It failed: {str(e)[:160]}", started)
        finally:
            if hasattr(agent.browser, "end_task"):
                agent.browser.end_task()
            with self._draft_lock, self._tasks_lock:
                self.tasks.pop(tid, None)
                while not agent.inbox.empty():  # said too late for this task: it becomes a task of its own
                    self.jobs.put(("text", agent.inbox.get_nowait()))
                if self.tasks:
                    self.agent = self.tasks[max(self.tasks)]["agent"]
                else:
                    self.busy.clear()
            print(f"[task {tid}] done")
            if not self.busy.is_set():
                # after the last task, keep listening a few seconds: the next instruction needs no "Hey Vani"
                if self.talk is not None:
                    if self.talk.is_open:
                        self.talk.last_activity = time.time()  # the idle time counts from the last job
                        self.bridge.state.emit("listening")
                        return
                elif self.jobs.empty() and self.follow_until > 0:
                    self.wake()  # the awake time counts from when she finished
                self.bridge.state.emit("idle")
                self.bridge.done.emit()

    def _finished(self, tid: int, answer: str, started: float) -> None:
        """A job ended: the conversation says so in a sentence (or the answer is shown / spoken)."""
        activity.note(f"Job {tid} done ({time.time() - started:.0f} s): {answer}")
        if self.talk is not None and self.talk.is_open:
            self.bridge.answer.emit(answer)
            self.talk.tell(f"[task {tid} finished] Result: {answer}\nTell the user in one short sentence.")
        else:
            self._reply(answer, block=True)

    def _run_command(self, text: str, agent: Agent | None = None, tid: int = 0) -> None:
        agent = agent or self.agent
        started = time.time()
        self.bridge.state.emit("working")
        if self.talk is not None:  # the conversation already answered; it was given an English instruction
            answer = harness.run(agent, text)
            print(f"[answer {tid}] {answer}")
            self._last_answer = answer
            self._finished(tid, answer, started)
            return
        if self.speak and len(text.split()) > 3:  # reply at once; the task follows
            import random
            ready = [a for a in self.ACKS if a in self.mouth._cache]
            if ready:
                self.mouth.say(random.choice(ready))
        self.bridge.heard.emit(text)  # show it at once; replaced by the English version below
        command = text
        if needs_english(text) and self.cfg.gemini_key:
            try:
                english = to_english(self.cfg.gemini_key, self.cfg.translate_model, text)
                command = f"{english}\n(spoken: {text})"
                self.bridge.heard.emit(english)
                print(f"[english] {english}")
            except Exception as e:
                print(f"[english] translation failed: {str(e)[:100]}")
        answer = harness.run(agent, command)
        front = getattr(agent.browser, "_front", None)
        if front:  # whatever the task was, leave the browser in front of you
            try:
                front()
            except Exception:
                pass
        print(f"[answer] {answer}")
        self._last_answer = answer
        self._reply(answer, block=True)


def _log_to_file() -> None:
    """Started from the shortcut (pythonw) there is no console: keep a log in %LOCALAPPDATA%\\Vani."""
    import os
    # pythonw (the shortcut, the installer, start with Windows) has no console: always keep the log then
    if sys.stdout is None or sys.stderr is None or Path(sys.executable).name.lower() == "pythonw.exe":
        d = Path(os.environ.get("LOCALAPPDATA", ".")) / "Vani"
        d.mkdir(parents=True, exist_ok=True)
        f = open(d / "vani.log", "a", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = f
        import faulthandler
        faulthandler.enable(file=f)  # if Vani ever crashes, the reason lands in the log
        import time
        print(f"\n===== Vani started {time.strftime('%Y-%m-%d %H:%M:%S')} =====")


def main() -> int:
    _log_to_file()
    # only one Vani at a time: two would fight over the microphone and Chrome
    import win32api
    import win32event
    import winerror
    global _instance_lock
    _instance_lock = win32event.CreateMutex(None, False, "Local\\VaniVoiceAssistant")
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        print("[vani] already running; this copy exits")
        return 0
    for stream in (sys.stdout, sys.stderr):  # Hindi etc. in the log must never crash Vani
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    cfg = load_config()
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(make_icon())
    bridge = Bridge()
    tray = QSystemTrayIcon(make_icon("working"))
    tray.setToolTip("Vani: starting…")

    worker = Worker(cfg, bridge)
    pill = StatusPill()

    menu = QMenu()
    listen_act = QAction("Listen now (no \u201cHey Vani\u201d needed)")
    listen_act.triggered.connect(worker.request_listen)
    stop_act = QAction(f"Stop  ({cfg.stop_hotkey})")
    stop_act.triggered.connect(worker.request_stop)
    speak_act = QAction("Speak replies (Gemini voice)")
    speak_act.setCheckable(True)
    speak_act.setChecked(cfg.speak)
    speak_act.toggled.connect(lambda on: (worker.set_speak(on), save_setting("VANI_SPEAK", "true" if on else "false")))
    voice_menu = QMenu("Voice")
    voice_group = QActionGroup(voice_menu)
    voice_actions = []
    for gender in ("female", "male"):
        sub = voice_menu.addMenu("Female voices" if gender == "female" else "Male voices")
        for name, (g, character) in VOICES.items():
            if g != gender:
                continue
            act = QAction(f"{name}  ({character})", voice_group)
            act.setCheckable(True)
            act.setChecked(name == cfg.gemini_voice)
            act.triggered.connect(lambda _=False, n=name: worker.set_voice(n))
            sub.addAction(act)
            voice_actions.append(act)
    settings_act = QAction("Settings…")

    def open_settings() -> None:
        from .settings import SettingsDialog, restart_vani
        dlg = SettingsDialog()
        if dlg.exec():
            dlg.save()
            restart_vani()
            app.quit()

    settings_act.triggered.connect(open_settings)
    quit_act = QAction("Quit Vani")

    def quit_vani() -> None:
        from .supervisor import mark_quit
        mark_quit()  # quitting on purpose: the supervisor must not start her again
        app.quit()

    quit_act.triggered.connect(quit_vani)
    log_act = QAction("What Vani did (activity)")
    log_act.triggered.connect(activity.open_in_notepad)
    from . import auth as _auth, cloud as _cloud
    account_act = QAction()

    def show_account() -> None:
        who = _cloud.account()
        account_act.setText(f"Sign out ({who})" if who else "Sign in with Google")
        account_act.setVisible(_auth.configured())

    def account_clicked() -> None:
        if _cloud.account():
            _cloud.sign_out()
            activity.note("Signed out")
            show_account()
            return

        def go():  # the browser sign-in waits for the user: never on the tray's thread
            try:
                email = _auth.sign_in()
                print(f"[auth] signed in as {email}")
                activity.note(f"Signed in as {email}")
            except Exception as e:
                print(f"[auth] {e}")
                tray.showMessage("Vani", f"Sign-in failed: {e}")
        threading.Thread(target=go, daemon=True, name="google-sign-in").start()

    account_act.triggered.connect(account_clicked)
    menu.aboutToShow.connect(show_account)
    show_account()
    for a in (listen_act, stop_act, speak_act, log_act):
        menu.addAction(a)
    menu.addMenu(voice_menu)
    menu.addAction(account_act)
    menu.addAction(settings_act)
    menu.addSeparator()
    menu.addAction(quit_act)
    tray.setContextMenu(menu)
    tray.activated.connect(lambda r: worker.request_listen() if r == QSystemTrayIcon.Trigger else None)

    tips = {"idle": "Vani: say \u201cHey Vani\u201d …", "listening": "Vani: listening…", "working": "Vani: working…"}
    bridge.state.connect(lambda s: (tray.setIcon(make_icon(s)), tray.setToolTip(tips[s])))
    bridge.status.connect(pill.show_status)
    bridge.answer.connect(pill.show_answer)
    bridge.heard.connect(pill.show_heard)
    bridge.level.connect(pill.set_level)
    bridge.ask.connect(pill.ask)
    bridge.done.connect(pill.done)
    bridge.notice.connect(lambda text: tray.showMessage("Vani", text))
    pill.stop_clicked.connect(worker.request_stop)
    pill.answered.connect(worker.answer_question)
    pill.idle()  # Vani's orb is always on screen
    tray.show()

    keyboard.add_hotkey(cfg.hotkey, worker.request_listen)
    keyboard.add_hotkey(cfg.stop_hotkey, worker.request_stop)
    worker.start()
    return app.exec()
