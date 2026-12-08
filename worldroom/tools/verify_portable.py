"""Verify an extracted Windows distribution without using a host Python installation for the app."""

import argparse
import contextlib
from hashlib import sha256
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.error import URLError
from urllib.request import build_opener, HTTPCookieProcessor, Request
from zipfile import ZipFile


@contextlib.contextmanager
def launch(interpreter, project, config):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PYTHON", "WORLDROOM_"))}
    env.update(WORLDROOM_CONFIG_DIR=str(config), PYTHONDONTWRITEBYTECODE="1")
    p = subprocess.Popen(
        [str(interpreter), "-m", "world", "open", str(project), "--no-browser"],
        cwd=config,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        p.stdout.readline()
        origin = p.stdout.readline().strip().removeprefix("Local address: ")
        token = p.stdout.readline().strip().split("#token=", 1)[-1]
        assert re.fullmatch(r"http://127\.0\.0\.1:[0-9]+", origin) and len(token) > 20
        opener = build_opener(HTTPCookieProcessor(CookieJar()))
        csrf = ""

        def request(path, payload=None, raw=False):
            body = json.dumps(payload).encode() if payload is not None else None
            req = Request(
                origin + path,
                data=body,
                headers={
                    "Origin": origin,
                    "X-CSRF-Token": csrf,
                    "Content-Type": "application/json",
                },
            )
            with opener.open(req, timeout=30) as resp:
                data = resp.read()
                return data if raw else json.loads(data)

        deadline = time.monotonic() + 15
        while True:
            try:
                csrf = request("/v1/session", {"token": token})["csrf"]
                break
            except URLError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
        yield request
    finally:
        p.terminate()
        p.wait(timeout=15)
        p.stdout.close()
        p.stderr.close()


def verify(zip_path, browser_python=None):
    with tempfile.TemporaryDirectory(prefix="worldroom-release-") as work:
        temp = Path(work)
        with ZipFile(zip_path) as z:
            assert z.testzip() is None
            assert not any(
                n.endswith(("project.sqlite", ".pyc")) or "/.git/" in n for n in z.namelist()
            )
            z.extractall(temp)
        root = temp / "Worldroom"
        interpreter = root / "runtime" / "python.exe"
        for file in (
            "plans/PRODUCT-PLAN.md",
            "plans/TECHNICAL-DESIGN.md",
            "plans/IMPLEMENTATION-PLAN.md",
            "plans/BUILD-HANDOFF.md",
            "RELEASE-GATES.md",
            "PLAN-AUDIT.md",
            "tools/creator_gates.py",
            "examples/tern-reach-expectations.json",
            "examples/tern-reach.owner.zip",
        ):
            assert (root / file).is_file(), file
        assert not (root / "worlds").exists()
        assert (root / "Start-Worldroom.cmd").is_file()
        first = temp / "created"
        restored = temp / "restored"
        config = temp / "config"
        config.mkdir()
        example = root / "examples/tern-reach.owner.zip"
        inspected = subprocess.run(
            [str(interpreter), "-m", "world", "inspect", str(example)],
            cwd=temp,
            capture_output=True,
            check=True,
        )
        assert json.loads(inspected.stdout)["supported"]
        with launch(interpreter, first, config) as app:
            runtime = app("/v1/health")
            assert (
                runtime["ready"]
                and all(runtime["checks"].values())
                and runtime["sqlite"] == "3.54.1"
            )
            assert b"Worldroom" in app("/", raw=True) and b"import " in app(
                "/dist/app.js", raw=True
            )
            cover = app("/art/cairn-quay.webp", raw=True)
            assert cover[:4] == b"RIFF" and cover[8:12] == b"WEBP"
            for font in ("BricolageGrotesque.ttf", "HedvigLettersSerif.ttf"):
                assert app("/fonts/" + font, raw=True)[:4] == b"\x00\x01\x00\x00"
            state = app("/v1/state")
            demo = app("/v1/demo", {"expectedHead": state["revision"]})
            state = app("/v1/state")
            choice = app(
                "/v1/adoptions/preview",
                {"target": "main", "source": "Open Kiln", "selected": ["A", "B"]},
            )
            rev = app(
                "/v1/adoptions",
                {
                    "target": "main",
                    "source": "Open Kiln",
                    "selected": ["A", "B"],
                    "key": "portable",
                    "expectedHead": choice["targetHead"],
                    "sourceHead": choice["sourceHead"],
                    "preview": choice["preview"],
                    "digest": choice["digest"],
                },
            )
            audience = app("/v1/export?format=json&profile=campaign&view=player")
            assert "reserve coil" not in json.dumps(audience) and len(
                audience["manifest"]["items"]
            ) == len(audience["records"])
            archive = temp / "owner.zip"
            archive.write_bytes(app("/v1/archive", raw=True))
        proc = subprocess.run(
            [str(interpreter), "-m", "world", "import", str(archive), str(restored)],
            cwd=temp,
            capture_output=True,
            timeout=90,
        )
        assert proc.returncode == 0
        with launch(interpreter, restored, config) as app:
            reopened = app("/v1/state")
            assert (
                reopened["revision"] == rev["revision"]
                and reopened["branches"]["Open Kiln"] == demo["revisions"]["x1"]
            )
            names = {r["fixtureAlias"]: r for r in reopened["records"] if r.get("fixtureAlias")}
            assert names["F1"]["value"] is True and names["I1"]["mode"] == "analogy"
            assert (
                names["Venue"]["value"]["ref"] == names["EastLoft"]["id"]
                and "Circle" in names
                and "Sign" not in names
            )
            assert app("/v1/export?format=json&profile=campaign&view=player") == audience
            account = app("/v1/assertions?view=player&mode=testimony&reveal=1")
            assert len(account["records"]) == 1
            assert "Antennae" not in json.dumps(audience)
        receipt = {
            "service": runtime,
            "sha256": sha256(zip_path.read_bytes()).hexdigest(),
            "archiveBytes": zip_path.stat().st_size,
            "ownerRoundTripBytes": archive.stat().st_size,
            "restoredRecords": len(reopened["records"]),
            "publicEntries": len(audience["records"]),
            "partialAdoption": ["A", "B"],
            "retainedVenue": "East Loft",
            "portableRuntime": json.loads((root / "runtime-manifest.json").read_text())["python"],
        }
        if browser_python:
            evidence = temp / "browser.json"
            environment = {
                k: v
                for k, v in os.environ.items()
                if not k.startswith(("WORLDROOM_", "PYTHON"))
                and k not in {"OPENAI_API_KEY", "ANTHROPIC_API_KEY"}
            }
            environment.update(
                WORLDROOM_PYTHON=str(interpreter),
                WORLDROOM_UI_EVIDENCE=str(evidence),
                PYTHONDONTWRITEBYTECODE="1",
            )
            run = subprocess.run(
                [str(browser_python), str(root / "tests/browser_workflows.py")],
                cwd=root,
                env=environment,
                timeout=420,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if run.returncode:
                raise RuntimeError("Packaged browser verification failed.\n" + run.stderr[-3500:])
            receipt["browser"] = json.loads(evidence.read_text(encoding="utf-8"))
            assert receipt["browser"]["pageErrors"] == []
        return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("zip", type=Path)
    parser.add_argument(
        "--browser-python",
        type=Path,
        help="Also drive the extracted application using this Playwright interpreter and its locally installed Chromium.",
    )
    parser.add_argument("--receipt", type=Path, help="Save the result bound to the exact ZIP hash.")
    args = parser.parse_args()
    result = verify(
        args.zip.resolve(), args.browser_python.resolve() if args.browser_python else None
    )
    if args.receipt:
        args.receipt.write_text(
            json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
    print(
        json.dumps(
            {k: v for k, v in result.items() if k != "browser"}
            | (
                {
                    "browserJourneys": len(result["browser"]["steps"]),
                    "focusedBrowserChecks": len(result["browser"]["planWorkflowChecks"]),
                    "pageErrors": result["browser"]["pageErrors"],
                }
                if "browser" in result
                else {}
            ),
            indent=2,
        )
    )
