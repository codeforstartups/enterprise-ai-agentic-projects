"""Eyes for Filmora only (the user allowed this on 2026-12-19; every other app stays screenshot-free).

Filmora switches off its accessibility tree, so Vani can't find the clip or the timeline by element. Here a picture
of the Filmora window alone is taken from the screen (no other window, never saved to disk) and GPT-6.3 Astra says
where things are, as points in the picture; those become screen positions for a click or a drag.
"""
from __future__ import annotations

import base64
import json
import os
import re

import numpy as np

MAX_W = 1600  # pictures are scaled down to this width before Astra sees them


def _grab(hwnd: int) -> tuple[bytes, tuple[int, int, int, int], float]:
    """JPEG of the window's area on screen, its (left, top, right, bottom), and the scale used."""
    import win32gui, win32ui, win32con, cv2
    l, t, r, b = win32gui.GetWindowRect(hwnd)
    w, h = r - l, b - t
    sdc = win32gui.GetWindowDC(0)  # the whole screen as Windows composed it (works for GPU-drawn apps)
    src = win32ui.CreateDCFromHandle(sdc)
    mem = src.CreateCompatibleDC()
    bmp = win32ui.CreateBitmap()
    bmp.CreateCompatibleBitmap(src, w, h)
    mem.SelectObject(bmp)
    mem.BitBlt((0, 0), (w, h), src, (l, t), win32con.SRCCOPY)
    img = np.frombuffer(bmp.GetBitmapBits(True), dtype=np.uint8).reshape(h, w, 4)[:, :, :3]
    win32gui.DeleteObject(bmp.GetHandle())
    mem.DeleteDC()
    src.DeleteDC()
    win32gui.ReleaseDC(0, sdc)
    scale = min(1.0, MAX_W / w)
    if scale < 1:
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return jpg.tobytes(), (l, t, r, b), scale


def look(window, question: str) -> str:
    """Show Astra the Filmora window and ask where things are. Returns its answer plus screen points."""
    from .desktop import _app_of
    if "filmora" not in _app_of(window).lower() and "filmora" not in (window.Name or "").lower():
        return "Refused: pictures are allowed only of the Filmora window."
    import win32gui
    hwnd = window.NativeWindowHandle
    if win32gui.GetForegroundWindow() != hwnd:
        from .desktop import _bring_front
        _bring_front(window)
    jpg, (l, t, r, b), scale = _grab(hwnd)
    from openai import OpenAI
    client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"), timeout=60, max_retries=1)
    model = os.environ.get("VANI_SMART_MODEL", "gpt-6.3-astra")
    prompt = ("This is the Wondershare Filmora video editor window. " + question +
              "\nReply with JSON only: {\"answer\": \"what you see, briefly (state of the timeline, selected clip, "
              "open dialogs)\", \"points\": [{\"label\": \"short name\", \"x\": int, \"y\": int}]} with x,y in pixels "
              "of this picture at the CENTER of each thing asked about (and of the main areas: media library clip "
              "thumbnails, the timeline's first video track start, the playhead, open dialog buttons).")
    resp = client.responses.create(model=model, reasoning={"effort": "low"}, store=False, input=[{
        "role": "user", "content": [
            {"type": "input_text", "text": prompt},
            {"type": "input_image", "image_url": "data:image/jpeg;base64," + base64.b64encode(jpg).decode()}]}])
    text = resp.output_text or ""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except ValueError:
        data = {}
    pts = []
    for p in data.get("points", [])[:20]:
        try:
            pts.append(f"{p['label']}: screen {l + int(p['x'] / scale)},{t + int(p['y'] / scale)}")
        except (KeyError, TypeError, ValueError):
            continue
    out = "Filmora (seen): " + str(data.get("answer") or text[:400])
    if pts:
        out += "\nPoints (use with app_drag / app_point_click): " + "; ".join(pts)
    print(f"[filmora eyes] {len(jpg) // 1024} KB picture, {len(pts)} points")
    return out


def drag(x1: int, y1: int, x2: int, y2: int) -> str:
    """Press, wiggle past the drag threshold, glide in small steps, hover, release: Qt apps only accept a drag
    that looks like a hand did it."""
    import time
    import win32api, win32con
    x1, y1, x2, y2 = int(x1), int(y1), int(x2), int(y2)
    win32api.SetCursorPos((x1, y1))
    time.sleep(0.15)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
    time.sleep(0.25)
    for i in range(1, 6):  # start the drag
        win32api.SetCursorPos((x1 + i * 3, y1 + i * 3))
        time.sleep(0.03)
    steps = 40
    for i in range(1, steps + 1):
        win32api.SetCursorPos((x1 + (x2 - x1) * i // steps, y1 + (y2 - y1) * i // steps))
        time.sleep(0.02)
    for dx in (2, -2, 0):  # hover so the timeline shows where it will land
        win32api.SetCursorPos((x2 + dx, y2))
        time.sleep(0.15)
    win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
    time.sleep(0.8)
    return f"Dragged from {x1},{y1} to {x2},{y2}. Look again to check it landed."


def click(x: int, y: int, double: bool = False) -> str:
    import time
    import win32api, win32con
    win32api.SetCursorPos((int(x), int(y)))
    time.sleep(0.2)  # Qt needs to see the pointer arrive (hover) before it takes the press
    for _ in range(2 if double else 1):
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0)
        time.sleep(0.06)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0)
        time.sleep(0.08)
    time.sleep(0.5)
    return f"Clicked at {x},{y}. Look again to check."
