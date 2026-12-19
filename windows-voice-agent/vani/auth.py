"""Sign in with Google, so every person who installs Vani has their own account and private data.

The standard flow for desktop apps (OAuth 2.0 for installed apps, with PKCE):
  1. Vani starts a tiny web server on 127.0.0.1 (this PC only) and opens Google's sign-in page in the browser.
  2. The user picks their Google account there. Vani never sees the password.
  3. Google sends a one-time code back to 127.0.0.1; Vani swaps it for a Google ID token.
  4. Firebase Auth turns that into a Firebase user (accounts:signInWithIdp). Its refresh token is kept in
     %LOCALAPPDATA%\\Vani\\firebase_auth.json, so the user signs in once; vani/cloud.py then uses it, and the
     Firestore rules give each user only users/{their uid}.

Needs, once, in the Google Cloud / Firebase console of the project:
  - Firebase Authentication > Sign-in method > Google: enabled
  - an OAuth client of type "Desktop app"; its id and secret go in .env as
    VANI_GOOGLE_CLIENT_ID / VANI_GOOGLE_CLIENT_SECRET (for desktop apps Google says the secret is not secret)
Without them Vani keeps the anonymous sign-in, which works but is tied to this PC.
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import secrets
import socket
import threading
import urllib.parse
import webbrowser

import requests

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
SCOPES = "openid email profile"

PAGE = ("<html><body style='font-family:Segoe UI,sans-serif;text-align:center;padding-top:80px'>"
        "<h2>{title}</h2><p>{text}</p><p>You can close this tab.</p></body></html>")


def configured() -> bool:
    return bool(os.environ.get("VANI_GOOGLE_CLIENT_ID") and os.environ.get("FIREBASE_API_KEY"))


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _google_code(timeout: float = 180) -> tuple[str, str, str]:
    """Open the browser; wait for Google's redirect. Returns (code, redirect_uri, verifier)."""
    port = _free_port()
    redirect = f"http://127.0.0.1:{port}/"
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    got: dict = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("state", [""])[0] != state:  # not our sign-in: ignore
                self.send_response(400)
                self.end_headers()
                return
            got.update({k: v[0] for k, v in q.items()})
            ok = "code" in got
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(PAGE.format(title="Vani is signed in" if ok else "Sign-in cancelled",
                                         text="Go back to Vani." if ok else got.get("error", "")).encode())

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", port), H)
    srv.timeout = 1
    url = AUTH_URL + "?" + urllib.parse.urlencode({
        "client_id": os.environ["VANI_GOOGLE_CLIENT_ID"], "redirect_uri": redirect, "response_type": "code",
        "scope": SCOPES, "code_challenge": challenge, "code_challenge_method": "S256", "state": state,
        "prompt": "select_account"})
    webbrowser.open(url)
    import time
    end = time.time() + timeout
    try:
        while not got and time.time() < end:
            srv.handle_request()
    finally:
        srv.server_close()
    if "code" not in got:
        raise RuntimeError(got.get("error") or "sign-in timed out")
    return got["code"], redirect, verifier


def sign_in() -> str:
    """Interactive Google sign-in. Returns the signed-in email. Raises on failure."""
    if not configured():
        raise RuntimeError("Google sign-in isn't set up (VANI_GOOGLE_CLIENT_ID missing in .env)")
    code, redirect, verifier = _google_code()
    r = requests.post(TOKEN_URL, data={
        "client_id": os.environ["VANI_GOOGLE_CLIENT_ID"],
        "client_secret": os.environ.get("VANI_GOOGLE_CLIENT_SECRET", ""),
        "code": code, "code_verifier": verifier, "grant_type": "authorization_code", "redirect_uri": redirect},
        timeout=20)
    if not r.ok:
        raise RuntimeError(f"Google refused the code: {r.json().get('error_description', r.status_code)}")
    google_id_token = r.json()["id_token"]
    return _firebase_from_google(google_id_token)


def _firebase_from_google(google_id_token: str) -> str:
    key = os.environ["FIREBASE_API_KEY"]
    r = requests.post(f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithIdp?key={key}", json={
        "postBody": f"id_token={google_id_token}&providerId=google.com", "requestUri": "http://127.0.0.1",
        "returnSecureToken": True, "returnIdpCredential": True}, timeout=20)
    j = r.json()
    if not r.ok:
        msg = (j.get("error") or {}).get("message", r.status_code)
        if "OPERATION_NOT_ALLOWED" in str(msg):
            msg = "turn on Google in Firebase > Authentication > Sign-in method"
        raise RuntimeError(f"Firebase sign-in refused: {msg}")
    from . import cloud
    cloud.use_account(j["refreshToken"], j["localId"], j["idToken"], int(j.get("expiresIn", 3600)),
                      email=j.get("email", ""))
    return j.get("email", "")


def provider_enabled() -> str:
    """Ask Firebase whether Google sign-in is turned on (no real sign-in). Returns '' if on, else why not."""
    key = os.environ.get("FIREBASE_API_KEY", "")
    r = requests.post(f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithIdp?key={key}", json={
        "postBody": "id_token=not-a-real-token&providerId=google.com", "requestUri": "http://127.0.0.1",
        "returnSecureToken": True}, timeout=15)
    msg = str((r.json().get("error") or {}).get("message", ""))
    if "OPERATION_NOT_ALLOWED" in msg or "CONFIGURATION_NOT_FOUND" in msg:
        return "Google sign-in is not turned on in Firebase Authentication"
    return ""  # any other refusal is about the fake token, so the provider itself is on
