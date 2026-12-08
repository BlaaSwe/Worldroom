"""Local credentials and grants. None of this database belongs in a world archive."""

from __future__ import annotations

import hashlib
import hmac
from contextlib import closing
import json
import os
from pathlib import Path
import secrets
import sqlite3
import sys
import time
import uuid

from fastapi import HTTPException


def fail(status: int, code: str):
    raise HTTPException(status, code)


def digest(value) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def integer(body, name, default, minimum, maximum):
    value = body.get(name, default)
    if type(value) is not int or not minimum <= value <= maximum:
        fail(422, f"invalid {name}")
    return value


def vault_key(provider: str, value: str | None = None, *, clear=False):
    """Only allow platform vault backends. Environment credentials bypass the vault."""
    envname = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}.get(provider)
    if not clear and value is None and envname and os.environ.get(envname):
        return os.environ[envname]
    try:
        import keyring

        backend = keyring.get_keyring()
        if type(backend).__module__ == "keyring.backends.chainer":
            backends = backend.backends
        else:
            backends = [backend]
        approved = {"keyring.backends.Windows", "keyring.backends.macOS", "keyring.backends.SecretService"}
        backend = next((b for b in backends if type(b).__module__ in approved), None)
        if backend is None:
            raise RuntimeError("no supported OS vault backend")
        if clear:
            if backend.get_password("Worldroom", provider) is not None:
                backend.delete_password("Worldroom", provider)
            return True
        if value is not None:
            backend.set_password("Worldroom", provider, value)
            return True
        return backend.get_password("Worldroom", provider)
    except Exception:
        if value is not None or clear:
            fail(503, "OS credential vault unavailable. Configure credentials in the service environment.")
        return None


def config_dir():
    override = os.environ.get("WORLDROOM_CONFIG_DIR")
    if override:
        return Path(override)
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "Worldroom"
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/Worldroom"
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "worldroom"


