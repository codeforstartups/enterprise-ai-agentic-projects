"""Vani's Settings window (tray menu → Settings…). Saves to .env and restarts Vani: no reinstall needed."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                               QGroupBox, QLabel, QLineEdit, QVBoxLayout)

from .config import ROOT, save_setting
from .gemini import VOICES

STARTUP = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" / "Vani.lnk"


def _env(name: str, default: str = "") -> str:
    return os.environ.get(name) or default


def _set_startup(on: bool) -> None:
    if on and not STARTUP.exists():
        pyw = Path(sys.executable).with_name("pythonw.exe")
        icon = ROOT / "assets" / "vani.ico"
        ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{STARTUP}');$s.TargetPath='{pyw}';"
              f"$s.Arguments='-m vani';$s.WorkingDirectory='{ROOT}';$s.IconLocation='{icon}';$s.Save()")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], creationflags=0x08000000)
    elif not on and STARTUP.exists():
        STARTUP.unlink()


class _Key(QLineEdit):
    """API key box: never shows the saved key; leave empty to keep it."""

    def __init__(self, saved: str):
        super().__init__()
        self.setEchoMode(QLineEdit.Password)
        self.setPlaceholderText(f"saved (…{saved[-4:]}) – paste a new key to replace" if saved else "paste your key")


class SettingsDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Vani settings")
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)

        # --- AI
        ai = QGroupBox("AI (brain)")
        f = QFormLayout(ai)
        self.gemini_key = _Key(_env("GEMINI_API_KEY"))
        self.openai_key = _Key(_env("OPENAI_API_KEY"))
        self.provider = QComboBox()
        self.provider.addItem("Gemini (OpenAI as backup)", "gemini")
        self.provider.addItem("OpenAI (Gemini as backup)", "openai")
        self.provider.setCurrentIndex(0 if _env("VANI_PROVIDER", "gemini") == "gemini" else 1)
        self.gemini_model = QComboBox()
        self.gemini_model.setEditable(True)
        self.gemini_model.addItems(["gemini-3.5-flash-lite", "gemini-3.8-flash", "auto"])
        self.gemini_model.setToolTip("gemini-3.5-flash-lite: fastest (about 1 s a step). "
                                     "gemini-3.8-flash: smarter for long tasks (about 2.5 s a step).")
        self.gemini_model.setCurrentText(_env("GEMINI_MODEL", "gemini-3.5-flash-lite"))
        self.openai_model = QComboBox()
        self.openai_model.setEditable(True)
        self.openai_model.addItems(["auto", "gpt-5.4-mini", "gpt-5.4"])
        self.openai_model.setCurrentText(_env("VANI_MODEL", "auto"))
        f.addRow("Gemini API key", self.gemini_key)
        f.addRow("OpenAI API key", self.openai_key)
        f.addRow("Main AI", self.provider)
        f.addRow("Gemini model (fast / smart)", self.gemini_model)
        f.addRow("OpenAI model", self.openai_model)
        lay.addWidget(ai)

        # --- Listening
        ls = QGroupBox("Listening")
        f = QFormLayout(ls)
        self.listen = QComboBox()
        self.listen.addItem("Gemini Live – fastest, any language (Hindi, English, Bhojpuri…)", "gemini")
        self.listen.addItem("Whisper on this PC – offline, English", "local")
        self.listen.setCurrentIndex(1 if _env("VANI_LISTEN") in ("local", "whisper") else 0)
        self.followup = QDoubleSpinBox()
        self.followup.setRange(0, 60)
        self.followup.setSuffix(" s")
        self.followup.setValue(float(_env("VANI_FOLLOWUP", "10")))
        f.addRow("Listen with", self.listen)
        f.addRow("Follow-up without “Hey Vani”", self.followup)
        lay.addWidget(ls)

        # --- Voice
        vo = QGroupBox("Vani's voice")
        f = QFormLayout(vo)
        self.speak = QCheckBox("Speak replies out loud (otherwise replies are shown as text)")
        self.speak.setChecked(_env("VANI_SPEAK", "false").lower() in ("1", "true", "yes", "on"))
        self.voice = QComboBox()
        for name, (g, character) in VOICES.items():
            self.voice.addItem(f"{name} – {g}, {character}", name)
        i = self.voice.findData(_env("GEMINI_VOICE", "Kore"))
        self.voice.setCurrentIndex(max(i, 0))
        self.style = QLineEdit(_env("VANI_VOICE_STYLE"))
        self.style.setPlaceholderText("e.g. Speak warmly with a friendly Indian English accent")
        f.addRow(self.speak)
        f.addRow("Voice", self.voice)
        f.addRow("Tone / accent", self.style)
        lay.addWidget(vo)

        # --- Chrome & Windows
        ch = QGroupBox("Chrome and Windows")
        f = QFormLayout(ch)
        self.profile = QComboBox()
        self.profile.setEditable(True)
        self.profile.addItem("(the Chrome window I'm using)", "")
        try:
            from .chrome_profiles import list_profiles
            for p in list_profiles():
                self.profile.addItem(f"{p.email or p.name}  ({p.name})", p.email or p.name)
        except Exception:
            pass
        i = self.profile.findData(_env("VANI_CHROME_PROFILE"))
        if i >= 0:
            self.profile.setCurrentIndex(i)
        elif _env("VANI_CHROME_PROFILE"):
            self.profile.setCurrentText(_env("VANI_CHROME_PROFILE"))
        self.startup = QCheckBox("Start Vani when Windows starts")
        self.startup.setChecked(STARTUP.exists())
        f.addRow("Default Chrome profile", self.profile)
        f.addRow(self.startup)
        lay.addWidget(ch)

        note = QLabel(f"Settings are saved in {ROOT / '.env'}")
        note.setStyleSheet("color: gray; font-size: 11px")
        lay.addWidget(note)
        btns = QDialogButtonBox()
        btns.addButton("Save and restart Vani", QDialogButtonBox.AcceptRole)
        btns.addButton(QDialogButtonBox.Cancel)
        btns.accepted.connect(self.accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

    def save(self) -> None:
        if self.gemini_key.text().strip():
            save_setting("GEMINI_API_KEY", self.gemini_key.text().strip())
        if self.openai_key.text().strip():
            save_setting("OPENAI_API_KEY", self.openai_key.text().strip())
        save_setting("VANI_PROVIDER", self.provider.currentData())
        save_setting("GEMINI_MODEL", self.gemini_model.currentText().strip() or "auto")
        save_setting("VANI_MODEL", self.openai_model.currentText().strip() or "auto")
        save_setting("VANI_LISTEN", self.listen.currentData())
        save_setting("VANI_FOLLOWUP", f"{self.followup.value():g}")
        save_setting("VANI_SPEAK", "true" if self.speak.isChecked() else "false")
        save_setting("GEMINI_VOICE", self.voice.currentData())
        save_setting("VANI_VOICE_STYLE", self.style.text().strip())
        prof = self.profile.currentData() if self.profile.currentIndex() >= 0 and \
            self.profile.currentText() == self.profile.itemText(self.profile.currentIndex()) else self.profile.currentText()
        save_setting("VANI_CHROME_PROFILE", (prof or "").strip())
        _set_startup(self.startup.isChecked())


def restart_vani() -> None:
    """Start a fresh Vani (it reads the new settings) and let this one quit."""
    if os.environ.get("VANI_SUPERVISED"):
        return  # the supervisor starts her again by itself
    pyw = Path(sys.executable).with_name("pythonw.exe")
    exe = str(pyw if pyw.exists() else sys.executable)
    subprocess.Popen([exe, "-m", "vani", "--wait-for-previous"], cwd=str(ROOT), creationflags=0x08000000)
