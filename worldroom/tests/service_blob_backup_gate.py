"""Terminate real upload and native backup processes around durable publication."""

from concurrent.futures import ThreadPoolExecutor
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import httpx
from service_recovery_gate import ROOT, service, owner, kill_tree

BLOB_BOOT = """
import os,runpy,threading
from pathlib import Path
import world.storage as storage
publish=storage._publish
marker=Path(os.environ["WORLDROOM_TEST_MARKER"])
def pause():
    marker.write_text("asset boundary")
    threading.Event().wait(120)
def inspect(source,destination,replace=False):
    if source.name.startswith(".worldroom-stage-") and marker.name=="before":
        pause()
    result=publish(source,destination,replace)
    if source.name.startswith(".worldroom-stage-") and marker.name=="after":
        pause()
    return result
storage._publish=inspect
runpy.run_module("world",run_name="__main__")
"""

BACKUP_BOOT = """
import os,runpy,threading
from pathlib import Path
from world.storage import Store
backup=Store._backup
def hold(self,path,progress,cancelled):
    def signal(e):
        if e["phase"]=="copying verified assets":
            Path(os.environ["WORLDROOM_TEST_MARKER"]).write_text("copied SQLite snapshot")
            threading.Event().wait(120)
    return backup(self,path,signal,cancelled)
Store._backup=hold
runpy.run_module("world",run_name="__main__")
"""


def wait_for_marker(marker):
    for _ in range(600):
        if marker.is_file():
            return
        time.sleep(0.025)
    raise AssertionError("The operation missed its instrumented boundary.")


def test(python, scratch):
    project = scratch / "project"
    result = {}
    for boundary in ("before", "after"):
        marker = scratch / boundary
        data = ("test asset " + boundary).encode()
        digest = hashlib.sha256(data).hexdigest()
        with service(python, project, scratch, marker=marker, bootstrap=BLOB_BOOT) as (
            proc,
            link,
        ), owner(link) as client:
            base = client.get("/v1/state").json()["revision"]
            draft = {
                "document": "working-note",
                "session": "owner",
                "text": "Unanswered thought " + boundary,
            }
            client.post("/v1/drafts", json=draft).raise_for_status()
            with ThreadPoolExecutor(max_workers=1) as pool:
                pending = pool.submit(client.post, "/v1/assets", content=data)
                try:
                    wait_for_marker(marker)
                finally:
                    kill_tree(proc)
                try:
                    pending.result()
                except httpx.TransportError:
                    pass
                else:
                    raise AssertionError("Upload acknowledged a terminated writer.")
        path = project / "blobs" / "sha256" / digest[:2] / digest
        assert path.exists() == (boundary == "after")
        with service(python, project, scratch) as (_, link), owner(link) as client:
            assert client.get("/v1/state").json()["revision"] == base
            assert (
                client.get("/v1/drafts?session=owner").json()["drafts"][0]["text"] == draft["text"]
            )
            assert client.post("/v1/assets", content=data).json()["digest"] == digest
            record = {"id": "art-" + boundary, "kind": "Asset", "blob": digest}
            command = {
                "branch": "main",
                "expectedHead": base,
                "key": "retain-" + boundary,
                "items": [{"id": "save", "ops": [{"op": "put", "record": record}]}],
            }
            first = client.post("/v1/commits", json=command)
            first.raise_for_status()
            assert client.post("/v1/commits", json=command).json() == first.json()
            assert client.get("/v1/assets/" + digest).content == data
        result[boundary] = {
            "terminated": "whole running authenticated Uvicorn process tree",
            "publishedBeforeRetry": boundary == "after",
            "worldHeadAndDraftPreserved": True,
            "retryWithVerifiedBytesAndSingleReceipt": True,
        }
    generation = scratch / "existing-generation"
    dst = scratch / "backup"
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    subprocess.run(
        [python, "-m", "world", "backup", str(project), str(generation)],
        env=env,
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    old_db = hashlib.sha256((generation / "project.sqlite").read_bytes()).hexdigest()
    marker = scratch / "interrupted-backup"
    env["WORLDROOM_TEST_MARKER"] = str(marker)
    args = ["backup", str(project), str(dst)]
    proc = subprocess.Popen(
        [python, "-c", BACKUP_BOOT, *args],
        env=env,
        cwd=ROOT,
        start_new_session=os.name != "nt",
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        wait_for_marker(marker)
    finally:
        kill_tree(proc)
    staging = list(scratch.glob(".world-backup-*"))
    assert staging and not dst.exists()
    subprocess.run(
        [python, "-m", "world", *args], env=env, cwd=ROOT, capture_output=True, check=True
    )
    assert not any(d.exists() for d in staging)
    assert hashlib.sha256((generation / "project.sqlite").read_bytes()).hexdigest() == old_db
    with service(python, dst, scratch) as (_, link), owner(link) as client:
        assert client.get("/v1/state").json()["revision"] == first.json()["revision"]
        assert client.get("/v1/assets/" + digest).content == data
    result["backup"] = {
        "terminatedDuring": "verified-assets phase after the SQLite snapshot",
        "existingGenerationByteIdentical": True,
        "partialDestinationPublished": False,
        "retryRemovedAbandonedStaging": True,
        "restoredHeadAndAssetVerified": True,
    }
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--app-python", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--scratch", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(dir=args.scratch, prefix="reach-asset-fault-") as root:
        result = test(str(args.app_python.resolve()), Path(root).resolve())
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
