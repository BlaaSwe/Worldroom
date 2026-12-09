"""Same-user registry and browser tickets for the local Worldroom launcher."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import time
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from urllib.parse import urlsplit

TICKET_LIFETIME = 120
_ID = re.compile(r"[0-9a-f]{64}")
_URLSAFE = re.compile(r"[A-Za-z0-9_-]{20,128}")


class LauncherError(RuntimeError):
    pass


def _mac(secret: str, message: str) -> str:
    return hmac.digest(secret.encode("ascii"), message.encode("ascii"), "sha256").hex()


def launcher_proof(secret: str, nonce: str) -> str:
    if not _URLSAFE.fullmatch(nonce):
        raise ValueError("Invalid launcher challenge.")
    return _mac(secret, "identity:" + nonce)


def issue_browser_ticket(secret: str) -> str:
    payload = f"{int(time.time())}.{secrets.token_urlsafe(24)}"
    return f"{payload}.{_mac(secret, 'browser:' + payload)}"


def verify_browser_ticket(secret: str, ticket: str) -> bool:
    issued, sep, body = ticket.partition(".")
    nonce, sep2, sig = body.partition(".")
    if (
        not sep
        or not sep2
        or not re.fullmatch(r"[0-9]{1,12}", issued)
        or not _URLSAFE.fullmatch(nonce)
        or not _ID.fullmatch(sig)
    ):
        return False
    age = time.time() - int(issued)
    return -5 <= age <= TICKET_LIFETIME and hmac.compare_digest(
        sig, _mac(secret, f"browser:{issued}.{nonce}")
    )


def _registry() -> Path:
    override = os.environ.get("WORLDROOM_RUNTIME_DIR")
    if override:
        folder = Path(override).expanduser().resolve()
    elif os.name == "nt":
        # LocalAppData inherits the current account's Windows profile ACL.
        folder = Path(os.environ["LOCALAPPDATA"]) / "Worldroom" / "runtime"
    else:
        folder = Path(os.environ.get("XDG_RUNTIME_DIR") or Path.home() / ".local/state")
        folder = folder / "worldroom"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    if os.name != "nt":
        info = folder.lstat()
        if (
            info.st_uid != os.getuid()
            or not stat.S_ISDIR(info.st_mode)
            or info.st_mode & 0o077
        ):
            raise LauncherError(
                "Worldroom's runtime folder must be private to your OS account."
            )
    return folder


def _project_id(project: Path) -> str:
    return hashlib.sha256(
        os.fsencode(os.path.normcase(str(project.resolve())))
    ).hexdigest()


def _load(handle: str) -> dict | None:
    if not _ID.fullmatch(handle):
        return None
    try:
        row = json.loads((_registry() / (handle + ".json")).read_text(encoding="utf-8"))
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("path"), str)
            or not Path(row["path"]).is_absolute()
            or _project_id(Path(row["path"])) != handle
        ):
            return None
        return row
    except OSError, ValueError, UnicodeError, RuntimeError:
        return None


def record_world(
    project: Path, origin: str | None, secret: str | None, *, name: str | None = None
) -> None:
    """Write under the project's process lock; keep the project available after shutdown."""
    project = project.resolve()
    folder = _registry()
    handle = _project_id(project)
    if not name:
        name = (_load(handle) or {}).get("name") or project.name
    destination = folder / f"{handle}.json"
    temporary = folder / f".{handle}.{secrets.token_hex(8)}.tmp"
    try:
        fd = os.open(temporary, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(
                {
                    "path": str(project),
                    "origin": origin,
                    "secret": secret,
                    "name": name,
                },
                stream,
            )
        # Another launcher may be reading the old file on Windows. The replacement is atomic.
        for attempt in range(10):
            try:
                temporary.replace(destination)
                return
            except PermissionError:
                if attempt == 9:
                    raise
                time.sleep(0.03)
    finally:
        temporary.unlink(missing_ok=True)


def rename_registered_world(project: Path, title: str) -> None:
    row = _load(_project_id(project))
    if row:
        record_world(project, row.get("origin"), row.get("secret"), name=title)


def _active(row: dict | None) -> tuple[str, str] | None:
    if not row:
        return None
    origin, secret = row.get("origin"), row.get("secret")
    if (
        not isinstance(origin, str)
        or not isinstance(secret, str)
        or not _URLSAFE.fullmatch(secret)
    ):
        return None
    try:
        port = urlsplit(origin).port
    except ValueError:
        return None
    if not port or origin != f"http://127.0.0.1:{port}":
        return None
    nonce = secrets.token_urlsafe(24)
    conn = HTTPConnection("127.0.0.1", port, timeout=0.4)
    try:
        conn.request("GET", "/v1/launcher/identity?nonce=" + nonce)
        result = conn.getresponse()
        payload = json.loads(result.read(1024)) if result.status == 200 else {}
        proof = payload.get("proof") if isinstance(payload, dict) else None
        if (
            isinstance(proof, str)
            and _ID.fullmatch(proof)
            and hmac.compare_digest(launcher_proof(secret, nonce), proof)
        ):
            return origin, secret
    except OSError, ValueError, HTTPException:
        return None
    finally:
        conn.close()
    return None


def _boot(project: Path, port: int = 0, demo: bool = False) -> tuple[str, str]:
    project = project.resolve()
    handle = _project_id(project)
    prior = _active(_load(handle))
    if prior:
        return prior
    command = [
        sys.executable,
        "-m",
        "world",
        "_serve",
        str(project),
        "--port",
        str(port),
    ]
    if demo:
        command.append("--demo")
    log_path = _registry() / f"{handle}.log"
    spawn_flags = (
        {
            "creationflags": subprocess.DETACHED_PROCESS
            | subprocess.CREATE_NEW_PROCESS_GROUP
        }
        if os.name == "nt"
        else {"start_new_session": True}
    )
    try:
        with log_path.open("ab", buffering=0) as logfile:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=logfile,
                stderr=subprocess.STDOUT,
                close_fds=True,
                **spawn_flags,
            )
    except OSError as exc:
        raise LauncherError("Couldn't start the local Worldroom server.") from exc
    deadline = time.monotonic() + 20
    exited_at = None
    while time.monotonic() < deadline:
        active = _active(_load(handle))
        if active:
            return active
        if process.poll() is not None:
            # A simultaneous launcher may have won the project lock and still be starting.
            exited_at = exited_at or time.monotonic()
            if time.monotonic() - exited_at > 3:
                break
        time.sleep(0.1)
    raise LauncherError(
        f"Couldn't open {project.name}. See the local startup log: {log_path}"
    )


def project_open_link(project: Path, *, port: int = 0, demo: bool = False) -> str:
    origin, secret = _boot(project, port, demo)
    return origin + "/#token=" + issue_browser_ticket(secret)


def world_open_link(handle: str) -> str:
    row = _load(handle)
    if not row or not (Path(row["path"]) / "project.sqlite").is_file():
        raise ValueError("That world is no longer available on this computer.")
    return project_open_link(Path(row["path"]))


def registered_worlds() -> list[dict]:
    worlds = []
    for path in _registry().glob("*.json"):
        row = _load(path.stem)
        if not row:
            continue
        project = Path(row["path"])
        if not (project / "project.sqlite").is_file():
            continue
        active = _active(row)
        worlds.append(
            {
                "id": path.stem,
                "name": row.get("name") or project.name,
                "path": str(project),
                "origin": active[0] if active else None,
                "running": bool(active),
            }
        )
    return sorted(worlds, key=lambda row: (row["name"].casefold(), row["path"]))
