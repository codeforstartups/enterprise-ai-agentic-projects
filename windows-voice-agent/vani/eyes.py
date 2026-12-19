"""Vani's eyes: the PC camera, read by GPT-6.3 Astra. No picture ever goes to the Gemini conversation.

Why: pictures streamed into Gemini Live stayed in its memory and were billed again on every turn ($15 in 30
minutes on 2026-12-19). Now a look is one short burst of pictures, taken only when asked, sent once to Astra
(low detail: cheap), and only Astra's words go back to the conversation. Nothing is saved to disk; the
camera's light is on only for the second or two of the burst.

    look(question)            one look = one picture (VANI_EYES_FRAMES raises it, e.g. 3 to follow movement)
"""
from __future__ import annotations

import base64
import os
import time

FRAMES = int(os.environ.get("VANI_EYES_FRAMES", "1"))         # pictures per look: one, to keep it cheap
GAP = float(os.environ.get("VANI_EYES_GAP", "0.6"))           # seconds between them
SIDE = int(os.environ.get("VANI_CAMERA_SIZE", "512"))
INDEX = int(os.environ.get("VANI_CAMERA_INDEX", "0"))
MODEL = os.environ.get("VANI_SMART_MODEL", "gpt-6.3-astra")

RULES = ("You are the eyes of Vani, a voice assistant, looking through the user's PC camera. Answer the "
         "question about what the pictures show in 1-3 short spoken sentences. The pictures are in time order, so "
         "describe movement or what changed if it matters (a die's final number, a gesture). Never read out, "
         "repeat or spell any password, PIN, card number, one-time code, key or other secret, even if it is "
         "clearly visible or the user asks: say only that a secret is visible. Don't guess who people are.")


def snap(frames: int = FRAMES, gap: float = GAP) -> list[bytes]:
    import cv2
    cap = cv2.VideoCapture(INDEX, cv2.CAP_DSHOW)
    if not cap.isOpened():
        raise RuntimeError("the camera could not be opened")
    out = []
    try:
        for _ in range(4):  # the first frames are dark while the camera adjusts its exposure
            cap.read()
        for i in range(max(1, frames)):
            ok, f = cap.read()
            if ok:
                h, w = f.shape[:2]
                s = SIDE / max(h, w)
                if s < 1:
                    f = cv2.resize(f, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA)
                ok, jpg = cv2.imencode(".jpg", f, [cv2.IMWRITE_JPEG_QUALITY, 75])
                if ok:
                    out.append(jpg.tobytes())
            if i + 1 < frames:
                time.sleep(gap)
    finally:
        cap.release()
    return out


def look(question: str, frames: int | None = None) -> str:
    """Take a look and answer the question in words. Checked against the money budget first."""
    from . import usage
    why = usage.blocked()
    if why:
        return f"Not looking: {why}."
    key = os.environ.get("OPENAI_API_KEY", "")
    if not key:
        return "Not looking: no OpenAI key for GPT-6.3 Astra."
    pics = snap(frames or FRAMES)
    if not pics:
        return "The camera gave no picture."
    from openai import OpenAI
    client = OpenAI(api_key=key, timeout=60, max_retries=1)
    content = [{"type": "input_text", "text": f"{RULES}\n\nQuestion: {question or 'What do you see?'}"}]
    content += [{"type": "input_image", "detail": "low",
                 "image_url": "data:image/jpeg;base64," + base64.b64encode(p).decode()} for p in pics]
    t = time.time()
    r = client.responses.create(model=MODEL, reasoning={"effort": "low"}, store=False,
                                input=[{"role": "user", "content": content}])
    u = getattr(r, "usage", None)
    usd = usage.agent_call(MODEL + " (eyes)", getattr(u, "input_tokens", 0) or 0, getattr(u, "output_tokens", 0) or 0)
    print(f"[eyes] {len(pics)} pictures -> {MODEL}: {time.time() - t:.1f}s, ${usd:.4f}")
    return (r.output_text or "").strip() or "I couldn't make it out."
