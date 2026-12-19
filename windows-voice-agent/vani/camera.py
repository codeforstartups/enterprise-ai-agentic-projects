"""Vani's eyes, only when asked: "Vani, look at me" â€¦ "stop looking".

While on, one small picture a second goes into the live Gemini conversation, so she can see you (or what you
hold up) and talk about it. Nothing is saved to disk. The camera's own light shows when it is on, and it turns
itself off after a few minutes so it is never left running (pictures are billed like any other input).
"""
from __future__ import annotations

import os
import threading
import time
from typing import Callable

MAX_SECONDS = int(os.environ.get("VANI_CAMERA_MAX_SECONDS", "90"))
FPS = float(os.environ.get("VANI_CAMERA_FPS", "1"))
SIDE = int(os.environ.get("VANI_CAMERA_SIZE", "384"))


class Camera:
    def __init__(self, send: Callable[[bytes], None], index: int = int(os.environ.get("VANI_CAMERA_INDEX", "0"))):
        self.send, self.index = send, index
        self._on = threading.Event()
        self._thread: threading.Thread | None = None
        self.frames = 0

    @property
    def on(self) -> bool:
        return self._on.is_set()

    def start(self, seconds: int = MAX_SECONDS) -> str:
        if self.on:
            return "The camera is already on."
        self._on.set()
        self.frames = 0
        self._thread = threading.Thread(target=self._loop, args=(min(seconds, MAX_SECONDS),), daemon=True, name="camera")
        self._thread.start()
        time.sleep(0.6)
        return "Camera on: you can see the user now (one picture a second)." if self.on else "The camera could not start."

    def stop(self) -> str:
        was = self.on
        self._on.clear()
        return f"Camera off ({self.frames} pictures sent)." if was else "The camera was already off."

    def _loop(self, seconds: int):
        import cv2
        cap = cv2.VideoCapture(self.index, cv2.CAP_DSHOW)
        if not cap.isOpened():
            print("[camera] could not open the camera")
            self._on.clear()
            return
        print("[camera] on")
        end = time.time() + seconds
        try:
            while self.on and time.time() < end:
                t = time.time()
                ok, frame = cap.read()
                if ok:
                    h, w = frame.shape[:2]
                    side = SIDE / max(h, w)  # within 384 px Gemini counts a picture as 258 tokens (3x cheaper)
                    if side < 1:
                        frame = cv2.resize(frame, (int(w * side), int(h * side)), interpolation=cv2.INTER_AREA)
                    ok, jpg = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 70])
                    if ok:
                        self.send(jpg.tobytes())
                        self.frames += 1
                time.sleep(max(0.0, 1 / FPS - (time.time() - t)))
        finally:
            cap.release()
            self._on.clear()
            print(f"[camera] off ({self.frames} pictures)")
