"""Vani's on-screen overlay, always on top, at the top centre of the screen.

- a pill: pulsing orb + what Vani is doing + stop button
- an answer card: the pill grows to show Vani's written reply (Vani is silent by default)
- a question: Yes / No buttons for anything that needs the user's OK

It never takes keyboard focus, so it does not get in the way of the app Vani is driving.
"""
from __future__ import annotations

import math
import os
import time
from pathlib import Path

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PySide6.QtWidgets import QApplication, QWidget

ICON_PATH = Path(__file__).resolve().parent.parent / "assets" / "vani.png"
GLOW = {"listening": "#DC2626", "working": "#2563EB", "speaking": "#7C3AED", "asking": "#F59E0B", "idle": "#4F46E5"}
BG = QColor(17, 24, 39, 232)


class StatusPill(QWidget):
    stop_clicked = Signal()
    answered = Signal(bool)  # Yes / No buttons

    H = 56       # header row height
    ORB = 40
    MAX_W = 760  # widest the card grows for long answers
    MIN_CARD_W = 460
    PAD = 20

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
                         | Qt.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.font_ = QFont("Segoe UI", 13, QFont.DemiBold)
        self.body_font = QFont("Segoe UI", 13)
        self.you_font = QFont("Segoe UI", 12, QFont.Normal, True)
        self.btn_font = QFont("Segoe UI", 11, QFont.DemiBold)
        self.orb_img = QPixmap(str(ICON_PATH))
        self.mode, self.text, self.detail = "idle", "Vani", ""
        self.buttons: list[tuple[str, QRectF, bool]] = []
        self.phase = 0.0
        self.level = 0.0   # your voice level, 0..1, for the equalizer
        self._t = 0.0
        self._anim = QTimer(self, interval=33, timeout=self._tick)
        self._hide_timer = QTimer(self, singleShot=True, timeout=self.idle)

    # ---------------- public API ----------------
    def show_status(self, mode: str, text: str) -> None:
        """Only a short fixed label (Listening… / Working…): no step-by-step text."""
        label = {"listening": "Listening…", "speaking": "Speaking…"}.get(mode, "Working…")
        self._set(mode, label, "", buttons=False)

    SHOW_TEXT = os.environ.get("VANI_SHOW_TEXT", "on").lower() not in ("0", "off", "false", "no")

    def show_heard(self, text: str) -> None:
        """What you said, written under the orb (VANI_SHOW_TEXT=off hides it)."""
        if self.SHOW_TEXT and text.strip():
            self._set("listening", "Listening…", f"You: {text.strip()[-300:]}", buttons=False)
        else:
            self._set("working", "Working…", "", buttons=False)

    def show_answer(self, text: str) -> None:
        """Vani's reply, written on screen like a caption: no Notepad, nothing opened. It stays long enough
        to read (about 4 s plus 60 ms a character, at most 25 s), then she shrinks back to the orb."""
        if not (self.SHOW_TEXT and text.strip()):
            self.idle()
            return
        self._set("speaking", "Vani", text.strip()[:1200], buttons=False)
        linger = int(min(25000, 4000 + 60 * len(text)))
        self._answer_until = time.time() + linger / 1000
        self._hide_timer.start(linger)

    def set_level(self, v: float) -> None:
        """Microphone level while you talk (0..1): drives the equalizer around the orb."""
        self.level = max(float(v), self.level * 0.6)

    def idle(self) -> None:
        """Vani stays on screen all the time as a small orb, with no text."""
        self._set("idle", "", "", buttons=False)

    def ask(self, question: str) -> None:
        """A question with Yes / No buttons."""
        self._heard = ""
        self._set("asking", "Needs your OK", question, buttons=True)

    def done(self, linger_ms: int = 1500) -> None:
        if not self._want_buttons:
            left = int((getattr(self, "_answer_until", 0) - time.time()) * 1000)
            self._hide_timer.start(max(linger_ms, left))  # back to the small orb, after the reply was readable

    # ---------------- internals ----------------
    def _set(self, mode: str, text: str, detail: str, buttons: bool) -> None:
        self.mode = mode if mode in GLOW else "working"
        self.text, self.detail = text[:70], detail.strip()
        self._want_buttons = buttons
        self._hide_timer.stop()
        self._relayout()
        if not self.isVisible():
            self.show()
        self.raise_()
        self._anim.start()
        self.update()

    def _header_w(self) -> int:
        if not self.text:
            return self.H  # just the orb
        right = 12 + (2 * 64 + 8 if self._want_buttons else (24 if self._has_stop() else 0))
        return self._L() + self.ORB + 10 + QFontMetrics(self.font_).horizontalAdvance(self.text) + 14 + right

    def _L(self) -> float:
        return (self.H - self.ORB) / 2  # orb sits centred in the round end of the pill

    def _has_stop(self) -> bool:
        return self.mode in ("listening", "working", "speaking") and (not self.detail or self.detail.startswith("You: "))

    def _relayout(self) -> None:
        w = self._header_w()
        h = self.H
        self._body_rect = QRectF()
        if self.detail:
            fm = QFontMetrics(self.body_font)
            w = max(w, self.MIN_CARD_W, min(self.MAX_W, fm.horizontalAdvance(self.detail) + 2 * self.PAD))
            br = fm.boundingRect(QRect(0, 0, w - 2 * self.PAD, 4000), Qt.TextWordWrap, self.detail)
            self._body_rect = QRectF(self.PAD, self.H, w - 2 * self.PAD, br.height())
            h = int(self.H + br.height() + self.PAD)
            if self._want_buttons:
                h += 40
        self.buttons = []
        if self._want_buttons:
            y = h - 40 + 4 if self.detail else (self.H - 30) / 2
            x = w - 12 - 64
            self.buttons = [("No", QRectF(x, y, 64, 30), False), ("Yes", QRectF(x - 72, y, 64, 30), True)]
        screen = QApplication.primaryScreen().availableGeometry()
        if os.environ.get("VANI_ORB_POSITION", "top").lower() == "corner":
            # bottom-right corner, above the taskbar: never covers Chrome's tabs or address bar
            self.setGeometry(screen.right() - w - 18, screen.bottom() - h - 18, w, h)
        else:
            # top centre, just below the laptop camera: she looks at you while you talk (VANI_ORB_POSITION=top)
            self.setGeometry(screen.center().x() - w // 2, screen.top() + int(os.environ.get("VANI_ORB_TOP", "26")), w, h)

    def _tick(self) -> None:
        self.phase = (self.phase + 0.08) % (2 * math.pi)
        self._t += 0.033
        self.level *= 0.85
        if self.isVisible():
            self.update()
        else:
            self._anim.stop()

    def _stop_rect(self) -> QRectF:
        return QRectF(self.width() - 12 - 24, (self.H - 24) / 2, 24, 24)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        radius = self.H / 2 if self.height() <= self.H else 22
        path = QPainterPath()
        path.addRoundedRect(r, radius, radius)
        p.fillPath(path, BG)
        p.setPen(QPen(QColor(255, 255, 255, 40), 1))
        p.drawPath(path)

        # orb: a heartbeat when idle, breathing while working, an equalizer while you talk
        cx, cy = self._L() + self.ORB / 2, self.H / 2
        t = self._t % 1.15
        beat = math.exp(-((t - 0.10) / 0.06) ** 2) + 0.6 * math.exp(-((t - 0.32) / 0.07) ** 2)  # lub-dub
        if self.mode == "idle":
            pulse, glow_a = 1.0 + 0.05 * beat, 70 + int(110 * beat)
        elif self.mode == "listening":
            pulse, glow_a = 1.0 + 0.04 * math.sin(self.phase * 2) + 0.10 * self.level, 120 + int(135 * self.level)
        else:
            pulse, glow_a = 1.0 + 0.05 * math.sin(self.phase), 130
        g = QColor(GLOW[self.mode])
        rad = self.ORB / 2
        glow = QRadialGradient(QPointF(cx, cy), rad * 1.45 * pulse)
        g.setAlpha(min(255, glow_a))
        glow.setColorAt(0.55, g)
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(cx, cy), rad * 1.45 * pulse, rad * 1.45 * pulse)
        if self.mode == "listening" or self.level > 0.05:  # equalizer bars around the orb, moving with your voice
            bars = 28
            bar_col = QColor(255, 255, 255, 210)
            for i in range(bars):
                a = 2 * math.pi * i / bars
                wobble = 0.5 + 0.5 * math.sin(i * 1.9 + self.phase * 4)
                ln = 1.5 + (2 + 6 * self.level) * wobble * (0.35 + self.level)
                r0 = rad * pulse + 1.5
                p.setPen(QPen(bar_col, 1.8, Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(cx + r0 * math.cos(a), cy + r0 * math.sin(a)),
                           QPointF(cx + (r0 + ln) * math.cos(a), cy + (r0 + ln) * math.sin(a)))
            p.setPen(Qt.NoPen)
        if not self.orb_img.isNull():  # the logo, filling a perfect circle, centred
            size = int(self.ORB * pulse)
            img = self.orb_img.scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            clip = QPainterPath()
            clip.addEllipse(QPointF(cx, cy), size / 2, size / 2)
            p.save()
            p.setClipPath(clip)
            p.drawPixmap(int(round(cx - img.width() / 2)), int(round(cy - img.height() / 2)), img)
            p.restore()

        # header text
        p.setPen(QColor("white"))
        p.setFont(self.font_)
        tx = self._L() + self.ORB + 10
        p.drawText(QRectF(tx, 0, self.width() - tx - 12, self.H), Qt.AlignVCenter | Qt.AlignLeft, self.text)

        # answer / question body
        if self.detail:
            p.setPen(QColor(229, 231, 235))
            p.setFont(self.body_font)
            p.drawText(self._body_rect, Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop, self.detail)

        # buttons
        if self.buttons:
            p.setFont(self.btn_font)
            for label, rect, yes in self.buttons:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("white") if yes else QColor(255, 255, 255, 40))
                p.drawRoundedRect(rect, 15, 15)
                p.setPen(QColor(17, 24, 39) if yes else QColor("white"))
                p.drawText(rect, Qt.AlignCenter, label)
        elif self._has_stop():
            s = self._stop_rect()
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("white"))
            p.drawEllipse(s)
            p.setBrush(QColor(17, 24, 39))
            p.drawRoundedRect(s.adjusted(8, 8, -8, -8), 1.5, 1.5)
        p.end()

    def mousePressEvent(self, e):
        pos = e.position()
        for _, rect, yes in self.buttons:
            if rect.adjusted(-4, -4, 4, 4).contains(pos):
                self.buttons = []
                self.answered.emit(yes)
                return
        if self._has_stop() and self._stop_rect().adjusted(-4, -4, 4, 4).contains(pos):
            self.stop_clicked.emit()

