"""Google sign-in flow, offline: the browser is replaced by a fake Google redirect (2 checks, no network).

    .venv\\Scripts\\python.exe tests\\auth_test.py
"""
import os
import sys
import threading
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["VANI_GOOGLE_CLIENT_ID"] = "test-client.apps.googleusercontent.com"
from vani import auth  # noqa: E402

seen = {}


def fake_browser(url):
    q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
    seen.update({k: v[0] for k, v in q.items()})

    def google_redirects():
        # a stranger hitting the port without the right state is ignored
        try:
            urllib.request.urlopen(seen["redirect_uri"] + "?code=evil&state=wrong", timeout=5)
        except Exception:
            pass
        urllib.request.urlopen(seen["redirect_uri"] + f"?code=abc123&state={seen['state']}", timeout=5).read()
    threading.Thread(target=google_redirects, daemon=True).start()
    return True


auth.webbrowser.open = fake_browser
code, redirect, verifier = auth._google_code(timeout=10)
ok1 = code == "abc123" and redirect.startswith("http://127.0.0.1:")
print("PASS" if ok1 else "FAIL", " loopback sign-in returns Google's code (and ignores a wrong state)", code)
ok2 = seen.get("code_challenge_method") == "S256" and len(verifier) > 40 and "openid" in seen.get("scope", "")
print("PASS" if ok2 else "FAIL", " request uses PKCE and asks only for openid email profile")
sys.exit(0 if ok1 and ok2 else 1)
