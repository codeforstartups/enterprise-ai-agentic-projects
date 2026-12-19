"""Vani's personal cloud memory in Firebase (Firestore), for the user's own data across PCs.

Local files stay the fast cache that Vani reads during a task; Firebase is the copy in the cloud:
  - app memory (what worked in each app)   users/{uid}/app_memory/{app}
  - the activity diary, one document a day  users/{uid}/activity/{yyyy-mm-dd}
On start-up the cloud app memory is merged into the local file, so a new PC already knows the apps.

Plain REST (no SDK): an anonymous Firebase sign-in, kept in %LOCALAPPDATA%\\Vani\\firebase_auth.json so the same
user id is reused. Everything runs in the background and never slows a task; if Firebase isn't set up it logs
once and stays off. Settings: FIREBASE_API_KEY, FIREBASE_PROJECT_ID in .env; VANI_CLOUD=off to disable.
Firestore rules should allow each user only their own data:
    match /users/{uid}/{doc=**} { allow read, write: if request.auth != null && request.auth.uid == uid; }
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import requests

DIR = Path(os.environ.get("LOCALAPPDATA", ".")) / "Vani"
AUTH = DIR / "firebase_auth.json"
_lock = threading.Lock()
_state = {"token": "", "uid": "", "until": 0.0, "off": ""}


def _cfg() -> tuple[str, str]:
    return os.environ.get("FIREBASE_API_KEY", ""), os.environ.get("FIREBASE_PROJECT_ID", "")


def enabled() -> bool:
    key, pid = _cfg()
    return bool(key and pid) and os.environ.get("VANI_CLOUD", "on").lower() != "off" and not _state["off"]


def _off(why: str) -> None:
    if not _state["off"]:
        print(f"[cloud] Firebase off: {why}")
    _state["off"] = why


def _token() -> str:
    """A valid ID token: refresh the saved anonymous user, or sign up once."""
    key, _ = _cfg()
    with _lock:
        if _state["token"] and time.time() < _state["until"]:
            return _state["token"]
        saved = {}
        try:
            saved = json.loads(AUTH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        if saved.get("refresh"):
            r = requests.post(f"https://securetoken.googleapis.com/v1/token?key={key}",
                              data={"grant_type": "refresh_token", "refresh_token": saved["refresh"]}, timeout=15)
            if r.ok:
                j = r.json()
                tok, uid, refresh, ttl = j["id_token"], j["user_id"], j["refresh_token"], int(j.get("expires_in", 3600))
            else:
                saved = {}
        if not saved.get("refresh"):
            if os.environ.get("VANI_GOOGLE_CLIENT_ID"):  # accounts are on: wait for "Sign in with Google"
                raise RuntimeError("not signed in yet (tray menu: Sign in with Google)")
            r = requests.post(f"https://identitytoolkit.googleapis.com/v1/accounts:signUp?key={key}",
                              json={"returnSecureToken": True}, timeout=15)
            if not r.ok:
                msg = (r.json().get("error") or {}).get("message", r.status_code)
                raise RuntimeError(f"sign-in refused ({msg}); turn on Authentication > Anonymous in the Firebase console")
            j = r.json()
            tok, uid, refresh, ttl = j["idToken"], j["localId"], j["refreshToken"], int(j.get("expiresIn", 3600))
        DIR.mkdir(parents=True, exist_ok=True)
        AUTH.write_text(json.dumps({"refresh": refresh, "uid": uid, "email": saved.get("email", "")}),
                        encoding="utf-8")
        _state.update(token=tok, uid=uid, until=time.time() + ttl - 120)
        return tok


def use_account(refresh: str, uid: str, id_token: str, ttl: int, email: str = "") -> None:
    """After Google sign-in (vani/auth.py): use that Firebase user from now on."""
    with _lock:
        DIR.mkdir(parents=True, exist_ok=True)
        AUTH.write_text(json.dumps({"refresh": refresh, "uid": uid, "email": email}), encoding="utf-8")
        _state.update(token=id_token, uid=uid, until=time.time() + ttl - 120, off="")


def account() -> str:
    """The signed-in Google email, or '' (anonymous / not signed in)."""
    try:
        return json.loads(AUTH.read_text(encoding="utf-8")).get("email", "")
    except (OSError, ValueError):
        return ""


def sign_out() -> None:
    with _lock:
        AUTH.unlink(missing_ok=True)
        _state.update(token="", uid="", until=0.0)


def _url(path: str) -> str:
    _, pid = _cfg()
    return f"https://firestore.googleapis.com/v1/projects/{pid}/databases/(default)/documents/users/{_state['uid']}/{path}"


def _call(method: str, path: str, body: dict | None = None) -> dict:
    tok = _token()
    r = requests.request(method, _url(path), json=body, headers={"Authorization": f"Bearer {tok}"}, timeout=20)
    if r.status_code == 404 and "does not exist for project" in r.text:
        raise RuntimeError("the Firestore database doesn't exist yet; create it in the Firebase console")
    if r.status_code == 403:
        raise RuntimeError("Firestore refused (check the security rules allow users/{uid})")
    if r.status_code == 404:
        return {}
    r.raise_for_status()
    return r.json()


def _doc(data) -> dict:  # one JSON string field: simple, and any shape fits
    return {"fields": {"json": {"stringValue": json.dumps(data, ensure_ascii=False)},
                       "updated": {"timestampValue": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}}}


def _undoc(d: dict):
    try:
        return json.loads(d["fields"]["json"]["stringValue"])
    except (KeyError, ValueError):
        return None


def _safe_id(s: str) -> str:
    return "".join(c if c.isalnum() or c in "-_ ." else "_" for c in s)[:120] or "_"


def _bg(fn, *a) -> None:
    if not enabled():
        return

    def go():
        try:
            fn(*a)
        except Exception as e:
            _off(str(e)[:200])
    threading.Thread(target=go, daemon=True, name="cloud").start()


# ---- what the rest of Vani calls ----
def push_app(app: str, items: list) -> None:
    """After app memory changes: copy that app's entries to the cloud (background)."""
    _bg(lambda: _call("PATCH", f"app_memory/{_safe_id(app)}", _doc({"app": app, "items": items})))


