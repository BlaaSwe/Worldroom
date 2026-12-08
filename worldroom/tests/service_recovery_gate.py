"""Opt-in real service crash drill and five cold-process browser starts on a populated M3 fixture."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import queue
import signal
import subprocess
import tempfile
import threading
import time
from urllib.parse import urlsplit

import httpx
from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]

# Test-only instrumentation signals at database/HTTP boundaries, then stops the
# handling thread. A separate process hard-kills the entire production service.
FAULT_BOOT = """
import os,runpy,sys,threading
from pathlib import Path
from world.storage import Store
original_write, original_commit = Store._write, Store.commit
def hold():
    Path(os.environ["WORLDROOM_TEST_MARKER"]).write_text(str(os.getpid()))
    threading.Event().wait(120)
def before(self,*a,**kw):
    answer=original_write(self,*a,**kw)
    if answer['key']=='fault-before': hold()
    return answer
def after(self,*a,**kw):
    answer=original_commit(self,*a,**kw)
    if answer['key']=='fault-after': hold()
    return answer
Store._write=before
Store.commit=after
runpy.run_module("world",run_name="__main__")
"""


def kill_tree(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/F", "/T"], capture_output=True, check=True
        )
    else:
        os.killpg(process.pid, signal.SIGKILL)
    process.wait(timeout=15)


@contextmanager
def service(python, project, scratch, *, marker=None, bootstrap=FAULT_BOOT):
    tmp = scratch / "service-temp"
    tmp.mkdir(exist_ok=True)
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "src"),
        "WORLDROOM_CONFIG_DIR": str(scratch / "config"),
        "TMPDIR": str(tmp),
        "TMP": str(tmp),
        "TEMP": str(tmp),
        "PYTHONUNBUFFERED": "1",
    }
    cmd = [python, "-m", "world"]
    if marker:
        env["WORLDROOM_TEST_MARKER"] = str(marker)
        cmd = [python, "-c", bootstrap]
    process = subprocess.Popen(
        [*cmd, "open", str(project), "--no-browser"],
        env=env,
        cwd=ROOT,
        start_new_session=os.name != "nt",
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    channel = queue.Queue()

    def consume_output():
        for line in process.stdout:
            if line.startswith("One-time browser link: "):
                channel.put(line.split(": ", 1)[1].strip())
        channel.put(None)

    threading.Thread(target=consume_output, daemon=True).start()
    try:
        link = channel.get(timeout=25)
        if not link:
            raise RuntimeError("The launcher exited before its one-time link was available.")
        yield process, link
    finally:
        kill_tree(process)
        process.stdout.close()


def origin(link):
    parts = urlsplit(link)
    return parts.scheme + "://" + parts.netloc


@contextmanager
def owner(link):
    address = origin(link)
    with httpx.Client(
        base_url=address, headers={"Origin": address}, timeout=30, trust_env=False
    ) as client:
        for _ in range(100):
            try:
                session = client.post(
                    "/v1/session", json={"token": urlsplit(link).fragment.split("=", 1)[1]}
                )
                session.raise_for_status()
                break
            except httpx.ConnectError:
                time.sleep(0.025)
        else:
            raise RuntimeError("The local service failed its session exchange.")
        client.headers["X-CSRF-Token"] = session.json()["csrf"]
        yield client


def crash_drill(python, scratch):
    project = scratch / "crash-project"
    evidence = {}
    for boundary in ("before", "after"):
        key = "fault-" + boundary
        marker = scratch / (boundary + ".ready")
        payload = ("Synthetic original bytes " + key).encode()
        with service(python, project, scratch, marker=marker) as (proc, link), owner(
            link
        ) as client:
            state = client.get("/v1/state").json()
            sent = client.post("/v1/assets", content=payload)
            sent.raise_for_status()
            digest = sent.json()["digest"]
            command = {
                "branch": "main",
                "expectedHead": state["revision"],
                "key": key,
                "items": [
                    {
                        "id": "keep",
                        "ops": [
                            {
                                "op": "put",
                                "record": {
                                    "id": key,
                                    "kind": "Asset",
                                    "title": key,
                                    "blob": digest,
                                },
                            }
                        ],
                    }
                ],
            }
            with ThreadPoolExecutor(max_workers=1) as pool:
                request = pool.submit(client.post, "/v1/commits", json=command)
                for _ in range(400):
                    if marker.exists():
                        break
                    if request.done():
                        raise RuntimeError("Commit finished before its fault boundary.")
                    time.sleep(0.025)
                else:
                    raise RuntimeError("Commit did not reach its fault boundary.")
                kill_tree(proc)
                try:
                    request.result()
                except httpx.TransportError:
                    pass
                else:
                    raise AssertionError("Terminated service unexpectedly acknowledged the commit.")
        with service(python, project, scratch) as (_, link), owner(link) as client:
            reopened = client.get("/v1/state").json()
            changed = reopened["revision"] != state["revision"]
            assert changed == (boundary == "after")
            assert (client.get("/v1/objects/" + key).status_code == 200) == changed
            first = client.post("/v1/commits", json=command)
            first.raise_for_status()
            assert client.post("/v1/commits", json=command).json() == first.json()
            assert client.get("/v1/assets/" + digest).content == payload
            final = client.get("/v1/state").json()
            assert len(final["history"]) == len(state["history"]) + 1
            evidence[boundary] = {
                "terminated": "whole running authenticated Uvicorn process tree",
                "pause": (
                    "after staged bytes and SQL changes, before transaction COMMIT"
                    if boundary == "before"
                    else "after SQLite COMMIT, before HTTP acknowledgment"
                ),
                "priorHeadChangedAfterReopen": changed,
                "replayedExactlyOnce": True,
                "assetHash": digest,
            }
    return evidence


def measured_starts(python, project, scratch):
    runs = []
    cancelled = {}
    with sync_playwright() as pw:
        for i in range(5):
            start = time.perf_counter()
            with service(python, project, scratch) as (proc, link):
                launcher_ms = (time.perf_counter() - start) * 1000
                browser = pw.chromium.launch()
                try:
                    page = browser.new_page(viewport={"width": 1360, "height": 900})
                    page.set_default_timeout(10000)
                    page.goto(link)
                    expect(page.get_by_role("heading", name="Notebook", exact=True)).to_be_visible()
                    entry = page.get_by_role("textbox", name="Passage", exact=True)
                    expect(entry).to_be_editable()
                    entry.focus()
                    expect(entry).to_be_focused()
                    page.evaluate(
                        "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
                    )
                    elapsed = (time.perf_counter() - start) * 1000
                    runs.append(
                        {
                            "start": i + 1,
                            "oneTimeLinkAvailable_ms": round(launcher_ms, 2),
                            "visibleNotebookAndFocusedEditablePassage_ms": round(elapsed, 2),
                        }
                    )
                    if i == 4:
                        address = origin(link)
                        csrf = page.request.get(address + "/v1/session").json()["csrf"]
                        headers = {"Origin": address, "X-CSRF-Token": csrf}
                        job = page.request.post(address + "/v1/archives", headers=headers)
                        assert job.ok
                        key = job.json()["id"]
                        path = address + "/v1/archives/" + key
                        deadline = time.monotonic() + 120
                        while time.monotonic() < deadline:
                            status = page.request.get(path).json()
                            event = status["progress"]
                            if event["phase"] == "assets" and event["completed"] > 0:
                                break
                            assert status["status"] == "running", status["status"]
                            time.sleep(0.03)
                        else:
                            raise AssertionError("Archive did not report copied asset bytes.")
                        assert page.request.post(path + "/cancel", headers=headers).ok
                        for _ in range(300):
                            if page.request.get(path).json()["status"] == "cancelled":
                                break
                            time.sleep(0.025)
                        else:
                            raise AssertionError("The cancelled job did not stop.")
                        assert page.request.get(path + "/download").status == 409
                        cancelled = {
                            "phaseObserved": event["phase"],
                            "bytesAtCancel": event["completed"],
                            "totalBytes": event["total"],
                            "finalStatus": "cancelled",
                            "downloadStatus": 409,
                        }
                        again = page.request.post(address + "/v1/archives", headers=headers)
                        assert again.ok
                        interrupted_key = again.json()["id"]
                        partials = []
                        for _ in range(600):
                            partials = list(
                                (project / "cache" / "exports").glob(
                                    "session-*/.worldroom-archive-incomplete-*"
                                )
                            )
                            if any(f.stat().st_size > 16384 for f in partials):
                                break
                            time.sleep(0.025)
                        else:
                            raise AssertionError("Running archive did not write staged bytes.")
                        interrupted_head = page.request.get(
                            address + "/v1/state?compact=true&surface=index"
                        ).json()["revision"]
                        kill_tree(proc)
                    version = browser.version
                finally:
                    browser.close()
    with service(python, project, scratch) as (_, link), owner(link) as client:
        recovered = client.get("/v1/state?compact=true&surface=index").json()
        assert recovered["revision"] == interrupted_head
        assert client.get("/v1/archives/" + interrupted_key).status_code == 404
        assert all(not f.exists() for f in partials)
    return {
        "runs": runs,
        "chromium": version,
        "worstToUsable_ms": max(r["visibleNotebookAndFocusedEditablePassage_ms"] for r in runs),
        "method": "Five distinct CLI service processes and five fresh headless Chromium processes/contexts on a warm OS cache. Timer starts before spawning the CLI and ends after an editable notebook field receives real browser focus and two animation frames.",
        "archiveJobCancellation": cancelled,
        "interruptedArchive": {
            "serviceKilledAfterStagedBytes": True,
            "worldHeadPreserved": True,
            "preCrashJobAfterRestart": 404,
            "privateTemporaryArchiveRemoved": True,
        },
    }


def existing_browser_starts(python, project, scratch):
    results = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            for _ in range(5):
                start = time.perf_counter()
                with service(python, project, scratch) as (_, link):
                    context = browser.new_context(viewport={"width": 1360, "height": 900})
                    try:
                        page = context.new_page()
                        page.goto(link)
                        expect(
                            page.get_by_role("heading", name="Notebook", exact=True)
                        ).to_be_visible()
                        field = page.get_by_role("textbox", name="Passage", exact=True)
                        expect(field).to_be_editable()
                        field.focus()
                        expect(field).to_be_focused()
                        page.evaluate(
                            "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
                        )
                        results.append(round((time.perf_counter() - start) * 1000, 2))
                    finally:
                        context.close()
        finally:
            browser.close()
    return {
        "usable_ms": results,
        "maximum_ms": max(results),
        "method": "Five fresh CLI processes, one already-running headless Chromium process, a new empty browser context for each launch, same visible/editable/focus/two-frame criterion.",
    }


def interrupted_import(python, scratch):
    original = scratch / "crash-project"
    archive = scratch / "restore-input.zip"
    destination = scratch / "restored-project"
    marker = scratch / "restore-boundary"
    with service(python, original, scratch) as (_, link), owner(link) as client:
        expected = client.get("/v1/state").json()["revision"]
        response = client.get("/v1/archive")
        response.raise_for_status()
        archive.write_bytes(response.content)
    boot = """
