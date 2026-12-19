"""Windows itself for Vani: volume, speakers, brightness, media keys, tray icons, mouse pointer, alerts.

Everything here goes through Windows' own interfaces (Core Audio, WMI, UI Automation, the input queue).
No screenshots. Changing the default speaker is the user's own audio setting, so only on request.
"""
from __future__ import annotations

import ctypes
import re
import subprocess
import threading
import time
from collections import deque

import uiautomation as auto

_NO_WINDOW = subprocess.CREATE_NO_WINDOW


def run(action: str, value: str = "") -> str:
    a = action.lower().strip().replace(" ", "_")
    fn = _ACTIONS.get(a)
    if not fn:
        return f"FAILED: unknown system action '{action}'. Known: {', '.join(sorted(_ACTIONS))}"
    try:
        return fn(value)
    except Exception as e:
        return f"FAILED: {a}: {type(e).__name__}: {str(e)[:200]}"


# ---- sound ----
def _endpoint():
    from pycaw.pycaw import AudioUtilities
    return AudioUtilities.GetSpeakers().EndpointVolume


def _volume_get(_=""):
    ep = _endpoint()
    return f"Volume is {round(ep.GetMasterVolumeLevelScalar() * 100)}%" + (" (muted)" if ep.GetMute() else "")


def _volume_set(v):
    n = max(0, min(100, int(re.sub(r"\D", "", v) or 50)))
    ep = _endpoint()
    ep.SetMasterVolumeLevelScalar(n / 100, None)
    if n > 0:
        ep.SetMute(0, None)
    return _volume_get()


def _volume_step(v, sign):
    ep = _endpoint()
    step = int(re.sub(r"\D", "", v) or 1) * 10 * sign
    now = round(ep.GetMasterVolumeLevelScalar() * 100)
    return _volume_set(str(max(0, min(100, now + step))))


def _mute(on):
    _endpoint().SetMute(1 if on else 0, None)
    return _volume_get()


def _devices(flow):
    from pycaw.pycaw import AudioUtilities
    from pycaw.constants import EDataFlow, DEVICE_STATE
    out = []
    for d in AudioUtilities.GetAllDevices(data_flow=flow.value if hasattr(flow, "value") else flow,
                                          device_state=DEVICE_STATE.ACTIVE.value):
        if d.FriendlyName:
            out.append((d.FriendlyName, d.id))
    return out


def _default_name(flow):
    from pycaw.pycaw import AudioUtilities
    try:
        d = AudioUtilities.GetSpeakers() if flow == 0 else AudioUtilities.GetMicrophone()
        did = d.GetId()
        return next((n for n, i in _devices(flow) if i == did), "")
    except Exception:
        return ""


def _speakers_list(_=""):
    now = _default_name(0)
    return "Speakers / headphones:\n" + "\n".join(f"- {n}{'  (in use)' if n == now else ''}" for n, _ in _devices(0))


def _mic_list(_=""):
    now = _default_name(1)
    return "Microphones:\n" + "\n".join(f"- {n}{'  (in use)' if n == now else ''}" for n, _ in _devices(1))


def _speakers_set(v):
    want = v.lower().strip()
    devs = _devices(0)
    hit = next(((n, i) for n, i in devs if want and want in n.lower()), None)
    if not hit:
        return f"FAILED: no speaker matches '{v}'. {_speakers_list()}"
    _set_default_endpoint(hit[1])
    return f"Sound now plays on {hit[0]}."


def _set_default_endpoint(dev_id: str):
    """IPolicyConfig: the interface Windows' own Sound settings use to change the default device."""
    import comtypes
    from comtypes import GUID, COMMETHOD, HRESULT, IUnknown
    from ctypes import c_int, c_wchar_p, c_void_p

    class IPolicyConfig(IUnknown):
        _iid_ = GUID("{f8679f50-850a-41cf-9c72-430f290290c8}")
        _methods_ = [COMMETHOD([], HRESULT, f"_r{i}") for i in range(10)] + [
            COMMETHOD([], HRESULT, "SetDefaultEndpoint", (["in"], c_wchar_p, "id"), (["in"], c_int, "role")),
        ]
    pc = comtypes.CoCreateInstance(GUID("{870af99c-171d-4f9e-af0d-e63df40c2bc9}"), IPolicyConfig, comtypes.CLSCTX_ALL)
    for role in (0, 1, 2):  # console, multimedia, communications
        pc.SetDefaultEndpoint(dev_id, role)


