"""Firebase memory: offline logic plus, when the project is ready, a real round trip.

    .venv\\Scripts\\python.exe tests\\cloud_test.py
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv  # noqa: E402
load_dotenv(ROOT / ".env")
from vani import app_memory, cloud  # noqa: E402

fails = 0


def check(name, ok, detail=""):
    global fails
    fails += not ok
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f"  ({detail})" if detail else ""))


# offline: a merge adds only tasks the local file lacks, keeps 8 per app
tmp = Path(tempfile.mkdtemp())
app_memory.FILE = tmp / "app_memory.json"
app_memory.FILE.write_text(json.dumps({"notepad": [{"task": "write a note", "steps": ["app_open Notepad"]}]}))
cloud.pull_apps = lambda: {"notepad": [{"task": "write a note", "steps": ["x"]}, {"task": "save file", "steps": ["keys ctrl+s"]}],
                           "filmora": [{"task": "new project", "steps": ["keys ctrl+n"]}]}
check("merge adds only new tasks", app_memory.merge_from_cloud() == 2)
data = json.loads(app_memory.FILE.read_text())
check("merged file has both apps", set(data) == {"notepad", "filmora"} and len(data["notepad"]) == 2)

# live: only when the Firebase project has Anonymous sign-in and a Firestore database
import importlib  # noqa: E402
importlib.reload(cloud)
cloud.AUTH = tmp / "firebase_auth.json"
st = cloud.status()
print(st)
if "on" in st.split("(")[0]:
    cloud._call("PATCH", "app_memory/vani_test", cloud._doc({"app": "vani_test", "items": [{"task": "t", "steps": ["s"]}]}))
    back = cloud.pull_apps()
    check("cloud round trip", back.get("vani_test", [{}])[0].get("task") == "t")
    cloud._call("DELETE", "app_memory/vani_test")
else:
    print("SKIP  live round trip (Firebase not ready: see the reason above)")

print("\nall passed" if not fails else f"\n{fails} failed")
sys.exit(1 if fails else 0)
