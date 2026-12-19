"""Demo: shows the real overlay and real Chrome control with a scripted run (no AI key or microphone).

  python -m vani --demo
"""
from __future__ import annotations

import sys
import threading
import time

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication, QSystemTrayIcon

from .app import make_icon
from .config import load_config, make_browser
from .overlay import StatusPill


class _Bridge(QObject):
    status = Signal(str, str)
    answer = Signal(str)
    ask = Signal(str)
    done = Signal()
    quit = Signal()


def _script(b: _Bridge, answered: threading.Event, answer_box: list) -> None:
    def step(mode, text, secs):
        b.status.emit(mode, text)
        time.sleep(secs)

    step("idle", "Vani is ready. Press Ctrl+Alt+Space and speak", 2.5)
    step("listening", "Listening…", 2.5)
    step("working", "“Search the web for AWS Solutions Architect exam guide”", 2.0)

    browser = make_browser(load_config())
    step("working", "Opening Chrome", 0.1)
    browser.start()
    step("working", "Searching the web", 0.1)
    browser.navigate("https://www.google.com/search?q=AWS+Certified+Solutions+Architect+Associate+exam+guide")
    time.sleep(2.0)
    step("working", "Reading the page", 1.0)
    state = browser.state()
    links = [l for l in state.splitlines() if "link" in l and "aws.amazon.com" in l.lower()]
    time.sleep(1.0)
    step("working", "Scrolling", 0.1)
    browser.scroll("down")
    time.sleep(1.5)

    answered.clear()
    b.ask.emit("Should I open the official AWS exam guide page?")
    answered.wait(timeout=30)
    if answer_box and answer_box[0]:
        step("working", "Opening aws.amazon.com", 0.1)
        browser.navigate("https://aws.amazon.com/certification/certified-solutions-architect-associate/")
        time.sleep(2.5)
        msg = ("I opened the official AWS Solutions Architect Associate page. It covers the exam guide, "
               "the four exam domains and sample questions. Want me to turn the domains into a course outline?")
    else:
        msg = "Okay, I didn't open it. The search results are still in Chrome whenever you need them."
    browser.close()
    b.answer.emit(msg)
    time.sleep(12)
    b.quit.emit()


def main() -> int:
    app = QApplication(sys.argv)
    tray = QSystemTrayIcon(make_icon())
    tray.setToolTip("Vani (demo)")
    tray.show()
    pill = StatusPill()
    b = _Bridge()
    answered, box = threading.Event(), []
    b.status.connect(pill.show_status)
    b.answer.connect(pill.show_answer)
    b.ask.connect(pill.ask)
    b.quit.connect(app.quit)
    pill.answered.connect(lambda yes: (box.clear(), box.append(yes), answered.set()))
    pill.stop_clicked.connect(app.quit)
    QTimer.singleShot(300, lambda: threading.Thread(target=_script, args=(b, answered, box), daemon=True).start())
    return app.exec()