# ---- screen, media, power ----
def _brightness_set(v):
    n = max(0, min(100, int(re.sub(r"\D", "", v) or 50)))
    r = subprocess.run(["powershell", "-NoProfile", "-Command",
                        f"(Get-WmiObject -Namespace root/WMI -Class WmiMonitorBrightnessMethods).WmiSetBrightness(1,{n})"],
                       capture_output=True, text=True, timeout=15, creationflags=_NO_WINDOW)
    if r.returncode or "Exception" in r.stderr:
        return "This screen's brightness can't be set from Windows (external monitors use their own buttons)."
    return f"Brightness set to {n}%."


def _key(vk):
    def f(_=""):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
        return "Done."
    return f


def _lock(_=""):
    ctypes.windll.user32.LockWorkStation()
    return "Locked the PC."


def _show_desktop(_=""):
    import keyboard
    keyboard.send("windows+d")
    return "Showing the desktop."


def _battery(_=""):
    try:
        import psutil
        b = psutil.sensors_battery()
    except Exception:
        b = None
    if not b:
        return "This PC has no battery (it runs on mains power)."
    return f"Battery {round(b.percent)}%, " + ("charging" if b.power_plugged else "on battery")


def _wifi(_=""):
    r = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True, timeout=10,
                       creationflags=_NO_WINDOW).stdout
    ssid = re.search(r"^\s*SSID\s*:\s*(.+)$", r, re.M)
    sig = re.search(r"^\s*Signal\s*:\s*(.+)$", r, re.M)
    if not ssid:
        return "Not on Wi-Fi (wired, or Wi-Fi is off)."
    return f"Wi-Fi: {ssid.group(1).strip()}, signal {sig.group(1).strip() if sig else '?'}"


# ---- tray icons ----
def _tray_buttons():
    with auto.UIAutomationInitializerInThread(debug=False):
        out = []
        tray = auto.PaneControl(ClassName="Shell_TrayWnd")
        for c, _ in auto.WalkControl(tray, maxDepth=8):
            if c.ControlTypeName == "ButtonControl" and c.Name:
                out.append(c)
        return out


def _tray_list(_=""):
    names = [c.Name.replace("\n", " ")[:80] for c in _tray_buttons()]
    return "Taskbar and tray: " + "; ".join(names) + ("\n(hidden icons: tray_open 'Show hidden icons')" if names else "")


def _tray_open(v):
    want = v.lower().strip()
    with auto.UIAutomationInitializerInThread(debug=False):
        for c in _tray_buttons():
            if want and want in c.Name.lower():
                try:
                    c.GetInvokePattern().Invoke()
                except Exception:
                    c.Click(simulateMove=False)
                return f"Opened '{c.Name[:60]}'. Its window or menu is now in front (read it with the app state)."
        # hidden icons live in the overflow window
        over = auto.PaneControl(ClassName="NotifyIconOverflowWindow")
        if over.Exists(0.3):
            for c, _ in auto.WalkControl(over, maxDepth=6):
                if c.ControlTypeName == "ButtonControl" and want in (c.Name or "").lower():
                    c.Click(simulateMove=False)
                    return f"Opened hidden tray icon '{c.Name[:60]}'."
    return f"FAILED: no tray icon matches '{v}'. {_tray_list()}"


# ---- mouse pointer ----
def _mouse(v):
    """value: 'move X Y', 'click X Y', 'double X Y', 'right X Y', 'scroll up|down N', 'where'."""
    p = v.lower().split()
    if not p or p[0] == "where":
        x, y = auto.GetCursorPos()
        return f"The pointer is at {x},{y} (screen {auto.GetScreenSize()[0]}x{auto.GetScreenSize()[1]})."
    if p[0] == "scroll":
        n = int(p[2]) if len(p) > 2 and p[2].isdigit() else 3
        (auto.WheelUp if p[1:2] == ["up"] else auto.WheelDown)(wheelTimes=n)
        return f"Scrolled {p[1] if len(p) > 1 else 'down'}."
    x, y = int(p[1]), int(p[2])
    if p[0] == "move":
        auto.MoveTo(x, y)
    elif p[0] == "click":
        auto.Click(x, y)
    elif p[0] == "double":
        auto.Click(x, y); auto.Click(x, y)
    elif p[0] == "right":
        auto.RightClick(x, y)
    else:
        return "FAILED: use move/click/double/right X Y, scroll up|down N, or where."
    return f"Mouse {p[0]} at {x},{y}."


