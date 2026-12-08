"""Optional read-only OCI extension runner. Grants are local and image-specific."""

from contextlib import closing
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
import uuid

from .application import now, stable
from .domain import canonical, fail
from .integrations.policy import config_dir


def verify_descriptor(record, contracts):
    if not record or record.get("kind") != "Extension" or record.get("contract") not in contracts:
        fail("UNSUPPORTED_EXTENSION", "Select a supported extension contract.")
    for field in ("descriptorVersion", "minDomainVersion", "minFormatVersion"):
        if type(record.get(field, 1)) is not int or record.get(field, 1) != 1:
            fail("UNSUPPORTED_EXTENSION", "This extension requires an unsupported " + field + ".")
    if not isinstance(record.get("select", {}), dict):
        fail("BAD_EXTENSION", "Declare the selection as an object.")


class Extensions:
    def __init__(self, room):
        self.room = room
        self.instance = stable(room.store.project_id, str(room.store.path))
        self.db = config_dir() / "extension-permissions.sqlite"
        self.db.parent.mkdir(exist_ok=True, parents=True)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS extension_grants(instance TEXT,id TEXT,policy TEXT,PRIMARY KEY(instance,id))"
            )
        self.slot = threading.BoundedSemaphore(1)

    def descriptor(self, identity, branch):
        r = self.room.store.lookup(branch, identity)
        verify_descriptor(r, {"worldroom.oci-view/1", "worldroom.oci-check/1"})
        if not isinstance(r.get("imageId"), str) or not re.fullmatch(
            r"sha256:[0-9a-f]{64}", r["imageId"]
        ):
            fail("BAD_IMAGE", "Pin the installed image by its complete SHA-256 ID.")
        return r

    @staticmethod
    def local_docker():
        docker = shutil.which("docker")
        if not docker:
            fail("RUNNER_UNAVAILABLE", "Executable extensions use a local Docker Engine.", 503)
        host = os.environ.get("DOCKER_HOST")
        if not host:
            try:
                probe = subprocess.run(
                    [docker, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
                    timeout=5,
                    capture_output=True,
                    check=True,
                )
                host = probe.stdout.decode().strip()
            except (OSError, ValueError, subprocess.SubprocessError):
                fail("RUNNER_UNAVAILABLE", "The local container engine is unavailable.", 503)
        if not host.startswith(("npipe:////./pipe/", "unix:///")):
            fail(
                "RUNNER_UNAVAILABLE",
                "Only a local socket or Windows named pipe may run this extension.",
                403,
            )
        return docker

    def approve(self, identity, branch, body):
        record = self.descriptor(identity, branch)
        if body.get("imageId") != record["imageId"] or body.get("confirm") is not True:
            fail(
                "CONSENT_REQUIRED",
                "Review and approve the pinned image and data fields first.",
                403,
            )
        view = body.get("view", "player")
        fields = body.get("fields", ["id", "kind", "title"])
        if (
            not isinstance(view, str)
            or view not in {"author", "player", "reader", "developer", "gm", "collaborator"}
            or not isinstance(fields, list)
            or not fields
            or not all(
                isinstance(f, str) and f in {"id", "kind", "title", "text", "mode", "refs"}
                for f in fields
            )
        ):
            fail("BAD_GRANT", "Choose allowed output fields and a disclosure view.")
        limit = body.get("limit", 40)
        reveal = body.get("reveal", 1)
        if type(limit) is not int or not 1 <= limit <= 100 or type(reveal) is not int or reveal < 0:
            fail("BAD_GRANT", "Invalid run limits.")
        docker = self.local_docker()
        try:
            actual = subprocess.run(
                [docker, "image", "inspect", "--format", "{{.Id}}", record["imageId"]],
                capture_output=True,
                timeout=8,
                check=True,
            )
        except (OSError, subprocess.SubprocessError):
            fail("IMAGE_UNAVAILABLE", "Install the approved image locally before pairing it.", 409)
        if actual.stdout.decode().strip() != record["imageId"]:
            fail("IMAGE_MISMATCH", "Local image identity differs.")
        policy = {
            "imageId": record["imageId"],
            "descriptorVersion": record["version"],
            "branch": branch,
            "fields": fields,
            "view": view,
            "reveal": reveal,
            "limit": limit,
            "expiresAt": time.time() + 86400,
        }
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(
                "INSERT OR REPLACE INTO extension_grants VALUES(?,?,?)",
                (self.instance, identity, canonical(policy)),
            )
        return policy

    def revoke(self, identity):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(
                "DELETE FROM extension_grants WHERE instance=? AND id=?", (self.instance, identity)
            )
        return {"revoked": identity}

    def run(self, identity, branch):
        with closing(sqlite3.connect(self.db)) as db:
            row = db.execute(
                "SELECT policy FROM extension_grants WHERE instance=? AND id=?",
                (self.instance, identity),
            ).fetchone()
        record = self.descriptor(identity, branch)
        policy = json.loads(row[0]) if row else {}
        if (
            policy.get("branch") != branch
            or policy.get("expiresAt", 0) < time.time()
            or policy.get("descriptorVersion") != record["version"]
            or policy.get("imageId") != record["imageId"]
        ):
            fail(
                "CONSENT_REQUIRED",
                "This installation must approve this revision of the extension.",
                403,
            )
        data, revision = self.room.records(branch, None, policy["view"], policy["reveal"])
        rows = [
            {f: r[f] for f in policy["fields"] if f in r}
            for r in sorted(data.values(), key=lambda x: x["id"])
            if not record.get("select", {}).get("kind") or r["kind"] == record["select"]["kind"]
        ][: policy["limit"]]
        packet = canonical({"contract": record["contract"], "records": rows}).encode()
        if len(packet) > 262144:
            fail("EXTENSION_BUDGET", "The selected records exceed the input budget.")
        if not self.slot.acquire(blocking=False):
            fail("BUSY", "An extension is already running.", 429)
        try:
            output = self._execute(record["imageId"], packet)
        finally:
            self.slot.release()
        with closing(sqlite3.connect(self.db)) as db:
            valid = db.execute(
                "SELECT policy FROM extension_grants WHERE instance=? AND id=?",
                (self.instance, identity),
            ).fetchone()
        latest = self.descriptor(identity, branch)
        if (
            not valid
            or valid[0] != row[0]
            or latest["version"] != record["version"]
            or policy["expiresAt"] < time.time()
        ):
            fail("CONSENT_REQUIRED", "Extension permission changed during execution.", 403)
        _, current = self.room.records(branch, None, policy["view"], policy["reveal"])
        if current != revision:
            fail("STALE_VIEW", "The permitted records changed. Run again.", 409)
        key = "rows" if record["contract"] == "worldroom.oci-view/1" else "findings"
        if (
            not isinstance(output, dict)
            or not isinstance(output.get(key), list)
            or len(output[key]) > 200
        ):
            fail("BAD_EXTENSION_OUTPUT", "The extension did not return the agreed report format.")
        receipt = {
            "id": str(uuid.uuid4()),
            "imageId": record["imageId"],
            "revision": revision,
            "at": now(),
            "recordCount": len(rows),
            "scope": policy["view"],
            "result": output[key],
            "type": key,
        }
        self.room.save("extension-run", receipt["id"], receipt)
        return receipt

    def _execute(self, image, packet):
        docker = self.local_docker()
        name = "worldroom-" + uuid.uuid4().hex
        args = [
            docker,
            "run",
            "--rm",
            "--pull=never",
            "--name",
            name,
            "--network=none",
            "--read-only",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges",
            "--pids-limit=64",
            "--memory=128m",
            "--cpus=0.5",
            "--user=65534:65534",
            "--log-driver=none",
            "-i",
            image,
        ]
        with tempfile.TemporaryFile() as incoming:
            incoming.write(packet)
            incoming.seek(0)
            proc = subprocess.Popen(
                args, stdin=incoming, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
            )
            content = bytearray()
            over = threading.Event()

            def read():
                with proc.stdout as pipe:
                    while chunk := pipe.read(8192):
                        if len(content) + len(chunk) > 262144:
                            over.set()
                            break
                        content.extend(chunk)

            reader = threading.Thread(target=read, daemon=True)
            reader.start()
            deadline = time.monotonic() + 10
            while proc.poll() is None and not over.is_set() and time.monotonic() < deadline:
                time.sleep(0.025)
            if proc.poll() is None or over.is_set():
                proc.kill()
                proc.wait()
                subprocess.run(
                    [docker, "rm", "-f", name],
                    timeout=5,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                fail("EXTENSION_LIMIT", "The container exceeded its output or time budget.")
            reader.join(1)
            if proc.returncode or over.is_set():
                fail("EXTENSION_FAILED", "The extension did not produce a bounded report.")
            try:
                return json.loads(content)
            except (ValueError, RecursionError):
                fail("BAD_EXTENSION_OUTPUT", "Expected one JSON report.")