class Grants:
    def __init__(self, store, origin=None):
        with closing(store.connect()) as db:
            dbpath = db.execute("PRAGMA database_list").fetchone()[2]
        self.instance = digest([str(store.project_id), str(Path(dbpath).resolve())])
        directory = config_dir()
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.path = directory / "grants.sqlite"
        with closing(self.connect()) as con, con:
            con.execute(
                """CREATE TABLE IF NOT EXISTS grants (
                id TEXT PRIMARY KEY, instance TEXT NOT NULL, token_hash TEXT UNIQUE NOT NULL,
                policy TEXT NOT NULL, expires REAL NOT NULL, remaining INTEGER NOT NULL,
                revoked INTEGER NOT NULL DEFAULT 0)"""
            )
            con.execute("CREATE TABLE IF NOT EXISTS instances (id TEXT PRIMARY KEY, origin TEXT NOT NULL)")
            con.execute(
                """CREATE TABLE IF NOT EXISTS reservations
              (gid TEXT NOT NULL, command TEXT NOT NULL, fingerprint TEXT NOT NULL, operations INTEGER NOT NULL,
               PRIMARY KEY(gid,command))"""
            )
            con.execute(
                "CREATE TABLE IF NOT EXISTS profiles (name TEXT PRIMARY KEY, instance TEXT NOT NULL, gid TEXT NOT NULL)"
            )
            if origin:
                con.execute("INSERT OR REPLACE INTO instances VALUES(?,?)", (self.instance, origin))
        if os.name != "nt":
            self.path.chmod(0o600)

    def connect(self):
        con = sqlite3.connect(self.path, timeout=5)
        con.row_factory = sqlite3.Row
        return con

    def create(self, policy, ttl, calls):
        gid = str(uuid.uuid4())
        token = gid + "." + secrets.token_urlsafe(36)
        with closing(self.connect()) as con, con:
            con.execute(
                "INSERT INTO grants VALUES(?,?,?,?,?,?,0)",
                (gid, self.instance, digest(token), json.dumps(policy), time.time() + ttl * 60, calls),
            )
            row = con.execute("SELECT * FROM grants WHERE id=?", (gid,)).fetchone()
        return {**self.public(row), "token": token}

    @staticmethod
    def public(row):
        return {
            **json.loads(row["policy"]),
            "id": row["id"],
            "expiresAt": int(row["expires"]),
            "remaining": row["remaining"],
            "revoked": bool(row["revoked"]),
        }

    def list(self):
        with closing(self.connect()) as con:
            return [
                self.public(r)
                for r in con.execute(
                    "SELECT * FROM grants WHERE instance=? ORDER BY rowid DESC", (self.instance,)
                )
            ]

    def revoke(self, gid):
        with closing(self.connect()) as con, con:
            if (
                con.execute(
                    "UPDATE grants SET revoked=1 WHERE instance=? AND id=?", (self.instance, gid)
                ).rowcount
                == 0
            ):
                fail(404, "grant not found")

    def answer_challenge(self, gid, nonce):
        if len(nonce) != 48 or len(gid) != 36 or any(c not in "0123456789abcdef" for c in nonce):
            fail(404, "grant unavailable")
        with closing(self.connect()) as con:
            row = con.execute(
                "SELECT token_hash FROM grants WHERE id=? AND instance=? AND revoked=0 AND expires>?",
                (gid, self.instance, time.time()),
            ).fetchone()
        if not row:
            fail(404, "grant unavailable")
        proof = hmac.digest(bytes.fromhex(row[0]), (self.instance + "|" + nonce).encode(), "sha256").hex()
        return {"instance": self.instance, "proof": proof}

    def reserve_writes(self, grant, key, payload, count):
        fingerprint = digest(payload)
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            prior = con.execute(
                "SELECT fingerprint FROM reservations WHERE gid=? AND command=?", (grant["id"], key)
            ).fetchone()
            if prior:
                if prior[0] != fingerprint:
                    fail(409, "write reservation reused with different payload")
                return
            used = con.execute(
                "SELECT coalesce(sum(operations),0) FROM reservations WHERE gid=?", (grant["id"],)
            ).fetchone()[0]
            if used + count > grant["maxOperations"]:
                fail(429, "grant operation budget exhausted")
            con.execute("INSERT INTO reservations VALUES(?,?,?,?)", (grant["id"], key, fingerprint, count))

    def authorize(self, authorization, action=None, consume=True):
        if not authorization.startswith("Bearer ") or len(authorization) > 160:
            fail(401, "restricted bridge credential required")
        token_hash = digest(authorization[7:])
        with closing(self.connect()) as con, con:
            con.execute("BEGIN IMMEDIATE")
            row = con.execute(
                "SELECT * FROM grants WHERE instance=? AND token_hash=?", (self.instance, token_hash)
            ).fetchone()
            if not row or row["revoked"] or row["expires"] <= time.time():
                fail(401, "restricted credential unavailable")
            policy = self.public(row)
            if action and action not in policy["actions"]:
                fail(403, "action outside grant")
            if consume:
                if row["remaining"] <= 0:
                    fail(429, "grant call limit")
                con.execute("UPDATE grants SET remaining=remaining-1 WHERE id=?", (row["id"],))
            return policy


def paired_profile(name, value=None):
    if not name or len(name) > 100:
        raise ValueError("invalid bridge profile")
    path = config_dir() / "grants.sqlite"
    if not path.is_file():
        raise ValueError("no local project registration; open Worldroom")
    with closing(sqlite3.connect(path)) as con, con:
        if value is not None:
            con.execute("INSERT OR REPLACE INTO profiles VALUES(?,?,?)", (name, *value))
        record = con.execute(
            "SELECT p.instance,p.gid,i.origin FROM profiles p JOIN instances i ON p.instance=i.id WHERE p.name=?",
            (name,),
        ).fetchone()
    if not record:
        raise ValueError("unknown bridge profile or service registration")
    return record
