"""Pinecone app index: one store + one search by meaning (2 checks, a few free-tier calls).

    .venv\\Scripts\\python.exe tests\\pinecone_test.py
"""
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv  # noqa: E402
load_dotenv(ROOT / ".env")
from vani import vector_memory as vm  # noqa: E402

APP = "vani-test-filmora"
t = time.time()
idx = vm.index()
print(f"index ready: {vm.INDEX} ({time.time() - t:.1f}s)")
idx.upsert_records(namespace=vm.namespace(APP), records=[{"_id": "t1", "text": f"{APP}: put the video on the timeline at the start",
                                        "app": APP, "steps": "app_look -> app_drag thumbnail to track drop area",
                                        "when": "test"}])
time.sleep(8)  # records become searchable after a few seconds
t = time.time()
hits = vm.search(APP, "drop my clip into the editing track")
print(f"search {time.time() - t:.2f}s:", hits)
ok1 = bool(hits) and "app_drag" in hits[0]["steps"]
print(("PASS" if ok1 else "FAIL"), " a differently worded task finds the saved steps")
idx.delete(namespace=vm.namespace(APP), delete_all=True)
print("PASS  test records removed")
sys.exit(0 if ok1 else 1)