import os,runpy,threading
from pathlib import Path
from world.storage import Store
load=Store._load_archive
def hold(self,archive,progress=None,cancelled=None):
    def signal(event):
        if event['phase']=='restoring revisions.ndjson':
            Path(os.environ['WORLDROOM_TEST_MARKER']).write_text('inside restore transaction')
            threading.Event().wait(120)
    return load(self,archive,signal,cancelled)
Store._load_archive=hold
runpy.run_module('world',run_name='__main__')
"""
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "WORLDROOM_TEST_MARKER": str(marker)}
    args = ["import", str(archive), str(destination)]
    proc = subprocess.Popen(
        [python, "-c", boot, *args],
        env=env,
        cwd=ROOT,
        start_new_session=os.name != "nt",
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(600):
            if marker.exists():
                break
            time.sleep(0.025)
        else:
            raise RuntimeError("Restore failed to reach the selected transaction boundary.")
    finally:
        kill_tree(proc)
    staged = list(scratch.glob(".world-import-*"))
    assert staged and not destination.exists()
    subprocess.run(
        [python, "-m", "world", *args], env=env, cwd=ROOT, check=True, capture_output=True
    )
    assert not any(path.exists() for path in staged)
    with service(python, destination, scratch) as (_, link), owner(link) as client:
        assert client.get("/v1/state").json()["revision"] == expected
    return {
        "terminatedInsideRestoreTransaction": True,
        "partialDestinationPublished": False,
        "retryRemovedAbandonedStaging": True,
        "restoredHeadMatchedOriginal": True,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--app-python", required=True, type=Path)
    parser.add_argument(
        "--project",
        required=True,
        type=Path,
        help="A disposable populated M3 project, not a working author project",
    )
    parser.add_argument("--scratch", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="reach-service-gate-", dir=args.scratch) as temp:
        scratch = Path(temp).resolve()
        python = str(args.app_python.resolve())
        result = {
            "crashDrill": crash_drill(python, scratch),
            "importCrash": interrupted_import(python, scratch),
            "browser": measured_starts(python, args.project.resolve(), scratch),
            "existingBrowser": existing_browser_starts(python, args.project.resolve(), scratch),
        }
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