# ---- Windows alerts and popups ----
class AlertWatcher:
    """Notices new message boxes, error dialogs, Windows notifications (toasts) and popups as they appear,
    from the accessibility events Windows sends, without reading the screen."""

    def __init__(self, on_alert=None):
        self.alerts: deque[tuple[float, str]] = deque(maxlen=40)
        self.on_alert = on_alert or (lambda text: None)
        self._seen: set[int] = set()

    def start(self):
        threading.Thread(target=self._loop, daemon=True, name="alerts").start()

    def _loop(self):
        import win32gui
        with auto.UIAutomationInitializerInThread(debug=False):
            first = True
            while True:
                try:
                    found = []

                    def keep(h, _):
                        if win32gui.IsWindowVisible(h):
                            cls = win32gui.GetClassName(h)
                            if cls == "#32770" or cls == "Windows.UI.Core.CoreWindow":
                                found.append((h, cls))
                    win32gui.EnumWindows(keep, None)
                    live = {h for h, _ in found}
                    for h, cls in found:
                        if h in self._seen:
                            continue
                        self._seen.add(h)
                        if first:
                            continue
                        text = _alert_text(h, cls)
                        if text:
                            self.alerts.append((time.time(), text))
                            self.on_alert(text)
                    self._seen &= live
                    first = False
                except Exception:
                    pass
                time.sleep(1.0)

    def recent(self, _=""):
        if not self.alerts:
            return "No Windows alerts or popups have appeared since Vani started."
        return "Recent Windows alerts:\n" + "\n".join(
            f"- {time.strftime('%H:%M', time.localtime(t))} {a}" for t, a in list(self.alerts)[-10:])


def _alert_text(h, cls) -> str:
    try:
        w = auto.ControlFromHandle(h)
    except Exception:
        return ""
    title = (w.Name or "").strip()
    if cls == "Windows.UI.Core.CoreWindow" and "notification" not in title.lower():
        return ""  # Start menu, search, etc.
    texts, buttons = [], []
    for c, _ in auto.WalkControl(w, maxDepth=10):
        n = (c.Name or "").strip()
        if not n:
            continue
        if c.ControlTypeName == "TextControl" and n not in texts:
            texts.append(n[:200])
        elif c.ControlTypeName == "ButtonControl" and n not in ("Close", "Minimize", "Maximize"):
            buttons.append(n[:30])
    if cls == "#32770" and not texts:
        return ""  # file pickers and other non-message dialogs
    owner = ""
    try:
        import win32gui, win32process, psutil
        _, pid = win32process.GetWindowThreadProcessId(h)
        owner = psutil.Process(pid).name().replace(".exe", "")
    except Exception:
        pass
    s = f"[{owner or 'Windows'}] {title}: " + " ".join(texts)[:300]
    return s + (f" (buttons: {', '.join(buttons[:5])})" if buttons else "")


WATCHER = AlertWatcher()

_ACTIONS = {
    "volume": _volume_get, "volume_get": _volume_get, "volume_set": _volume_set,
    "volume_up": lambda v: _volume_step(v, 1), "volume_down": lambda v: _volume_step(v, -1),
    "mute": lambda v: _mute(True), "unmute": lambda v: _mute(False),
    "speakers_list": _speakers_list, "speakers_set": _speakers_set, "mic_list": _mic_list,
    "brightness_set": _brightness_set,
    "media_play_pause": _key(0xB3), "media_next": _key(0xB0), "media_previous": _key(0xB1),
    "tray_list": _tray_list, "tray_open": _tray_open,
    "lock": _lock, "show_desktop": _show_desktop, "battery": _battery, "wifi_status": _wifi,
    "mouse": _mouse, "alerts": lambda v: WATCHER.recent(),
}