def push_job(job_id: str, record: dict) -> None:
    """One finished job (users/{uid}/jobs/{id}): command, outcome, seconds, cost, cache hits. Background."""
    _bg(lambda: _call("PATCH", f"jobs/{_safe_id(job_id)}", _doc(record)))


_notes: list[str] = []
_notes_timer: list = [None]


def note(line: str) -> None:
    """One activity-diary line. Lines are batched and sent every 30 s (one read + one write per batch)."""
    if not enabled():
        return
    with _lock:
        _notes.append(f"{time.strftime('%H:%M:%S')} {line}"[:500])
        if _notes_timer[0] is None:
            t = threading.Timer(30, _flush_notes)
            t.daemon = True
            _notes_timer[0] = t
            t.start()


def _flush_notes() -> None:
    with _lock:
        batch, _notes[:] = list(_notes), []
        _notes_timer[0] = None
    if not batch:
        return

    def go():
        day = time.strftime("%Y-%m-%d")
        cur = _undoc(_call("GET", f"activity/{day}")) or []
        _call("PATCH", f"activity/{day}", _doc((cur + batch)[-2000:]))
    _bg(go)


def pull_apps() -> dict:
    """All app memory from the cloud, {app: items} ({} when off or empty). Blocking: call at start-up."""
    if not enabled():
        return {}
    try:
        out, page = {}, ""
        while True:
            j = _call("GET", "app_memory?pageSize=300" + (f"&pageToken={page}" if page else ""))
            for d in j.get("documents", []):
                v = _undoc(d)
                if v and v.get("app"):
                    out[v["app"]] = v.get("items", [])
            page = j.get("nextPageToken", "")
            if not page:
                return out
    except Exception as e:
        _off(str(e)[:200])
        return {}


def status() -> str:
    if not enabled():
        return f"Firebase memory: off ({_state['off'] or 'not configured'})"
    try:
        _token()
        _call("GET", "app_memory?pageSize=1")
        return f"Firebase memory: on (user {_state['uid'][:6]}…)"
    except Exception as e:
        _off(str(e)[:200])
        return f"Firebase memory: off ({_state['off']})"
