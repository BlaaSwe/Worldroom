"""Local world history. All head changes and their receipts share one SQLite transaction."""

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import time
import uuid
import zipfile
from collections import Counter
from datetime import datetime, timezone


class DomainError(Exception):
    def __init__(self, code, message, status=400, details=None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = {} if details is None else details


def _json(value):
    try:
        return json.dumps(
            value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        )
    except (ValueError, TypeError, RecursionError) as exc:
        raise DomainError("BAD_REQUEST", "Expected finite JSON data") from exc


def _uuid():
    return str(uuid.uuid4())


def _now():
    return datetime.now(timezone.utc).isoformat()


def _digest(data):
    return hashlib.sha256(data).hexdigest()


_ARCHIVE_BYTES = 2_500_000_000
_ARCHIVE_MEMBERS = 10_000
_ARCHIVE_LINE_BYTES = 250_000_000
_ARCHIVE_FEATURES = {"worldroom.first-parent-deltas/1", "worldroom.immutable-evidence/1"}


def _archive_json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON field in archive")
            result[key] = value
        return result

    def nonfinite(value):
        raise ValueError("Non-finite archive number")

    return json.loads(data, object_pairs_hook=unique, parse_constant=nonfinite)


def _progress(callback, cancelled, phase, completed, total, unit):
    if cancelled and cancelled():
        raise DomainError("CANCELLED", "Operation cancelled before publication", 409)
    if callback:
        callback({"phase": phase, "completed": completed, "total": total, "unit": unit})


def _name(value, label):
    if (
        not isinstance(value, str)
        or not value.strip()
        or len(value) > 512
        or any(ord(c) < 32 for c in value)
    ):
        raise DomainError("BAD_REQUEST", "Invalid " + label)
    return value


def _version(state, identity):
    return state.get(identity, {}).get("version")


def _content(record):
    return {k: v for k, v in record.items() if k != "version"} if record is not None else None


def _plain(record):
    return (
        isinstance(record, dict)
        and record.get("kind") in {"Block", "Document", "Note", "Entity", "Source"}
        and record.keys() <= {"id", "kind", "title", "text", "version", "visibility", "aliases"}
    )


def _has_rules(db):
    return (
        db.execute(
            """SELECT 1 FROM versions WHERE
        json_extract(payload,'$.kind')='Rule' AND json_extract(payload,'$.enforcement')='required' LIMIT 1"""
        ).fetchone()
        is not None
    )


def _blob_ids(value):
    if isinstance(value, dict):
        for key, entry in value.items():
            if key == "blob" and isinstance(entry, str):
                yield entry
            else:
                yield from _blob_ids(entry)
    elif isinstance(value, list):
        for entry in value:
            yield from _blob_ids(entry)


def _typed_refs(value):
    if isinstance(value, dict):
        if "ref" in value and isinstance(value["ref"], str):
            yield value["ref"]
        for entry in value.values():
            yield from _typed_refs(entry)
    elif isinstance(value, list):
        for entry in value:
            yield from _typed_refs(entry)


def _fsync_dir(path):
    if os.name != "nt":
        fd = os.open(path, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _remote_project_volume(path):
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes

    root = path.anchor
    get_drive_type = ctypes.WinDLL("kernel32", use_last_error=True).GetDriveTypeW
    get_drive_type.argtypes = [wintypes.LPCWSTR]
    get_drive_type.restype = wintypes.UINT
    return (
        root.startswith("\\\\?\\UNC\\")
        or (root.startswith("\\\\") and not root.startswith("\\\\?\\"))
        or get_drive_type(root) == 4
    )


def _process_alive(pid):
    if type(pid) is not int or not 1 <= pid < 2**32:
        return True
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        system = ctypes.WinDLL("kernel32", use_last_error=True)
        system.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        system.OpenProcess.restype = wintypes.HANDLE
        system.CloseHandle.argtypes = [wintypes.HANDLE]
        system.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        handle = system.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            return ctypes.get_last_error() != 87  # ERROR_INVALID_PARAMETER for a missing PID
        try:
            code = wintypes.DWORD()
            return not system.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value == 259
        finally:
            system.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def _discard_interrupted_restores(destination, prefix, marker_name=".worldroom-restore-pending"):
    """A retry only removes marked dead-session staging for this exact destination."""
    for candidate in destination.parent.glob(prefix + "*"):
        if not candidate.is_dir() or candidate.resolve() != candidate:
            continue
        marker = candidate / marker_name
        try:
            if marker.is_symlink() or marker.stat().st_size > 8192:
                continue
            owner = json.loads(marker.read_text(encoding="utf-8"))
            if owner.get("destination") != str(destination) or _process_alive(owner.get("pid")):
                continue
            expected = {
                marker_name,
                "project.sqlite",
                "project.sqlite-wal",
                "project.sqlite-shm",
                "project.sqlite-journal",
                "blobs",
                "blobs/sha256",
            }
            files = list(candidate.rglob("*"))
            if any(
                path.resolve() != path
                or not (
                    path.relative_to(candidate).as_posix() in expected
                    or re.fullmatch(
                        r"blobs/sha256/[a-f0-9]{2}(?:/(?:[a-f0-9]{64}|\.worldroom-stage-[\w-]+))?",
                        path.relative_to(candidate).as_posix(),
                    )
                )
                for path in files
            ):
                continue
            shutil.rmtree(candidate)
        except (OSError, ValueError, TypeError, AttributeError):
            continue


def _publish(source, destination, replace=False):
    """Same-volume rename with the platform's durable publication primitive."""
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        move = ctypes.WinDLL("kernel32", use_last_error=True).MoveFileExW
        move.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
        move.restype = wintypes.BOOL
        flags = 0x8 | (0x1 if replace else 0)  # WRITE_THROUGH and optional REPLACE_EXISTING
        if not move(str(source), str(destination), flags):
            raise ctypes.WinError(ctypes.get_last_error())
    elif replace:
        os.replace(source, destination)
    elif source.is_file():
        # POSIX rename can overwrite an existing file after the initial existence check.
        os.link(source, destination)
        source.unlink()
    else:
        os.rename(source, destination)
    _fsync_dir(destination.parent)


SCHEMA = """
CREATE TABLE IF NOT EXISTS world_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS revisions (
 id TEXT PRIMARY KEY, parent TEXT REFERENCES revisions, merge_parent TEXT REFERENCES revisions,
 actor TEXT NOT NULL, message TEXT NOT NULL, created_at TEXT NOT NULL,
 items TEXT NOT NULL, adoptions TEXT NOT NULL, depth INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS branches (name TEXT PRIMARY KEY, head TEXT NOT NULL REFERENCES revisions);
CREATE TABLE IF NOT EXISTS versions (
 id TEXT PRIMARY KEY, object_id TEXT NOT NULL, payload TEXT NOT NULL, checksum TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS versions_object ON versions(object_id);
CREATE INDEX IF NOT EXISTS versions_required_rule ON versions(object_id)
 WHERE json_extract(payload,'$.kind')='Rule' AND json_extract(payload,'$.enforcement')='required';
CREATE TABLE IF NOT EXISTS deltas (
 revision TEXT NOT NULL REFERENCES revisions, object_id TEXT NOT NULL, version TEXT REFERENCES versions,
 PRIMARY KEY(revision,object_id));
CREATE TABLE IF NOT EXISTS snapshots (revision TEXT PRIMARY KEY REFERENCES revisions, entries TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS deltas_version ON deltas(version);
CREATE INDEX IF NOT EXISTS revisions_with_adoptions ON revisions(id) WHERE adoptions!='[]';
CREATE TABLE IF NOT EXISTS receipts (
 actor TEXT NOT NULL, key TEXT NOT NULL, request_hash TEXT NOT NULL, result TEXT NOT NULL,
 PRIMARY KEY(actor,key));
CREATE TABLE IF NOT EXISTS work_records (
 kind TEXT NOT NULL, id TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY(kind,id));
CREATE TABLE IF NOT EXISTS retention_leases (id TEXT PRIMARY KEY, pid INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS catalog_heads (scope TEXT PRIMARY KEY, rev TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS catalog_entries (
 scope TEXT NOT NULL, object_id TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL, version TEXT NOT NULL,
 PRIMARY KEY(scope,object_id));
CREATE INDEX IF NOT EXISTS catalog_title ON catalog_entries(scope,title COLLATE NOCASE,object_id);
CREATE INDEX IF NOT EXISTS catalog_kind ON catalog_entries(scope,kind,title COLLATE NOCASE,object_id);
CREATE TABLE IF NOT EXISTS catalog_links (
 scope TEXT NOT NULL,source TEXT NOT NULL,target TEXT NOT NULL, PRIMARY KEY(scope,source,target));
CREATE INDEX IF NOT EXISTS catalog_backlinks ON catalog_links(scope,target,source);
CREATE TABLE IF NOT EXISTS history_heads (branch TEXT PRIMARY KEY, rev TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS history_entries (
 branch TEXT NOT NULL,rev TEXT NOT NULL,seq INTEGER NOT NULL,PRIMARY KEY(branch,rev));
CREATE INDEX IF NOT EXISTS history_newest ON history_entries(branch,seq DESC);
CREATE TABLE IF NOT EXISTS search_heads (branch TEXT NOT NULL,history INTEGER NOT NULL,rev TEXT NOT NULL,
 PRIMARY KEY(branch,history));
"""


class Store:
    @staticmethod
    def inspect_format(path):
        """Only read the portable format envelope, even when its semantics are unknown."""
        file = Path(path).resolve() / "project.sqlite"
        if not file.is_file():
            raise DomainError("NOT_FOUND", "Choose an existing Worldroom project", 404)
        with contextlib.closing(sqlite3.connect(file.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA query_only=ON")
            fields = {r[1] for r in db.execute("PRAGMA table_info(world_meta)")}
            if not {"key", "value"} <= fields:
                raise DomainError("FORMAT", "No recognizable project metadata envelope", 422)
            metadata = dict(
                db.execute("SELECT key,value FROM world_meta WHERE key IN ('project_id','format')")
            )
            return {
                "project": metadata.get("project_id"),
                "format": metadata.get("format"),
                "supported": metadata.get("format") == "1",
                "readOnly": True,
            }

    def __init__(self, path):
        self.path = Path(path).resolve()
        if _remote_project_volume(self.path):
            raise DomainError(
                "REMOTE_VOLUME",
                "Open the live project on a local disk. Use an archive to transfer a copy.",
                422,
            )
        self.path.mkdir(parents=True, exist_ok=True)
        self.db_path = self.path / "project.sqlite"
        self.blobs = self.path / "blobs" / "sha256"
        # Inspect the advertised format before any writable pragmas, migrations or directory creation.
        if self.db_path.is_file():
            with contextlib.closing(
                sqlite3.connect(self.db_path.as_uri() + "?mode=ro", uri=True)
            ) as inspect:
                exists = inspect.execute(
                    "SELECT 1 FROM sqlite_schema WHERE name='world_meta'"
                ).fetchone()
                marker = (
                    inspect.execute("SELECT value FROM world_meta WHERE key='format'").fetchone()
                    if exists
                    else None
                )
                if not exists and inspect.execute("SELECT 1 FROM sqlite_schema LIMIT 1").fetchone():
                    raise DomainError(
                        "FORMAT",
                        "This database does not advertise a supported Worldroom project format.",
                        422,
                    )
                if exists and (not marker or marker[0] != "1"):
                    raise DomainError(
                        "FORMAT",
                        "This project needs a compatible storage reader. Its files were left untouched.",
                        422,
                    )
        self.blobs.mkdir(parents=True, exist_ok=True)
        with contextlib.closing(self.connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM world_meta WHERE key='project_id'").fetchone():
                root = _uuid()
                db.executemany(
                    "INSERT INTO world_meta VALUES (?,?)",
                    [("project_id", _uuid()), ("format", "1"), ("projection_format", "2")],
                )
                db.execute(
                    "INSERT INTO revisions VALUES(?,NULL,NULL,?,?,?,'[]','[]',0)",
                    (root, "system", "Create world", _now()),
                )
                db.execute("INSERT INTO branches VALUES('main',?)", (root,))
                db.execute("INSERT INTO catalog_heads VALUES('head/main',?)", (root,))
                db.execute("INSERT INTO history_heads VALUES('main',?)", (root,))
                db.execute(
                    "INSERT INTO history_entries SELECT 'main',id,rowid FROM revisions WHERE id=?",
                    (root,),
                )
                self._create_search(db, "main", False)
                db.execute("INSERT INTO search_heads VALUES('main',0,?)", (root,))
            if db.execute("SELECT value FROM world_meta WHERE key='format'").fetchone()[0] != "1":
                raise DomainError("FORMAT", "This project needs a different storage format", 422)
            if not db.execute(
                "SELECT 1 FROM world_meta WHERE key='projection_format' AND value='2'"
            ).fetchone():
                # Only a pre-existing store can reach this path. Retain unaffected caches.
                affected = db.execute(
                    """SELECT 1 FROM versions WHERE
                    json_type(payload,'$.localizedAliases') IS NOT NULL OR json_type(payload,'$.selectedOption') IS NOT NULL OR
                    json_type(payload,'$.domain') IS NOT NULL OR json_type(payload,'$.range') IS NOT NULL LIMIT 1"""
                ).fetchone()
                if affected:
                    db.execute("DELETE FROM search_heads")
                    db.execute("DELETE FROM catalog_heads")
                db.execute("INSERT OR REPLACE INTO world_meta VALUES('projection_format','2')")
            self.project_id = db.execute(
                "SELECT value FROM world_meta WHERE key='project_id'"
            ).fetchone()[0]
            db.commit()

    def connect(self):
        db = sqlite3.connect(self.db_path, timeout=5.0)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        return db

    @contextlib.contextmanager
    def _transaction(self, write=False):
        with contextlib.closing(self.connect()) as db:
            try:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
                db.commit()
            except sqlite3.OperationalError as exc:
                db.rollback()
                code = (getattr(exc, "sqlite_errorcode", 0) or 0) & 0xFF
                if code == sqlite3.SQLITE_FULL:
                    raise DomainError(
                        "STORAGE_FULL", "The project volume is full. Free space and retry.", 507
                    ) from exc
                if code in (
                    sqlite3.SQLITE_BUSY,
                    sqlite3.SQLITE_LOCKED,
                ):
                    raise DomainError(
                        "BUSY", "The project writer is busy. Retry this request.", 503
                    ) from exc
                raise

    @staticmethod
    def _head(db, branch):
        row = db.execute("SELECT head FROM branches WHERE name=?", (branch,)).fetchone()
        if not row:
            raise DomainError("NOT_FOUND", "Branch does not exist", 404)
        return row[0]

    def head(self, branch="main"):
        with self._transaction() as db:
            return self._head(db, branch)

    def branches(self):
        with self._transaction() as db:
            return dict(db.execute("SELECT name,head FROM branches ORDER BY name"))

    @staticmethod
    def _ancestors(db, rev):
        rows = db.execute(
            """
            WITH RECURSIVE a(id) AS (
              SELECT id FROM revisions WHERE id=?
              UNION SELECT r.parent FROM revisions r JOIN a ON r.id=a.id WHERE r.parent IS NOT NULL
              UNION SELECT r.merge_parent FROM revisions r JOIN a ON r.id=a.id WHERE r.merge_parent IS NOT NULL)
            SELECT id FROM a""",
            (rev,),
        )
        return {r[0] for r in rows}

    @staticmethod
    def _state(db, rev):
        spine = []
        cursor = rev
        entries = {}
        while cursor:
            row = db.execute(
                "SELECT r.parent,s.entries FROM revisions r LEFT JOIN snapshots s ON s.revision=r.id WHERE r.id=?",
                (cursor,),
            ).fetchone()
            if row is None:
                raise DomainError("NOT_FOUND", "Revision does not exist", 404)
            if row["entries"] is not None:
                entries = json.loads(row["entries"])
                break
            spine.append(cursor)
            cursor = row["parent"]
        for step in reversed(spine):
            for identity, version in db.execute(
                "SELECT object_id,version FROM deltas WHERE revision=?", (step,)
            ):
                if version is None:
                    entries.pop(identity, None)
                else:
                    entries[identity] = version
        records = db.execute(
            "SELECT v.object_id,v.payload FROM json_each(?) j JOIN versions v ON v.id=j.value",
            (_json(entries),),
        )
        return {identity: json.loads(payload) for identity, payload in records}

    def state(self, branch="main", rev=None):
        with self._transaction() as db:
            head = self._head(db, branch)
            if rev and rev != head and rev not in self._ancestors(db, head):
                raise DomainError("NOT_FOUND", "Revision is outside this branch's history", 404)
            return self._state(db, rev or head)

    def lookup(self, branch, identity, rev=None):
        """Resolve an object through first-parent deltas; unrelated versions stay on disk."""
        with self._transaction() as db:
            head = self._head(db, branch)
            if rev and rev != head and rev not in self._ancestors(db, head):
                raise DomainError("NOT_FOUND", "Revision is outside this branch's history", 404)
            return self._lookup(db, rev or head, identity)

    def lookup_many(self, branch, identities, rev=None):
        """Historical inspection of a bounded set at one read snapshot."""
        if (
            not isinstance(identities, (tuple, list))
            or not 1 <= len(identities) <= 500
            or not all(isinstance(obj, str) for obj in identities)
        ):
            raise DomainError("BAD_REQUEST", "Supply between one and 500 record identifiers")
        with self._transaction() as db:
            head = self._head(db, branch)
            rev = rev or head
            if rev != head and rev not in self._ancestors(db, head):
                raise DomainError("NOT_FOUND", "Revision is outside this branch's history", 404)
            return self._subset(db, rev, set(identities))

    @staticmethod
    def _lookup(db, cursor, identity):
        while cursor:
            row = db.execute(
                """SELECT r.parent,d.object_id,d.version,s.revision
                FROM revisions r LEFT JOIN deltas d ON d.revision=r.id AND d.object_id=?
                LEFT JOIN snapshots s ON s.revision=r.id WHERE r.id=?""",
                (identity, cursor),
            ).fetchone()
            if row["object_id"] is not None:
                version = row["version"]
                break
            if row["revision"] is not None:
                result = db.execute(
                    "SELECT j.value FROM snapshots s,json_each(s.entries) j WHERE s.revision=? AND j.key=?",
                    (cursor, identity),
                ).fetchone()
                version = result[0] if result else None
                break
            cursor = row["parent"]
        else:
            version = None
        return (
            json.loads(
                db.execute("SELECT payload FROM versions WHERE id=?", (version,)).fetchone()[0]
            )
            if version
            else None
        )

    @staticmethod
    def _subset(db, rev, wanted):
        if not wanted:
            return {}
        remaining = set(wanted)
        versions = []
        while rev and remaining:
            for identity, version in db.execute(
                """SELECT object_id,version FROM deltas
                    WHERE revision=? AND object_id IN (SELECT value FROM json_each(?))""",
                (rev, _json(sorted(remaining))),
            ):
                remaining.remove(identity)
                if version:
                    versions.append(version)
            row = db.execute(
                "SELECT r.parent,s.entries FROM revisions r LEFT JOIN snapshots s ON s.revision=r.id WHERE r.id=?",
                (rev,),
            ).fetchone()
            if row["entries"] is not None:
                entries = json.loads(row["entries"])
                versions.extend(entries[obj] for obj in remaining if obj in entries)
                break
            rev = row["parent"]
        rows = db.execute(
            "SELECT object_id,payload FROM versions WHERE id IN (SELECT value FROM json_each(?))",
            (_json(versions),),
        )
        return {key: json.loads(payload) for key, payload in rows}

    def search(self, branch, query, rev=None, limit=30, history=False):
        """Owner-only lexical index. Each immutable revision has independent ranking statistics."""
        terms = re.findall(r"\w+", str(query), re.UNICODE)[:24]
        if not terms:
            return []
        if type(limit) is not int or not 1 <= limit <= 100:
            raise DomainError("BAD_REQUEST", "Search limit must be between 1 and 100")
        with self._transaction() as db:
            head = self._head(db, branch)
            rev = rev or head
            if head != rev and rev not in self._ancestors(db, head):
                raise DomainError("NOT_FOUND", "Revision is outside this branch's history", 404)
            if (
                rev == head
                and db.execute(
                    "SELECT 1 FROM search_heads WHERE branch=? AND history=? AND rev=?",
                    (branch, int(history), rev),
                ).fetchone()
            ):
                return self._rank(db, branch, history, terms, limit)
        if rev == head:
            with self._transaction(True) as db:
                # If a head moved during rebuild, answer from its frozen history below.
                if self._head(db, branch) == rev:
                    table = self._create_search(db, branch, history)
                    db.execute("DELETE FROM " + table)
                    cache = db.execute(
                        "SELECT 1 FROM catalog_heads WHERE scope=? AND rev=?",
                        ("head/" + branch, rev),
                    ).fetchone()
                    if cache:
                        self._fts_add(
                            db,
                            table,
                            "SELECT version FROM catalog_entries WHERE scope=?",
                            ("head/" + branch,),
                            history,
                        )
                    else:
                        versions = [r["version"] for r in self._state(db, rev).values()]
                        self._fts_add(
                            db, table, "SELECT value FROM json_each(?)", (_json(versions),), history
                        )
                    db.execute(
                        "INSERT OR REPLACE INTO search_heads VALUES(?,?,?)",
                        (branch, int(history), rev),
                    )
                    return self._rank(db, branch, history, terms, limit)
        with self._transaction() as db:
            directory = self.path / "cache" / "search"
            directory.mkdir(parents=True, exist_ok=True)
            path = directory / (
                _digest(_json([self.project_id, rev, history, 2]).encode()) + ".sqlite"
            )
            with contextlib.closing(sqlite3.connect(path, timeout=15)) as index:
                index.execute("BEGIN IMMEDIATE")
                if not index.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='text_index'"
                ).fetchone():
                    index.execute(
                        "CREATE VIRTUAL TABLE text_index USING fts5(version UNINDEXED, title, aliases, body, tokenize='unicode61')"
                    )
                    state = self._state(db, rev)

                    def searchable():
                        for r in state.values():
                            if not history and (
                                r.get("editorial") in {"rejected", "superseded"}
                                or r["kind"] == "Decision"
                            ):
                                continue
                            yield (
                                r["version"],
                                r.get("title", ""),
                                " ".join(
                                    [
                                        *r.get("aliases", []),
                                        *(
                                            a["text"]
                                            for a in r.get("localizedAliases", [])
                                            if isinstance(a, dict)
                                            and isinstance(a.get("text"), str)
                                        ),
                                    ]
                                ),
                                r.get("text", ""),
                            )

                    index.executemany("INSERT INTO text_index VALUES(?,?,?,?)", searchable())
                index.commit()
                match = " OR ".join('"' + term + '"*' for term in terms)
                versions = index.execute(
                    """SELECT version FROM text_index WHERE text_index MATCH ?
                                     ORDER BY bm25(text_index,0,8,6,1),version LIMIT ?""",
                    (match, limit),
                )
                return [
                    json.loads(
                        db.execute("SELECT payload FROM versions WHERE id=?", (row[0],)).fetchone()[
                            0
                        ]
                    )
                    for row in versions
                ]

    @staticmethod
    def _search_table(branch, history):
        return "fts_" + _digest(_json([branch, bool(history)]).encode())

    @classmethod
    def _create_search(cls, db, branch, history):
        table = cls._search_table(branch, history)
        db.execute(
            f"CREATE VIRTUAL TABLE IF NOT EXISTS {table} USING fts5(title, aliases, body, tokenize='unicode61')"
        )
        return table

    @staticmethod
    def _fts_add(db, table, versions_query, params, history):
        include = (
            ""
            if history
            else """AND json_extract(v.payload,'$.kind')!='Decision'
            AND coalesce(json_extract(v.payload,'$.editorial'),'accepted') NOT IN ('rejected','superseded')"""
        )
        db.execute(
            f"""INSERT INTO {table}(rowid,title,aliases,body)
            SELECT v.rowid,json_extract(v.payload,'$.title'),
            trim(coalesce((SELECT group_concat(value,' ') FROM json_each(v.payload,'$.aliases')),'') || ' ' ||
              coalesce((SELECT group_concat(json_extract(value,'$.text'),' ') FROM json_each(v.payload,'$.localizedAliases')),'')),json_extract(v.payload,'$.text')
            FROM versions v WHERE v.id IN ({versions_query}) {include}""",
            params,
        )

    @classmethod
    def _rank(cls, db, branch, history, terms, limit):
        table = cls._search_table(branch, history)
        match = " OR ".join('"' + term + '"*' for term in terms)
        rows = db.execute(
            f"""SELECT v.payload FROM {table} JOIN versions v ON v.rowid={table}.rowid
            WHERE {table} MATCH ? ORDER BY bm25({table},8,6,1),v.id LIMIT ?""",
            (match, limit),
        )
        return [json.loads(row[0]) for row in rows]

    @staticmethod
    def _origin(db, record):
        version = record["version"]
        row = db.execute(
            """SELECT r.id,r.items,r.actor,r.created_at FROM deltas d
                JOIN revisions r ON r.id=d.revision WHERE d.version=? ORDER BY r.rowid LIMIT 1""",
            (version,),
        ).fetchone()
        if row is None:
            row = db.execute(
                """SELECT r.id,r.items,r.actor,r.created_at FROM revisions r,json_each(r.items) i,
                json_each(i.value,'$.ops') o WHERE json_extract(o.value,'$.record.version')=?
                ORDER BY r.rowid LIMIT 1""",
                (version,),
            ).fetchone()
        if row is None:
            raise DomainError(
                "CORRUPT_RECORD", "An immutable object version is missing its introduction", 422
            )
        item, op = next(
            (it, op)
            for it in json.loads(row["items"])
            for op in it["ops"]
            if op.get("record", {}).get("version") == version
        )
        return row, item, op

    def _choice_evidence(self, db, reply):
        option = reply.get("selectedOption") if reply else None
        if not isinstance(option, str):
            return []
        key = (option, reply.get("questionId"))
        while True:
            row, _, op = self._origin(db, reply)
            before = (
                op["before"]
                and db.execute(
                    "SELECT payload FROM versions WHERE id=?", (op["before"],)
                ).fetchone()
            )
            previous = json.loads(before[0]) if before else {}
            if (previous.get("selectedOption"), previous.get("questionId")) != key:
                break
            reply = previous
        revision = row["id"]
        selected = self._lookup(db, revision, option)
        question_ids = [
            reply.get("questionId"),
            *(selected or {}).get("refs", []),
            *reply.get("refs", []),
        ]
        result = []
        for rid in dict.fromkeys(question_ids):
            if not isinstance(rid, str) or rid == option or rid == reply["id"]:
                continue
            record = self._lookup(db, revision, rid)
            if record and (
                record["kind"] in {"Turn", "Question"} or rid == reply.get("questionId")
            ):
                result.append({"id": rid, "version": record["version"]})
        if selected:
            result.append({"id": option, "version": selected["version"]})
        return result

    def choice_evidence(self, branch, reply_id, rev=None):
        with self._transaction() as db:
            head = self._head(db, branch)
            if rev and rev != head and rev not in self._ancestors(db, head):
                raise DomainError("NOT_FOUND", "Revision is outside this branch's history", 404)
            return self._choice_evidence(db, self._lookup(db, rev or head, reply_id))

    def record_version(self, branch, identity, version, rev=None, *, evidence_for=None):
        """Pinned owner evidence inside this branch's history or an explicitly adopted answer."""
        with self._transaction() as db:
            head = self._head(db, branch)
            if rev and rev != head and rev not in self._ancestors(db, head):
                raise DomainError("NOT_FOUND", "Revision is outside this branch's history", 404)
            record = db.execute(
                "SELECT payload FROM versions WHERE id=? AND object_id=?", (version, identity)
            ).fetchone()
            if record:
                data = json.loads(record[0])
                intro, _, _ = self._origin(db, data)
                if intro["id"] in self._ancestors(db, rev or head):
                    return data
                if evidence_for and {"id": identity, "version": version} in self._choice_evidence(
                    db, self._lookup(db, rev or head, evidence_for)
                ):
                    return data
            raise DomainError(
                "NOT_FOUND", "The requested version is outside this evidence context", 404
            )

    def provenance(self, branch, identity, rev=None):
        with self._transaction() as db:
            head = self._head(db, branch)
            rev = rev or head
            if rev != head and rev not in self._ancestors(db, head):
                raise DomainError("NOT_FOUND", "Revision is outside this branch's history", 404)
            record = self._lookup(db, rev, identity)
            if record is None:
                raise DomainError("NOT_FOUND", "Object does not exist in this revision", 404)
            row, origin, _ = self._origin(db, record)
            return {
                "object": identity,
                "version": record["version"],
                "viewRevision": rev,
                "revision": row["id"],
                "item": origin["id"],
                "actor": row["actor"],
                "created_at": row["created_at"],
                "decision": record.get("decision") or {"revision": row["id"], "item": origin["id"]},
                "evidence": record.get("evidence", []),
                "anchors": record.get("anchors", []),
                "choiceEvidence": self._choice_evidence(db, record),
                "readVersions": origin.get("reads", {}),
                "reason": origin.get("reason", ""),
            }

    def history(self, branch="main"):
        with self._transaction() as db:
            head = self._head(db, branch)
            ids = self._ancestors(db, head)
            rows = db.execute(
                "SELECT r.id revision,r.parent,r.merge_parent,r.actor,r.message,r.created_at FROM revisions r JOIN json_each(?) h ON h.value=r.id ORDER BY r.rowid DESC",
                (_json(sorted(ids)),),
            )
            return [dict(row) for row in rows]

    @staticmethod
    def _index_records(db, scope, records):
        from .domain import refs

        db.executemany(
            "INSERT INTO catalog_entries VALUES(?,?,?,?,?)",
            ((scope, r["id"], r["kind"], r["title"], r["version"]) for r in records),
        )

        def links():
            for record in records:
                targets = refs(record) | set(_typed_refs(record))
                targets.update(a["sourceId"] for a in record.get("anchors", []))
                if isinstance(record.get("predicate"), str):
                    targets.add(record["predicate"])
                if isinstance(record.get("decision"), str):
                    targets.add(record["decision"])
                for target in targets:
                    yield scope, record["id"], target

        db.executemany("INSERT INTO catalog_links VALUES(?,?,?)", links())

    def _prime_indexes(self, db, branch, rev):
        state = self._state(db, rev)
        scope = "head/" + branch
        db.execute("DELETE FROM catalog_entries WHERE scope=?", (scope,))
        db.execute("DELETE FROM catalog_links WHERE scope=?", (scope,))
        self._index_records(db, scope, state.values())
        db.execute("INSERT OR REPLACE INTO catalog_heads VALUES(?,?)", (scope, rev))
        db.execute("DELETE FROM history_entries WHERE branch=?", (branch,))
        db.execute(
            "INSERT INTO history_entries SELECT ?,id,rowid FROM revisions WHERE id IN (SELECT value FROM json_each(?))",
            (branch, _json(sorted(self._ancestors(db, rev)))),
        )
        db.execute("INSERT OR REPLACE INTO history_heads VALUES(?,?)", (branch, rev))
        table = self._create_search(db, branch, False)
        db.execute("DELETE FROM " + table)
        self._fts_add(
            db, table, "SELECT version FROM catalog_entries WHERE scope=?", (scope,), False
        )
        db.execute("INSERT OR REPLACE INTO search_heads VALUES(?,0,?)", (branch, rev))

    @contextlib.contextmanager
    def _catalogue(self, branch, revision):
        # A cache miss is rebuilt under the writer lock. Warm reads retain a stable WAL snapshot.
        with self._transaction() as db:
            head = self._head(db, branch)
            rev = revision or head
            if rev != head and rev not in self._ancestors(db, head):
                raise DomainError("NOT_FOUND", "Revision is outside this branch's history", 404)
            scope = "head/" + branch if rev == head else "revision/" + rev
            ready = db.execute("SELECT rev FROM catalog_heads WHERE scope=?", (scope,)).fetchone()
            if ready and ready[0] == rev:
                yield db, scope, rev
                return
        with self._transaction(True) as db:
            # A writer may have advanced the branch since the read snapshot was released.
            if self._head(db, branch) != rev:
                scope = "revision/" + rev
            ready = db.execute("SELECT rev FROM catalog_heads WHERE scope=?", (scope,)).fetchone()
            if not ready or ready[0] != rev:
                state = self._state(db, rev)
                for table in ("catalog_entries", "catalog_links"):
                    db.execute("DELETE FROM " + table + " WHERE scope=?", (scope,))
                self._index_records(db, scope, state.values())
                db.execute("INSERT OR REPLACE INTO catalog_heads VALUES(?,?)", (scope, rev))
                # Bound historical cache growth while preserving each active branch's working set.
                for (stale,) in db.execute(
                    "SELECT scope FROM catalog_heads WHERE scope LIKE 'revision/%' ORDER BY rowid DESC LIMIT -1 OFFSET 3"
                ).fetchall():
                    for table in ("catalog_entries", "catalog_links", "catalog_heads"):
                        db.execute("DELETE FROM " + table + " WHERE scope=?", (stale,))
            yield db, scope, rev

    @staticmethod
    def _page_bounds(limit, offset):
        if type(limit) is not int or not 1 <= limit <= 500 or type(offset) is not int or offset < 0:
            raise DomainError("BAD_PAGE", "Choose a limit of 1–500 and a nonnegative offset")

    def catalog(self, branch, rev=None, kinds=None, limit=120, offset=0):
        self._page_bounds(limit, offset)
        if isinstance(kinds, str):
            kinds = [kinds]
        if kinds is not None and (
            not isinstance(kinds, (list, tuple))
            or len(kinds) > 100
            or not all(isinstance(k, str) for k in kinds)
        ):
            raise DomainError("BAD_REQUEST", "Kinds must be a short list of record kinds")
        with self._catalogue(branch, rev) as (db, scope, revision):
            where, params = "scope=?", [scope]
            if kinds is not None:
                where += " AND kind IN (SELECT value FROM json_each(?))"
                params.append(_json(kinds))
            total = db.execute(
                "SELECT COUNT(*) FROM catalog_entries WHERE " + where, params
            ).fetchone()[0]
            rows = db.execute(
                "SELECT v.payload FROM catalog_entries c JOIN versions v ON v.id=c.version WHERE "
                + where
                + " ORDER BY c.title COLLATE NOCASE,c.object_id LIMIT ? OFFSET ?",
                [*params, limit, offset],
            )
            records = [json.loads(r[0]) for r in rows]
            return {
                "records": records,
                "total": total,
                "count": len(records),
                "offset": offset,
                "revision": revision,
            }

    def backlinks(self, branch, identity, rev=None, after="", limit=100):
        self._page_bounds(limit, 0)
        if not isinstance(after, str):
            raise DomainError("BAD_PAGE", "The backlink cursor must be an identifier")
        with self._catalogue(branch, rev) as (db, scope, _):
            return [
                r[0]
                for r in db.execute(
                    "SELECT source FROM catalog_links WHERE scope=? AND target=? AND source>? ORDER BY source LIMIT ?",
                    (scope, identity, after, limit),
                )
            ]

    def neighborhood(self, branch, identity, rev=None, limit=100, depth=2):
        self._page_bounds(limit, 0)
        if type(depth) is not int or not 0 <= depth <= 5:
            raise DomainError("BAD_REQUEST", "Neighborhood depth must be between zero and five")
        with self._catalogue(branch, rev) as (db, scope, revision):
            if not db.execute(
                "SELECT 1 FROM catalog_entries WHERE scope=? AND object_id=?", (scope, identity)
            ).fetchone():
                raise DomainError("NOT_FOUND", "Object does not exist in this revision", 404)
            seen = {identity}
            frontier = [identity]
            links = set()
            truncated = False
            for _ in range(depth):
                more = []
                for focus in frontier:
                    for direction in ("source", "target"):
                        other = "target" if direction == "source" else "source"
                        adjacent = db.execute(
                            f"""SELECT l.source,l.target FROM catalog_links l JOIN catalog_entries e
                            ON e.scope=l.scope AND e.object_id=l.{other} WHERE l.scope=? AND l.{direction}=?
                            ORDER BY l.{other} LIMIT ?""",
                            (scope, focus, limit + 1),
                        )
                        for source, target in adjacent:
                            node = target if direction == "source" else source
                            if (source, target) in links:
                                continue
                            if len(links) >= limit or (node not in seen and len(seen) >= limit):
                                truncated = True
                                break
                            links.add((source, target))
                            if node not in seen:
                                seen.add(node)
                                more.append(node)
                frontier = more
                if not frontier:
                    break
            rows = db.execute(
                """SELECT v.payload FROM catalog_entries c JOIN versions v ON v.id=c.version
                WHERE c.scope=? AND c.object_id IN(SELECT value FROM json_each(?)) ORDER BY c.object_id""",
                (scope, _json(sorted(seen))),
            )
            return {
                "records": [json.loads(r[0]) for r in rows],
                "links": [{"source": s, "target": t} for s, t in sorted(links)],
                "truncated": truncated,
                "revision": revision,
            }

    def history_page(self, branch, limit=60, offset=0):
        self._page_bounds(limit, offset)
        with self._transaction(True) as db:
            head = self._head(db, branch)
            cached = db.execute(
                "SELECT rev FROM history_heads WHERE branch=?", (branch,)
            ).fetchone()
            if not cached or cached[0] != head:
                db.execute("DELETE FROM history_entries WHERE branch=?", (branch,))
                db.execute(
                    "INSERT INTO history_entries SELECT ?,id,rowid FROM revisions WHERE id IN (SELECT value FROM json_each(?))",
                    (branch, _json(sorted(self._ancestors(db, head)))),
                )
                db.execute("INSERT OR REPLACE INTO history_heads VALUES(?,?)", (branch, head))
            total = db.execute(
                "SELECT COUNT(*) FROM history_entries WHERE branch=?", (branch,)
            ).fetchone()[0]
            rows = db.execute(
                """SELECT r.id revision,r.parent,r.merge_parent,r.actor,r.message,r.created_at
                FROM history_entries h JOIN revisions r ON r.id=h.rev WHERE h.branch=? ORDER BY h.seq DESC LIMIT ? OFFSET ?""",
                (branch, limit, offset),
            )
            records = [dict(row) for row in rows]
            return {
                "records": records,
                "total": total,
                "count": len(records),
                "offset": offset,
                "revision": head,
            }

    def fork(self, name, base_rev):
        _name(name, "branch name")
        with self._transaction(True) as db:
            if not db.execute("SELECT 1 FROM revisions WHERE id=?", (base_rev,)).fetchone():
                raise DomainError("NOT_FOUND", "Unknown fork revision", 404)
            if db.execute(
                "SELECT 1 FROM branches WHERE name=? UNION ALL SELECT 1 FROM work_records WHERE kind='archived_branch' AND id=?",
                (name, name),
            ).fetchone():
                raise DomainError("ALREADY_EXISTS", "Branch name is in use", 409)
            db.execute("INSERT INTO branches VALUES(?,?)", (name, base_rev))
            return {"branch": name, "head": base_rev}

    def archived_branches(self):
        with self._transaction() as db:
            return {
                name: json.loads(data)["head"]
                for name, data in db.execute(
                    "SELECT id,data FROM work_records WHERE kind='archived_branch' ORDER BY id"
                )
            }

    def archive_branch(self, branch, expected):
        if branch == "main":
            raise DomainError("MAIN_BRANCH", "Keep main as the project's working branch", 422)
        with self._transaction(True) as db:
            self._guard(db, branch, expected)
            db.execute(
                "INSERT INTO work_records VALUES('archived_branch',?,?)",
                (branch, _json({"head": expected})),
            )
            db.execute("DELETE FROM branches WHERE name=?", (branch,))
        return {"branch": branch, "head": expected, "archived": True}

    def restore_branch(self, branch):
        with self._transaction(True) as db:
            row = db.execute(
                "SELECT data FROM work_records WHERE kind='archived_branch' AND id=?", (branch,)
            ).fetchone()
            if not row:
                raise DomainError("NOT_FOUND", "Choose an archived branch", 404)
            head = json.loads(row[0])["head"]
            db.execute("INSERT INTO branches VALUES(?,?)", (branch, head))
            db.execute("DELETE FROM work_records WHERE kind='archived_branch' AND id=?", (branch,))
        return {"branch": branch, "head": head, "archived": False}

    def _blob_path(self, digest):
        if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
            raise DomainError("BAD_BLOB", "Invalid content digest", 422)
        return self.blobs / digest[:2] / digest

    def stage_blob(self, data):
        digest = _digest(data)
        path = self._blob_path(digest)
        path.parent.mkdir(exist_ok=True)
        _fsync_dir(self.blobs)
        if path.exists():
            # Renew an old uncommitted upload atomically against the collector.
            with self._transaction(True):
                if path.exists():
                    self.blob(digest)
                    path.touch()
                    return digest
        with tempfile.NamedTemporaryFile(
            dir=path.parent, prefix=".worldroom-stage-", delete=False
        ) as handle:
            tmp = Path(handle.name)
            try:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            except BaseException:
                handle.close()
                tmp.unlink(missing_ok=True)
                raise
        try:
            _publish(tmp, path, replace=True)
        finally:
            tmp.unlink(missing_ok=True)
        return digest

    @contextlib.contextmanager
    def _retention_lease(self):
        token = _uuid()
        with self._transaction(True) as db:
            db.execute("INSERT INTO retention_leases VALUES(?,?)", (token, os.getpid()))
        try:
            yield
        finally:
            with self._transaction(True) as db:
                db.execute("DELETE FROM retention_leases WHERE id=?", (token,))

    def collect_blobs(self, retention_seconds=604800, dry_run=True):
        """Only expired, unreferenced staged bytes can be collected. World history is permanent."""
        if (
            type(dry_run) is not bool
            or type(retention_seconds) is not int
            or retention_seconds < 86400
        ):
            raise DomainError(
                "BAD_REQUEST",
                "Choose a retention period of at least one day and a Boolean dry-run flag",
            )
        with self._transaction(True) as db:
            for token, pid in db.execute("SELECT id,pid FROM retention_leases").fetchall():
                if _process_alive(pid):
                    raise DomainError(
                        "RETENTION_LEASE",
                        "A backup or archive is using project assets. Retry after it completes.",
                        409,
                    )
                db.execute("DELETE FROM retention_leases WHERE id=?", (token,))
            reachable = set()
            for row in db.execute(
                "SELECT payload FROM versions UNION ALL SELECT data FROM work_records"
            ):
                reachable.update(_blob_ids(json.loads(row[0])))
            cutoff = time.time() - retention_seconds
            digests, temporary, size = [], 0, 0
            for prefix in self.blobs.iterdir():
                if (
                    not re.fullmatch(r"[a-f0-9]{2}", prefix.name)
                    or prefix.is_symlink()
                    or prefix.resolve().parent != self.blobs
                    or not prefix.is_dir()
                ):
                    continue
                for path in prefix.iterdir():
                    staged = path.name.startswith(".worldroom-stage-")
                    digest = re.fullmatch(r"[a-f0-9]{64}", path.name) and path.name.startswith(
                        prefix.name
                    )
                    if (
                        (not staged and not digest)
                        or path.name in reachable
                        or path.is_symlink()
                        or path.resolve().parent != prefix
                        or not path.is_file()
                    ):
                        continue
                    stat = path.stat()
                    if stat.st_mtime >= cutoff:
                        continue
                    if staged:
                        temporary += 1
                    else:
                        digests.append(path.name)
                    size += stat.st_size
                    if not dry_run:
                        path.unlink()
                if not dry_run:
                    _fsync_dir(prefix)
            return {
                "digests": sorted(digests),
                "temporaryFiles": temporary,
                "bytes": size,
                "dryRun": dry_run,
                "retentionSeconds": retention_seconds,
            }

    def blob(self, digest):
        path = self._blob_path(digest)
        try:
            data = path.read_bytes()
        except FileNotFoundError as exc:
            raise DomainError("MISSING_BLOB", "Missing asset data", 422) from exc
        if _digest(data) != digest:
            raise DomainError("CORRUPT_BLOB", "Asset checksum mismatch", 422)
        return data

    def _validate_state(self, state, db):
        for record in state.values():
            refs = record.get("refs", [])
            if not isinstance(refs, list) or not all(isinstance(v, str) for v in refs):
                raise DomainError("CONSTRAINT", "Record refs must be an array of identifiers", 422)
            missing = {ref for ref in (*refs, *_typed_refs(record)) if ref not in state}
            if missing:
                raise DomainError(
                    "CONSTRAINT",
                    f"{record['id']} needs a referenced record",
                    422,
                    {"missing": sorted(missing)},
                )
            for digest in _blob_ids(record):
                if not self._blob_path(digest).is_file():
                    raise DomainError("MISSING_BLOB", "Referenced asset bytes are missing", 422)
            for anchor in record.get("anchors", []):
                if not isinstance(anchor, dict):
                    raise DomainError("CONSTRAINT", "An anchor must identify its source", 422)
                identity, version = anchor.get("sourceId"), anchor.get("version")
                if not identity or not version:
                    raise DomainError(
                        "CONSTRAINT", "An anchor requires a source and exact version", 422
                    )
                source = db.execute(
                    "SELECT payload FROM versions WHERE id=? AND object_id=?", (version, identity)
                ).fetchone()
                if not source:
                    raise DomainError(
                        "CONSTRAINT", "The anchored source version is unavailable", 422
                    )
                if "start" in anchor or "end" in anchor:
                    content = json.loads(source[0])
                    text = content.get("text", content.get("body", ""))
                    start, end = anchor.get("start"), anchor.get("end")
                    if not (
                        type(start) is int
                        and type(end) is int
                        and isinstance(text, str)
                        and 0 <= start <= end <= len(text)
                        and text[start:end] == anchor.get("quote")
                    ):
                        raise DomainError(
                            "ANCHOR_AMBIGUOUS",
                            "Source quotation does not match the saved version",
                            422,
                        )

    @staticmethod
    def _replay(db, actor, key, request):
        _name(key, "idempotency key")
        _name(actor, "actor")
        digest = _digest(_json(request).encode())
        row = db.execute(
            "SELECT request_hash,result FROM receipts WHERE actor=? AND key=?", (actor, key)
        ).fetchone()
        if row and row[0] != digest:
            raise DomainError("KEY_REUSED", "This key already identifies different input", 409)
        return digest, json.loads(row[1]) if row else None

    @staticmethod
    def _guard(db, branch, expected):
        current = Store._head(db, branch)
        if current != expected:
            raise DomainError(
                "STALE_HEAD",
                "Branch head has changed",
                409,
                {"current": current, "expected": expected},
            )

    @staticmethod
    def _prepare_record(record):
        if not isinstance(record, dict):
            raise DomainError("BAD_REQUEST", "A put operation requires a record")
        record = dict(record)
        _name(record.get("id"), "object ID")
        _name(record.get("kind"), "object kind")
        if not isinstance(record.get("title", ""), str):
            raise DomainError("BAD_REQUEST", "A title must be text")
        record.setdefault("title", record["id"])
        if record.setdefault("visibility", "author") not in ("author", "public"):
            raise DomainError("BAD_REQUEST", "Unknown visibility")
        if not isinstance(record.get("anchors", []), list):
            raise DomainError("BAD_REQUEST", "Expected a list of source anchors")
        return record

    @staticmethod
    def _item_shapes(items):
        if not isinstance(items, list) or not items or len(items) > 10000:
            raise DomainError("BAD_REQUEST", "A change needs between one and 10000 items")
        seen = set()
        for item in items:
            if not isinstance(item, dict):
                raise DomainError("BAD_REQUEST", "Invalid change item")
            name = _name(item.get("id"), "change item ID")
            if name in seen:
                raise DomainError("BAD_REQUEST", "Duplicate change item ID")
            seen.add(name)
            if not isinstance(item.get("ops"), list) or not item["ops"]:
                raise DomainError("BAD_REQUEST", "Each item needs operations")
            if not isinstance(item.get("reads", {}), dict) or not isinstance(
                item.get("requires", []), list
            ):
                raise DomainError("BAD_REQUEST", "Invalid item prerequisites or read guards")
            for req in item.get("requires", []):
                _name(req, "required item")
            for obj, version in item.get("reads", {}).items():
                _name(obj, "read guard")
                if version is not None:
                    _name(version, "read version")
        return seen

    def _write(
        self,
        db,
        branch,
        expected,
        items,
        actor,
        key,
        digest,
        message,
        *,
        merge_parent=None,
        adoptions=(),
        trusted=False,
    ):
        self._guard(db, branch, expected)
        supplied = self._item_shapes(items) if items or not adoptions else set()
        from .domain import validate_items

        depth = db.execute("SELECT depth+1 FROM revisions WHERE id=?", (expected,)).fetchone()[0]
        scope = "head/" + branch
        indexed_head = (
            db.execute(
                "SELECT 1 FROM catalog_heads WHERE scope=? AND rev=?", (scope, expected)
            ).fetchone()
            is not None
        )
        # A plain text edit cannot add or invalidate a foreign reference, schema, or claim.
        # Check its exact prior shape before limiting validation to that one object.
        current = None
        if (
            (depth % 128 or indexed_head)
            and len(items) == 1
            and len(items[0]["ops"]) == 1
            and not items[0].get("reads")
        ):
            op = items[0]["ops"][0]
            r = op.get("record") if isinstance(op, dict) and op.get("op") == "put" else None
            if _plain(r) and isinstance(r.get("id"), str) and not _has_rules(db):
                old = self._lookup(db, expected, r["id"])
                if _plain(old) and old["kind"] == r["kind"]:
                    current = {r["id"]: old}
        if current is None:
            current = self._state(db, expected)
        if items:
            validate_items(current, items)
        state = current.copy()
        stored = []
        changed = set()
        for item in items:
            missing = set(item.get("requires", [])) - supplied
            if missing:
                raise DomainError(
                    "PREREQUISITE",
                    "Include the required change items",
                    422,
                    {"required": sorted(missing)},
                )
            stale = [
                obj
                for obj, version in item.get("reads", {}).items()
                if _version(current, obj) != version
            ]
            if stale:
                raise DomainError(
                    "READ_CHANGED",
                    "A record used by this change has changed",
                    409,
                    {"changed": stale},
                )
            saved_ops = []
            for op in item["ops"]:
                if not isinstance(op, dict):
                    raise DomainError("BAD_REQUEST", "Invalid operation")
                if op.get("op") == "delete":
                    identity = _name(op.get("id"), "object ID")
                    if identity not in state:
                        raise DomainError("NOT_FOUND", "Object does not exist", 404)
                    stored_op = {
                        "op": "delete",
                        "id": identity,
                        "before": _version(state, identity),
                    }
                    del state[identity]
                elif op.get("op") == "put":
                    record = self._prepare_record(op.get("record"))
                    identity = record["id"]
                    previous = state.get(identity)
                    if not previous:
                        persisted = db.execute(
                            "SELECT json_extract(payload,'$.kind') FROM versions WHERE object_id=? LIMIT 1",
                            (identity,),
                        ).fetchone()
                        if persisted and persisted[0] != record["kind"]:
                            raise DomainError(
                                "CONSTRAINT", "Retired identities retain their original kind", 422
                            )
                    if previous and previous["kind"] != record["kind"]:
                        raise DomainError(
                            "CONSTRAINT", "An existing identity cannot change record kind", 422
                        )
                    if _content(record) == _content(previous):
                        record = previous
                    else:
                        src_ver = record.pop("version", None)
                        if trusted and src_ver:
                            known = db.execute(
                                "SELECT payload FROM versions WHERE id=?", (src_ver,)
                            ).fetchone()
                            if known and _content(json.loads(known[0])) == record:
                                record["version"] = src_ver
                        record.setdefault("version", _uuid())
                        payload = _json(record)
                        db.execute(
                            "INSERT OR IGNORE INTO versions VALUES(?,?,?,?)",
                            (record["version"], identity, payload, _digest(payload.encode())),
                        )
                    stored_op = {"op": "put", "record": record, "before": _version(state, identity)}
                    state[identity] = record
                else:
                    raise DomainError("BAD_REQUEST", "Unsupported operation")
                changed.add(identity)
                saved_ops.append(stored_op)
            stored.append({**item, "ops": saved_ops})
        self._validate_state(state, db)
        for digest_value in {d for obj in changed if obj in state for d in _blob_ids(state[obj])}:
            self.blob(digest_value)
        rev = _uuid()
        adoptions = [
            {**origin, "targetVersions": {obj: _version(state, obj) for obj in origin["objects"]}}
            for origin in adoptions
        ]
        db.execute(
            "INSERT INTO revisions VALUES(?,?,?,?,?,?,?,?,?)",
            (
                rev,
                expected,
                merge_parent,
                actor,
                message,
                _now(),
                _json(stored),
                _json(adoptions),
                depth,
            ),
        )
        db.executemany(
            "INSERT INTO deltas VALUES(?,?,?)",
            [
                (rev, obj, _version(state, obj))
                for obj in changed
                if _version(state, obj) != _version(current, obj)
            ],
        )
        if depth % 128 == 0 and not indexed_head:
            db.execute(
                "INSERT INTO snapshots VALUES(?,?)",
                (rev, _json({obj: r["version"] for obj, r in state.items()})),
            )
        if indexed_head:
            ids = _json(sorted(changed))
            db.execute(
                "DELETE FROM catalog_entries WHERE scope=? AND object_id IN(SELECT value FROM json_each(?))",
                (scope, ids),
            )
            db.execute(
                "DELETE FROM catalog_links WHERE scope=? AND source IN(SELECT value FROM json_each(?))",
                (scope, ids),
            )
            self._index_records(db, scope, [state[obj] for obj in changed if obj in state])
            db.execute("UPDATE catalog_heads SET rev=? WHERE scope=?", (rev, scope))
            if depth % 128 == 0:
                # The index has this exact head inside the same transaction. Serialize
                # the checkpoint in SQLite without materializing every world object.
                db.execute(
                    "INSERT INTO snapshots SELECT ?,json_group_object(object_id,version) FROM catalog_entries WHERE scope=?",
                    (rev, scope),
                )
        if db.execute(
            "SELECT 1 FROM history_heads WHERE branch=? AND rev=?", (branch, expected)
        ).fetchone():
            if merge_parent:
                db.execute(
                    "INSERT OR IGNORE INTO history_entries SELECT ?,id,rowid FROM revisions WHERE id IN(SELECT value FROM json_each(?))",
                    (branch, _json(sorted(self._ancestors(db, merge_parent)))),
                )
            db.execute(
                "INSERT INTO history_entries SELECT ?,id,rowid FROM revisions WHERE id=?",
                (branch, rev),
            )
            db.execute("UPDATE history_heads SET rev=? WHERE branch=?", (rev, branch))
        indexed = db.execute(
            "SELECT history FROM search_heads WHERE branch=? AND rev=?", (branch, expected)
        ).fetchall()
        for (flag,) in indexed:
            table = self._search_table(branch, flag)
            old_v = _json([current[obj]["version"] for obj in changed if obj in current])
            new_v = _json([state[obj]["version"] for obj in changed if obj in state])
            db.execute(
                "DELETE FROM "
                + table
                + " WHERE rowid IN (SELECT rowid FROM versions WHERE id IN (SELECT value FROM json_each(?)))",
                (old_v,),
            )
            self._fts_add(db, table, "SELECT value FROM json_each(?)", (new_v,), flag)
            db.execute(
                "UPDATE search_heads SET rev=? WHERE branch=? AND history=?", (rev, branch, flag)
            )
        if (
            db.execute(
                "UPDATE branches SET head=? WHERE name=? AND head=?", (rev, branch, expected)
            ).rowcount
            != 1
        ):
            raise DomainError("STALE_HEAD", "Branch head has changed", 409)
        result = {
            "branch": branch,
            "revision": rev,
            "parent": expected,
            "changed": sorted(changed),
            "key": key,
        }
        db.execute("INSERT INTO receipts VALUES(?,?,?,?)", (actor, key, digest, _json(result)))
        return result

    def commit(self, branch, expected, items, actor, key, message=""):
        with self._transaction(True) as db:
            digest, prior = self._replay(
                db, actor, key, ["commit", branch, expected, items, message]
            )
            if prior:
                return prior
            return self._write(db, branch, expected, items, actor, key, digest, message)

    @staticmethod
    def _combine(before, ours, theirs):
        """Return a merged record or raise on overlapping semantic edits."""
        base, left, right = _content(before), _content(ours), _content(theirs)
        if left == right or right == base:
            return ours
        if left == base:
            return theirs
        if None in (base, left, right):
            raise DomainError(
                "OBJECT_CONFLICT",
                "Concurrent creation or delete-versus-edit",
                409,
                {
                    "category": "identity" if base is None else "delete_edit",
                    "baseVersion": (before or {}).get("version"),
                    "targetVersion": (ours or {}).get("version"),
                    "sourceVersion": (theirs or {}).get("version"),
                },
            )
        sentinel = object()
        merged = dict(left)
        for field in sorted(base.keys() | left.keys() | right.keys()):
            earlier, current, proposed = (r.get(field, sentinel) for r in (base, left, right))
            if current == proposed or proposed == earlier:
                continue
            if current != earlier:
                kind = left.get("kind")
                if kind == "Scene" and field in ("marks", "layers"):
                    from .scenes import merge_elements

                    merged[field] = merge_elements(field, earlier, current, proposed)
                    continue
                if kind == "Scene" and field == "basis":
                    # The adoption receipt preserves the source and target revisions.
                    continue
                if (
                    kind == "Scene"
                    and field == "refs"
                    and all(isinstance(v, list) for v in (earlier, current, proposed))
                ):
                    survivors = (set(current) & set(proposed)) | (
                        (set(current) | set(proposed)) - set(earlier)
                    )
                    merged[field] = sorted(survivors)
                    continue
                if kind in {"TypeDef", "PredicateDef"}:
                    category = "schema"
                elif field == "blob":
                    category = "asset"
                elif field in {
                    "frame",
                    "binds",
                    "layout",
                    "coordinates",
                    "geometry",
                    "points",
                    "parentFrame",
                }:
                    category = "spatial_binding"
                elif field in {"text", "body"}:
                    category = "overlapping_text"
                elif field in {"aliases", "localizedAliases"}:
                    category = "aliases"
                elif field in {"sequence", "order", "blocks", "children"}:
                    category = "ordering"
                else:
                    category = "field"
                raise DomainError(
                    "FIELD_CONFLICT",
                    "Both sides changed " + field,
                    409,
                    {
                        "field": field,
                        "category": category,
                        "base": None if earlier is sentinel else earlier,
                        "target": None if current is sentinel else current,
                        "source": None if proposed is sentinel else proposed,
                        "removedFrom": [
                            side
                            for side, value in (
                                ("base", earlier),
                                ("target", current),
                                ("source", proposed),
                            )
                            if value is sentinel
                        ],
                    },
                )
            if proposed is sentinel:
                merged.pop(field, None)
            else:
                merged[field] = proposed
        return merged

    def _preview(self, db, target, source, selected, baseline=None):
        ours, theirs = self._head(db, target), self._head(db, source)
        common = self._ancestors(db, ours) & self._ancestors(db, theirs)
        ancestors = self._ancestors(db, ours)
        rows = db.execute(
            "SELECT r.id,r.parent,r.merge_parent FROM revisions r JOIN json_each(?) j ON j.value=r.id",
            (_json(sorted(common)),),
        )
        bases = common - {p for _, parent, merge in rows for p in (parent, merge) if p}
        if baseline is not None and baseline not in bases:
            raise DomainError(
                "BAD_BASE", "Choose one of the best common ancestors", 422, {"bases": sorted(bases)}
            )
        if len(bases) != 1 and baseline is None:
            raise DomainError(
                "MERGE_BASE_REVIEW",
                "Comparison needs an explicitly reviewed common base",
                409,
                {"bases": sorted(bases)},
            )
        base = baseline or next(iter(bases))
        adopted = {}
        for row in db.execute(
            "SELECT adoptions FROM revisions r WHERE adoptions!='[]' AND id IN(SELECT value FROM json_each(?)) ORDER BY r.rowid",
            (_json(sorted(ancestors)),),
        ):
            for entry in json.loads(row[0]):
                adopted[(entry["revision"], entry["item"])] = entry["targetVersions"]
        changes = []
        cursor = theirs
        while cursor and cursor not in ancestors:
            row = db.execute(
                "SELECT id,items,parent FROM revisions WHERE id=?", (cursor,)
            ).fetchone()
            changes.append((cursor, json.loads(row["items"])))
            cursor = row["parent"]
        chronological = [(rev, item) for rev, items in reversed(changes) for item in items]
        writes = [op for _, item in chronological for op in item["ops"]]
        created = {
            op["record"]["id"] for op in writes if op["op"] == "put" and op["before"] is None
        }
        base_state = self._subset(db, base, created)
        state = None
        # A comparison limited to independent plain records needs only their preimages.
        if (
            all(op["op"] == "put" and op["before"] and _plain(op.get("record")) for op in writes)
            and not any(it.get("reads") for _, it in chronological)
            and not _has_rules(db)
        ):
            touched = {op["record"]["id"] for op in writes}
            touched.update(obj for versions in adopted.values() for obj in versions)
            subset = self._subset(db, ours, touched)
            if all(_plain(r) for r in subset.values()):
                state = subset
        if state is None:
            state = self._state(db, ours)
        original_target = state.copy()
        counts = Counter(item["id"] for _, item in chronological)
        entries = {}
        local_id = {}
        originator = {}
        skip = set()
        reconsider = {}
        for rev, item in chronological:
            identity = item["id"] if counts[item["id"]] == 1 else f"{rev}:{item['id']}"
            local_id[rev, item["id"]] = identity
            entries[identity] = {
                **item,
                "id": identity,
                "sourceItem": item["id"],
                "sourceRevision": rev,
            }
            versions = adopted.get((rev, item["id"]))
            if versions is not None and all(
                _version(state, obj) == v for obj, v in versions.items()
            ):
                skip.add(identity)
            elif versions is not None:
                reconsider[identity] = {
                    obj: {"atAdoption": v, "now": _version(state, obj)}
                    for obj, v in versions.items()
                    if _version(state, obj) != v
                }
            for op in item["ops"]:
                if op["op"] == "put" and op["before"] is None:
                    originator[op["record"]["id"]] = identity
        from .domain import refs

        prior_by_id = {}
        for identity, item in entries.items():
            required = {
                local_id.get((item["sourceRevision"], req), prior_by_id.get(req, req))
                for req in item.get("requires", [])
            }
            for op in item["ops"]:
                if op["op"] == "put":
                    record = op["record"]
                    references = refs(record) | set(_typed_refs(record))
                    if record.get("predicate") in originator:
                        references.add(record["predicate"])
                    required.update(
                        originator[obj]
                        for obj in references
                        if obj not in state and obj in originator
                    )
            required.discard(identity)
            item["requires"] = sorted(required - skip)
            prior_by_id[item["sourceItem"]] = identity
        available = {identity: item for identity, item in entries.items() if identity not in skip}
        if selected is not None and (
            not isinstance(selected, list) or not all(isinstance(s, str) for s in selected)
        ):
            raise DomainError("BAD_REQUEST", "Selected changes must be an array of item IDs")
        requested = set(available if selected is None else selected)
        if requested - available.keys():
            raise DomainError(
                "BAD_REQUEST",
                "Unknown or already adopted selection",
                400,
                {"unknown": sorted(requested - available.keys())},
            )
        closure, pending, missing = set(requested), list(requested), set()
        while pending:
            for req in available[pending.pop()]["requires"]:
                if req not in available:
                    missing.add(req)
                elif req not in closure:
                    closure.add(req)
                    pending.append(req)
        conflicts = [
            {"code": "PREREQUISITE", "item": req, "reason": "Required source change is unavailable"}
            for req in sorted(missing)
        ]
        resolved = []
        last_revision, read_basis = None, {}
        for identity, item in available.items():
            if identity not in closure:
                continue
            if item["sourceRevision"] != last_revision:
                last_revision, read_basis = item["sourceRevision"], state.copy()
            ops = []
            for obj, version in item.get("reads", {}).items():
                if _version(read_basis, obj) != version:
                    conflicts.append(
                        {
                            "item": identity,
                            "code": "READ_CHANGED",
                            "object": obj,
                            "expected": version,
                            "actual": _version(read_basis, obj),
                        }
                    )
            for op in item["ops"]:
                their_record = op.get("record") if op["op"] == "put" else None
                obj = their_record["id"] if their_record is not None else op["id"]
                before = None
                if op.get("before"):
                    raw = db.execute(
                        "SELECT payload FROM versions WHERE id=?", (op["before"],)
                    ).fetchone()
                    before = json.loads(raw[0])
                elif obj in base_state and their_record is not None and obj not in state:
                    conflicts.append({"item": identity, "code": "OBJECT_CONFLICT", "object": obj})
                try:
                    combined = self._combine(before, state.get(obj), their_record)
                except DomainError as exc:
                    conflicts.append(
                        {
                            "item": identity,
                            "code": exc.code,
                            "object": obj,
                            "reason": str(exc),
                            **exc.details,
                        }
                    )
                    continue
                if combined is None:
                    if obj in state:
                        ops.append({"op": "delete", "id": obj})
                    state.pop(obj, None)
                else:
                    ops.append({"op": "put", "record": combined})
                    state[obj] = combined
            if ops:
                resolved.append(
                    {"id": identity, "requires": item["requires"], "reads": {}, "ops": ops}
                )
        if not conflicts:
            try:
                self._validate_state(state, db)
                if resolved:
                    from .domain import validate_items

                    validate_items(original_target, resolved)
            except DomainError as exc:
                conflicts.append(
                    {
                        "code": exc.code,
                        "category": (
                            "schema"
                            if exc.code in {"MIGRATION_REQUIRED", "TYPE_REQUIRED", "BAD_SCHEMA"}
                            else "constraint"
                        ),
                        "reason": str(exc),
                        **exc.details,
                    }
                )
        if len(bases) > 1 and requested == set(available) and not conflicts:
            # A criss-cross may have different resolution ancestry on its two spines.
            # Only permit a full merge when operational replay equals the reviewed
            # baseline's independent three-way resolution, including prior omissions.
            basis_state = self._state(db, base)
            target_state = self._state(db, ours)
            source_state = self._state(db, theirs)
            touched_ids = {
                op.get("id", op.get("record", {}).get("id")) for i in resolved for op in i["ops"]
            }
            for obj in sorted(basis_state.keys() | source_state.keys() | target_state.keys()):
                try:
                    expectation = self._combine(
                        basis_state.get(obj), target_state.get(obj), source_state.get(obj)
                    )
                except DomainError as exc:
                    conflicts.append(
                        {"object": obj, "code": exc.code, "reason": str(exc), **exc.details}
                    )
                    continue
                outcome = (
                    state.get(obj) if obj in state or obj in touched_ids else target_state.get(obj)
                )
                if _content(outcome) != _content(expectation):
                    conflicts.append(
                        {
                            "object": obj,
                            "code": "BASELINE_RESOLUTION",
                            "category": "ancestry",
                            "reason": "The selected base and first-parent replay disagree on this object.",
                        }
                    )
        result = {
            "base": base,
            "bestBases": sorted(bases),
            "target": target,
            "source": source,
            "targetHead": ours,
            "sourceHead": theirs,
            "items": list(available.values()),
            "selected": sorted(requested),
            "required": sorted(closure - requested),
            "alreadyAdopted": sorted(skip),
            "recheckAdopted": reconsider,
            "conflicts": conflicts,
            "ready": bool(requested) and closure == requested and not conflicts,
        }
        return result, resolved

    def preview(self, target, source, selected=None, baseline=None):
        with self._transaction() as db:
            return self._preview(db, target, source, selected, baseline)[0]

    def adopt(self, target, source, expected, source_head, selected, actor, key, baseline=None):
        with self._transaction(True) as db:
            digest, prior = self._replay(
                db,
                actor,
                key,
                ["adopt", target, source, expected, source_head, selected]
                + ([baseline] if baseline is not None else []),
            )
            if prior:
                return prior
            self._guard(db, target, expected)
            self._guard(db, source, source_head)
            preview, resolved = self._preview(db, target, source, selected, baseline)
            if preview["required"]:
                raise DomainError(
                    "PREREQUISITE",
                    "Review and explicitly select the required changes",
                    422,
                    preview,
                )
            if not preview["ready"]:
                raise DomainError(
                    "MERGE_CONFLICT", "Resolve the comparison before adopting", 409, preview
                )
            resolved_ids = {i["id"] for i in resolved}
            for item in resolved:
                item["requires"] = [ref for ref in item["requires"] if ref in resolved_ids]
            selected_ids = set(preview["selected"])
            origins = [
                {
                    "revision": item["sourceRevision"],
                    "item": item["sourceItem"],
                    "objects": [
                        op["record"]["id"] if op["op"] == "put" else op["id"] for op in item["ops"]
                    ],
                }
                for item in preview["items"]
                if item["id"] in selected_ids
            ]
            merge_parent = source_head if len(selected_ids) == len(preview["items"]) else None
            return self._write(
                db,
                target,
                expected,
                resolved,
                actor,
                key,
                digest,
                f"Adopt changes from {source}",
                merge_parent=merge_parent,
                adoptions=origins,
                trusted=True,
            )

    def restore(self, branch, expected, revision, actor, key):
        with self._transaction(True) as db:
            digest, prior = self._replay(db, actor, key, ["restore", branch, expected, revision])
            if prior:
                return prior
            self._guard(db, branch, expected)
            if revision not in self._ancestors(db, expected):
                raise DomainError("NOT_FOUND", "Choose a revision in this branch's history", 404)
            now, earlier = self._state(db, expected), self._state(db, revision)
            ops = [{"op": "delete", "id": obj} for obj in sorted(now.keys() - earlier.keys())]
            ops += [
                {"op": "put", "record": item}
                for obj, item in earlier.items()
                if _version(now, obj) != item["version"]
            ]
            if not ops:
                raise DomainError("NO_CHANGES", "The branch already matches that revision", 409)
            return self._write(
                db,
                branch,
                expected,
                [{"id": _uuid(), "ops": ops}],
                actor,
                key,
                digest,
                f"Restore {revision}",
                trusted=True,
            )

    def backup(self, path, progress=None, cancelled=None):
        """Use SQLite's online backup API and verify the referenced blob closure in the snapshot."""
        with self._retention_lease():
            return self._backup(path, progress, cancelled)

    def _backup(self, path, progress, cancelled):
        destination = Path(path).resolve()
        if self.path == destination or self.path in destination.parents:
            raise DomainError("BAD_REQUEST", "Choose a backup directory outside the project")
        if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
            raise DomainError("ALREADY_EXISTS", "Backup needs a new or empty destination", 409)
        destination.parent.mkdir(parents=True, exist_ok=True)
        prefix = ".world-backup-" + _digest(str(destination).encode())[:24] + "-"
        marker_name = ".worldroom-backup-pending"
        _discard_interrupted_restores(destination, prefix, marker_name)
        scratch = Path(tempfile.mkdtemp(prefix=prefix, dir=destination.parent))
        try:
            (scratch / marker_name).write_text(
                _json({"destination": str(destination), "pid": os.getpid()}), encoding="utf-8"
            )
            copied = Store(scratch)
            with (
                contextlib.closing(self.connect()) as src,
                contextlib.closing(copied.connect()) as dst,
            ):

                def copied_pages(status, remaining, total):
                    _progress(
                        progress, cancelled, "database snapshot", total - remaining, total, "pages"
                    )

                src.backup(dst, pages=512, progress=copied_pages)
                # Runtime leases belong only to the live source instance.
                dst.execute("DELETE FROM retention_leases")
                dst.commit()
                if (
                    dst.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                    or dst.execute("PRAGMA foreign_key_check").fetchone()
                ):
                    raise DomainError(
                        "CORRUPT_RECORD", "Database backup failed its integrity checks", 422
                    )
                digests = set()
                for row in dst.execute("SELECT payload,checksum FROM versions"):
                    if _digest(row[0].encode()) != row[1]:
                        raise DomainError(
                            "CORRUPT_RECORD", "Backed-up object checksum mismatch", 422
                        )
                    digests.update(_blob_ids(json.loads(row[0])))
                for row in dst.execute("SELECT data FROM work_records"):
                    digests.update(_blob_ids(json.loads(row[0])))
                for count, digest in enumerate(digests):
                    _progress(
                        progress,
                        cancelled,
                        "copying verified assets",
                        count,
                        len(digests),
                        "assets",
                    )
                    if copied.stage_blob(self.blob(digest)) != digest:
                        raise DomainError("CORRUPT_BLOB", "Failed to verify backup assets", 422)
                dst.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            _progress(progress, cancelled, "publishing", 0, 1, "projects")
            if destination.exists():
                destination.rmdir()
            _publish(scratch, destination)
            (destination / marker_name).unlink(missing_ok=True)
            return destination
        finally:
            if scratch.exists():
                shutil.rmtree(scratch)

    def archive_to(self, path, progress=None, cancelled=None):
        destination = Path(path).resolve()
        if destination.exists():
            raise DomainError("ALREADY_EXISTS", "Choose a new archive filename", 409)
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            dir=destination.parent, prefix=".worldroom-archive-incomplete-", delete=False
        ) as handle:
            temporary = Path(handle.name)
            try:
                self.archive(_output=handle, progress=progress, cancelled=cancelled)
                handle.flush()
                os.fsync(handle.fileno())
                handle.close()
                _progress(progress, cancelled, "publishing", 0, 1, "archives")
                _publish(temporary, destination)
            finally:
                handle.close()
                temporary.unlink(missing_ok=True)
        return destination

    def archive(self, *, _branch=None, _basis=None, _output=None, progress=None, cancelled=None):
        """A consistent logical archive. Immutable blobs remain pinned by retained history."""
        with self._retention_lease():
            return self._archive(_branch, _basis, _output, progress, cancelled)

    def _archive(self, _branch, _basis, _output, progress, cancelled):
        output = io.BytesIO() if _output is None else _output
        inventory = {}
        blobs = set()
        with (
            self._transaction() as db,
            zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive,
        ):

            def put(name, data):
                archive.writestr(name, data)
                inventory[name] = {"sha256": _digest(data), "bytes": len(data)}

            def lines(name, records, total):
                digest = hashlib.sha256()
                size = 0
                with archive.open(name, "w", force_zip64=True) as member:
                    count = 0
                    for count, record in enumerate(records, 1):
                        if count == 1 or count % 128 == 0:
                            _progress(progress, cancelled, name, count - 1, total, "records")
                        chunk = (_json(record) + "\n").encode()
                        if len(chunk) > _ARCHIVE_LINE_BYTES:
                            raise DomainError(
                                "ARCHIVE_LIMIT",
                                "A history entry exceeds the portable format limit. Use a native backup.",
                                413,
                            )
                        member.write(chunk)
                        digest.update(chunk)
                        size += len(chunk)
                inventory[name] = {"sha256": digest.hexdigest(), "bytes": size}
                _progress(progress, cancelled, name, count, count, "records")

            chosen_revisions = chosen_versions = chosen_objects = None
            if _branch is not None:
                head = self._head(db, _branch)
                chosen_revisions, chosen_versions, chosen_objects = self._exchange_lineage(db, head)
                if _basis not in self._ancestors(db, head):
                    raise DomainError(
                        "BAD_BASE", "Bundle base must belong to this branch's history", 422
                    )

            def objects():
                for row in db.execute("SELECT payload,checksum,id FROM versions ORDER BY rowid"):
                    if chosen_versions is not None and row["id"] not in chosen_versions:
                        continue
                    if _digest(row[0].encode()) != row[1]:
                        raise DomainError("CORRUPT_RECORD", "Record checksum mismatch", 422)
                    record = json.loads(row[0])
                    blobs.update(_blob_ids(record))
                    yield record

            def revisions():
                for row in db.execute("SELECT * FROM revisions ORDER BY rowid"):
                    if chosen_revisions is not None and row["id"] not in chosen_revisions:
                        continue
                    record = dict(row)
                    for field in ("items", "adoptions"):
                        record[field] = json.loads(record[field])
                    record["delta"] = dict(
                        db.execute(
                            "SELECT object_id,version FROM deltas WHERE revision=?", (row["id"],)
                        )
                    )
                    yield record

            def work():
                for kind, identity, data in db.execute(
                    "SELECT kind,id,data FROM work_records ORDER BY kind,id"
                ):
                    if _branch is not None and kind != "withdrawal":
                        continue
                    if _branch is not None and identity not in chosen_objects:
                        continue
                    payload = json.loads(data)
                    blobs.update(_blob_ids(payload))
                    yield {"type": "work", "kind": kind, "id": identity, "data": payload}
                for row in db.execute("SELECT * FROM receipts ORDER BY actor,key"):
                    if _branch is not None:
                        continue
                    yield {
                        "type": "receipt",
                        "actor": row["actor"],
                        "key": row["key"],
                        "request_hash": row["request_hash"],
                        "result": json.loads(row["result"]),
                    }

            lines(
                "objects.ndjson",
                objects(),
                (
                    len(chosen_versions)
                    if chosen_versions is not None
                    else db.execute("SELECT COUNT(*) FROM versions").fetchone()[0]
                ),
            )
            lines(
                "revisions.ndjson",
                revisions(),
                (
                    len(chosen_revisions)
                    if chosen_revisions is not None
                    else db.execute("SELECT COUNT(*) FROM revisions").fetchone()[0]
                ),
            )
            lines(
                "decisions-and-work.ndjson",
                work(),
                db.execute(
                    "SELECT (SELECT COUNT(*) FROM work_records)+(SELECT COUNT(*) FROM receipts)"
                ).fetchone()[0],
            )
            branch_refs = (
                {"main": head}
                if _branch is not None
                else dict(db.execute("SELECT name,head FROM branches ORDER BY name"))
            )
            put("refs.json", _json(branch_refs).encode())
            done = 0
            try:
                total = sum(self._blob_path(d).stat().st_size for d in blobs)
                for digest in sorted(blobs):
                    name = f"blobs/sha256/{digest[:2]}/{digest}"
                    verified = hashlib.sha256()
                    size = 0
                    # Preserve original opaque bytes; many image formats are already compressed.
                    with (
                        archive.open(zipfile.ZipInfo(name), "w", force_zip64=True) as member,
                        self._blob_path(digest).open("rb") as src,
                    ):
                        while block := src.read(1024 * 1024):
                            _progress(progress, cancelled, "assets", done, total, "bytes")
                            member.write(block)
                            verified.update(block)
                            size += len(block)
                            done += len(block)
                    if verified.hexdigest() != digest:
                        raise DomainError("CORRUPT_BLOB", "Asset checksum mismatch", 422)
                    inventory[name] = {"bytes": size, "sha256": digest}
                _progress(progress, cancelled, "assets", done, total, "bytes")
            except FileNotFoundError as exc:
                raise DomainError(
                    "MISSING_BLOB", "Archive could not locate a referenced asset", 422
                ) from exc
            manifest = {
                "format": "worldroom.archive/1",
                "requires": sorted(_ARCHIVE_FEATURES),
                "project": self.project_id,
                "files": inventory,
                "excludes": ["machine credentials and grants", "derived caches"],
            }
            if _branch is not None:
                manifest["exchange"] = {
                    "format": "worldroom.exchange/1",
                    "branch": _branch,
                    "base": _basis,
                    "head": head,
                }
                manifest["excludes"].extend(["unrelated branches", "local workflow records"])
            else:
                # The namespace belongs to the project. It keeps existing audience links
                # and publication manifests stable when the owner moves a project.
                salt = db.execute("SELECT value FROM world_meta WHERE key='view_salt'").fetchone()
                if salt is not None:
                    if not isinstance(salt[0], str) or not re.fullmatch(r"[a-f0-9]{64}", salt[0]):
                        raise DomainError(
                            "CORRUPT_RECORD", "Invalid project publication namespace", 422
                        )
                    manifest["projectionNamespace"] = salt[0]
            manifest_bytes = _json(manifest).encode()
            if (
                len(inventory) + 1 > _ARCHIVE_MEMBERS
                or len(manifest_bytes) > 5_000_000
                or sum(entry["bytes"] for entry in inventory.values()) + len(manifest_bytes)
                > _ARCHIVE_BYTES
                or inventory["refs.json"]["bytes"] > 5_000_000
            ):
                raise DomainError(
                    "ARCHIVE_LIMIT",
                    "The portable archive exceeds the supported limits. Use a native backup for this project.",
                    413,
                )
            archive.writestr("manifest.json", manifest_bytes)
        return output.getvalue() if _output is None else None

    def _exchange_lineage(self, db, head):
        chosen_revisions = self._ancestors(db, head)
        chosen_versions = set()
        chosen_objects = set()
        pending = list(chosen_revisions)
        while pending:
            revision = pending.pop()
            row = db.execute(
                "SELECT items,adoptions FROM revisions WHERE id=?", (revision,)
            ).fetchone()
            items = json.loads(row["items"])
            provenance = {a["revision"] for a in json.loads(row["adoptions"])}
            for it in items:
                for op in it["ops"]:
                    if op["op"] != "put":
                        continue
                    record = op["record"]
                    chosen_versions.add(record["version"])
                    chosen_objects.add(record["id"])
                    for a in record.get("anchors", []):
                        origin = db.execute(
                            "SELECT revision FROM deltas WHERE object_id=? AND version=? ORDER BY rowid LIMIT 1",
                            (a["sourceId"], a["version"]),
                        ).fetchone()
                        if origin is None:
                            origin = db.execute(
                                """SELECT r.id FROM revisions r,json_each(r.items) i,
                                json_each(i.value,'$.ops') o WHERE json_extract(o.value,'$.record.version')=?
                                ORDER BY r.rowid LIMIT 1""",
                                (a["version"],),
                            ).fetchone()
                        if origin:
                            provenance.add(origin[0])
            for origin in provenance - chosen_revisions:
                extra = self._ancestors(db, origin) - chosen_revisions
                pending.extend(extra)
                chosen_revisions.update(extra)
        return chosen_revisions, chosen_versions, chosen_objects

    def export_bundle(self, branch, base_rev):
        """Owner-to-owner exchange with all first-parent and cited source history for the selected branch."""
        return self.archive(_branch=branch, _basis=base_rev)

    def import_bundle(self, data, name=None):
        with tempfile.TemporaryDirectory(prefix="world-exchange-") as directory:
            imported = Store.import_archive(Path(directory) / "staging", data)
            if imported.project_id != self.project_id:
                raise DomainError(
                    "WRONG_PROJECT", "A change bundle must originate from the same world", 409
                )
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                exchange = json.loads(archive.read("manifest.json")).get("exchange", {})
            if exchange.get("format") != "worldroom.exchange/1":
                raise DomainError("BAD_BUNDLE", "Expected a branch exchange bundle", 422)
            head, base = exchange.get("head"), exchange.get("base")
            if imported.branches() != {"main": head} or base not in {
                r["revision"] for r in imported.history()
            }:
                raise DomainError("BAD_BASE", "The declared exchange history is inconsistent", 422)
            with contextlib.closing(imported.connect()) as src:
                scope, versions, objects = self._exchange_lineage(src, head)
                if (
                    len(scope) != src.execute("SELECT COUNT(*) FROM revisions").fetchone()[0]
                    or len(versions) != src.execute("SELECT COUNT(*) FROM versions").fetchone()[0]
                    or any(
                        kind != "withdrawal" or obj not in objects
                        for kind, obj in src.execute("SELECT kind,id FROM work_records")
                    )
                    or src.execute("SELECT 1 FROM receipts LIMIT 1").fetchone()
                ):
                    raise DomainError(
                        "BUNDLE_SCOPE",
                        "The bundle contains history or operations outside its declared branch",
                        422,
                    )
            name = _name(
                name or f"Exchange · {exchange.get('branch', 'branch')} · {head[:8]}", "branch name"
            )
            bundle_id = _digest(_json([self.project_id, base, head]).encode())
            for path in imported.blobs.glob("*/*"):
                self.stage_blob(imported.blob(path.name))
            with self._transaction(True) as db, contextlib.closing(imported.connect()) as src:
                if not db.execute("SELECT 1 FROM revisions WHERE id=?", (base,)).fetchone():
                    raise DomainError(
                        "MISSING_ANCESTOR", "The common starting revision is unavailable", 409
                    )
                prior = db.execute(
                    "SELECT data FROM work_records WHERE kind='exchange' AND id=?", (bundle_id,)
                ).fetchone()
                if (
                    not prior
                    and db.execute(
                        "SELECT 1 FROM branches WHERE name=? UNION ALL SELECT 1 FROM work_records WHERE kind='archived_branch' AND id=?",
                        (name, name),
                    ).fetchone()
                ):
                    raise DomainError(
                        "ALREADY_EXISTS", "Use a new branch name to review this bundle", 409
                    )
                for table, columns in (
                    ("versions", "id,object_id,payload,checksum"),
                    (
                        "revisions",
                        "id,parent,merge_parent,actor,message,created_at,items,adoptions,depth",
                    ),
                ):
                    for row in src.execute(
                        "SELECT " + columns + " FROM " + table + " ORDER BY rowid"
                    ):
                        existing = db.execute(
                            "SELECT " + columns + " FROM " + table + " WHERE id=?", (row[0],)
                        ).fetchone()
                        if existing and tuple(existing) != tuple(row):
                            raise DomainError(
                                "IDENTITY_COLLISION",
                                "The same historical identity has different contents",
                                409,
                            )
                        if not existing:
                            if table == "versions":
                                existing_kind = db.execute(
                                    "SELECT json_extract(payload,'$.kind') FROM versions WHERE object_id=? LIMIT 1",
                                    (row[1],),
                                ).fetchone()
                                if existing_kind and existing_kind[0] != json.loads(row[2])["kind"]:
                                    raise DomainError(
                                        "IDENTITY_COLLISION",
                                        "The two histories assign different kinds to the same object identity",
                                        409,
                                        {"object": row[1]},
                                    )
                            db.execute(
                                "INSERT INTO "
                                + table
                                + "("
                                + columns
                                + ") VALUES("
                                + ",".join("?" for _ in row)
                                + ")",
                                tuple(row),
                            )
                            if table == "revisions":
                                delta = src.execute(
                                    "SELECT revision,object_id,version FROM deltas WHERE revision=?",
                                    (row[0],),
                                )
                                db.executemany("INSERT INTO deltas VALUES(?,?,?)", delta)
                for row in src.execute(
                    "SELECT kind,id,data FROM work_records WHERE kind='withdrawal'"
                ):
                    current = db.execute(
                        "SELECT data FROM work_records WHERE kind=? AND id=?", (row[0], row[1])
                    ).fetchone()
                    if current and current[0] != row[2]:
                        raise DomainError(
                            "POLICY_CONFLICT", "The bundle has a conflicting withdrawal", 409
                        )
                    db.execute("INSERT OR IGNORE INTO work_records VALUES(?,?,?)", tuple(row))
                if prior:
                    return {**json.loads(prior[0]), "alreadyImported": True}
                db.execute("INSERT INTO branches VALUES(?,?)", (name, head))
                result = {"branch": name, "head": head, "base": base, "alreadyImported": False}
                db.execute(
                    "INSERT INTO work_records VALUES('exchange',?,?)", (bundle_id, _json(result))
                )
                return result

    @classmethod
    def inspect_archive(cls, data):
        """Read the bounded format envelope without applying or interpreting world history."""
        try:
            with zipfile.ZipFile(
                io.BytesIO(data) if isinstance(data, (bytes, bytearray, memoryview)) else data
            ) as archive:
                manifests = [
                    entry for entry in archive.infolist() if entry.filename == "manifest.json"
                ]
                if (
                    len(manifests) != 1
                    or manifests[0].file_size > 5_000_000
                    or manifests[0].flag_bits & 1
                ):
                    raise ValueError("Invalid manifest entry")
                manifest = _archive_json(archive.read(manifests[0]))
                required = manifest.get("requires", [])
                if not isinstance(required, list) or not all(isinstance(s, str) for s in required):
                    raise ValueError("Invalid required semantics")
                unsupported = sorted(set(required) - _ARCHIVE_FEATURES)
                return {
                    "format": manifest.get("format"),
                    "project": manifest.get("project"),
                    "required": required,
                    "unsupported": unsupported,
                    "supported": manifest.get("format") == "worldroom.archive/1"
                    and not unsupported,
                    "readOnly": True,
                }
        except (
            ValueError,
            TypeError,
            AttributeError,
            zipfile.BadZipFile,
            RuntimeError,
            RecursionError,
        ) as exc:
            raise DomainError("BAD_ARCHIVE", "Unreadable archive format metadata", 422) from exc

    @classmethod
    def import_archive(cls, path, data, progress=None, cancelled=None):
        path = Path(path).resolve()
        if path.exists() and (not path.is_dir() or any(path.iterdir())):
            raise DomainError("ALREADY_EXISTS", "Import into a new or empty directory", 409)
        path.parent.mkdir(parents=True, exist_ok=True)
        prefix = ".world-import-" + _digest(str(path).encode())[:24] + "-"
        _discard_interrupted_restores(path, prefix)
        scratch = Path(tempfile.mkdtemp(prefix=prefix, dir=path.parent))
        try:
            marker = scratch / ".worldroom-restore-pending"
            marker.write_text(
                _json({"destination": str(path), "pid": os.getpid()}), encoding="utf-8"
            )
            restored = cls(scratch)
            try:
                with zipfile.ZipFile(
                    io.BytesIO(data) if isinstance(data, (bytes, bytearray, memoryview)) else data
                ) as archive:
                    restored._load_archive(archive, progress, cancelled)
            except (
                zipfile.BadZipFile,
                UnicodeError,
                ValueError,
                TypeError,
                KeyError,
                AttributeError,
                IndexError,
                sqlite3.IntegrityError,
                RecursionError,
                RuntimeError,
            ) as exc:
                raise DomainError(
                    "BAD_ARCHIVE", "Malformed archive or inconsistent project history", 422
                ) from exc
            _progress(progress, cancelled, "publishing", 0, 1, "projects")
            if path.exists():
                path.rmdir()
            _publish(scratch, path)
            (path / marker.name).unlink(missing_ok=True)
            return cls(path)
        finally:
            if scratch.exists():
                shutil.rmtree(scratch)

    def _load_archive(self, archive, progress=None, cancelled=None):
        def fail(reason):
            raise DomainError("BAD_ARCHIVE", reason, 422)

        entries = archive.infolist()
        names = {entry.filename for entry in entries}
        if (
            len(entries) != len(names)
            or len(names) > _ARCHIVE_MEMBERS
            or sum(e.file_size for e in entries) > _ARCHIVE_BYTES
        ):
            fail("Archive exceeds size limits or repeats a member")
        mandatory = {
            "manifest.json",
            "refs.json",
            "revisions.ndjson",
            "objects.ndjson",
            "decisions-and-work.ndjson",
        }
        if not mandatory <= names:
            fail("Archive is missing a required member")
        for entry in entries:
            if entry.flag_bits & 1:
                fail("Unsupported archive member")
            if entry.filename not in mandatory:
                match = re.fullmatch(r"blobs/sha256/([a-f0-9]{2})/([a-f0-9]{64})", entry.filename)
                if not match or match[1] != match[2][:2]:
                    fail("Unexpected archive path")
        if any(
            archive.getinfo(name).file_size > 5_000_000 for name in ("manifest.json", "refs.json")
        ):
            fail("Manifest or branch inventory is too large")
        manifest = _archive_json(archive.read("manifest.json"))
        if manifest["format"] != "worldroom.archive/1":
            raise DomainError("FORMAT", "Unsupported portable format", 422)
        required = manifest.get("requires", [])
        if not isinstance(required, list) or not all(isinstance(s, str) for s in required):
            fail("Invalid mandatory format features")
        if set(required) - _ARCHIVE_FEATURES:
            raise DomainError(
                "FORMAT_REQUIRED",
                "This archive requires a reader for additional semantics",
                422,
                {"unsupported": sorted(set(required) - _ARCHIVE_FEATURES), "readOnly": True},
            )
        if "projectionNamespace" in manifest:
            salt = manifest["projectionNamespace"]
            if (
                "exchange" in manifest
                or not isinstance(salt, str)
                or not re.fullmatch(r"[a-f0-9]{64}", salt)
            ):
                fail("Invalid or misplaced project publication namespace")
        _name(manifest["project"], "project ID")
        if set(manifest["files"]) != names - {"manifest.json"}:
            fail("Manifest inventory mismatch")
        total_bytes = sum(e.file_size for e in entries if e.filename != "manifest.json")
        completed = 0
        for name, info in manifest["files"].items():
            blob = name.startswith("blobs/")
            digest = hashlib.sha256()
            size = 0
            with contextlib.ExitStack() as stack:
                stream = stack.enter_context(archive.open(name))
                if blob:
                    path = self._blob_path(name.rsplit("/", 1)[1])
                    path.parent.mkdir(exist_ok=True)
                    target = stack.enter_context(path.open("xb"))
                while block := stream.read(1024 * 1024):
                    _progress(
                        progress, cancelled, "verifying archive", completed, total_bytes, "bytes"
                    )
                    digest.update(block)
                    if blob:
                        target.write(block)
                    size += len(block)
                    completed += len(block)
                if blob:
                    target.flush()
                    os.fsync(target.fileno())
            if size != info["bytes"] or digest.hexdigest() != info["sha256"]:
                fail("Archive checksum mismatch")
            if blob and digest.hexdigest() != path.name:
                fail("Blob name and digest differ")
            if blob:
                _fsync_dir(path.parent)

        def lines(name):
            with archive.open(name) as stream:
                total = archive.getinfo(name).file_size
                position = 0
                for count, line in enumerate(
                    iter(lambda: stream.readline(_ARCHIVE_LINE_BYTES + 1), b"")
                ):
                    if count % 128 == 0 or len(line) > 1024 * 1024:
                        _progress(
                            progress, cancelled, "restoring " + name, position, total, "bytes"
                        )
                    if len(line) > _ARCHIVE_LINE_BYTES:
                        fail("Archive record is too large")
                    position += len(line)
                    yield _archive_json(line.decode("utf-8"))
                _progress(progress, cancelled, "restoring " + name, position, total, "bytes")

        with self._transaction(True) as db:
            db.execute("DELETE FROM branches")
            db.execute("DELETE FROM revisions")
            db.execute(
                "UPDATE world_meta SET value=? WHERE key='project_id'", (manifest["project"],)
            )
            if "projectionNamespace" in manifest:
                db.execute(
                    "INSERT OR REPLACE INTO world_meta VALUES('view_salt',?)",
                    (manifest["projectionNamespace"],),
                )
            used, originals, identity_kinds = set(), set(), {}
            for record in lines("objects.ndjson"):
                version = _name(record["version"], "version")
                if self._prepare_record(record) != record:
                    fail("Incomplete object version")
                if identity_kinds.setdefault(record["id"], record["kind"]) != record["kind"]:
                    fail("A retained object identity cannot change kind")
                payload = _json(record)
                db.execute(
                    "INSERT INTO versions VALUES(?,?,?,?)",
                    (version, record["id"], payload, _digest(payload.encode())),
                )
                originals.update(_blob_ids(record))
            roots = 0
            for row in lines("revisions.ndjson"):
                revision = _name(row["id"], "revision")
                parent = row["parent"]
                depth = 0
                before = {}
                if parent is None:
                    roots += 1
                    if row["items"] or row["delta"] or row["merge_parent"] or row["adoptions"]:
                        fail("Invalid initial revision")
                else:
                    parent_row = db.execute(
                        "SELECT depth FROM revisions WHERE id=?", (parent,)
                    ).fetchone()
                    if not parent_row:
                        fail("A revision refers to a missing parent")
                    second = row["merge_parent"]
                    if second is not None and (
                        second == parent
                        or not db.execute(
                            "SELECT 1 FROM revisions WHERE id=?", (second,)
                        ).fetchone()
                    ):
                        fail("The second parent must be an earlier distinct revision")
                    depth = parent_row[0] + 1
                    if row["items"] or not row["adoptions"]:
                        self._item_shapes(row["items"])
                    before = None
                    if (
                        depth % 128
                        and len(row["items"]) == 1
                        and len(row["items"][0]["ops"]) == 1
                        and not row["items"][0].get("reads")
                    ):
                        op = row["items"][0]["ops"][0]
                        r = op.get("record") if op.get("op") == "put" else None
                        if _plain(r) and not _has_rules(db):
                            old = self._lookup(db, parent, r["id"])
                            if _plain(old) and old["kind"] == r["kind"]:
                                before = {r["id"]: old}
                    if before is None:
                        before = self._state(db, parent)
                    if row["items"]:
                        from .domain import validate_items

                        validate_items(before, row["items"])
                        supplied = {it["id"] for it in row["items"]}
                        for item in row["items"]:
                            if set(item.get("requires", [])) - supplied:
                                fail("Missing item prerequisite in archived revision")
                            if any(
                                _version(before, obj) != version
                                for obj, version in item.get("reads", {}).items()
                            ):
                                fail("Archived read precondition disagrees with its parent")
                if depth != row["depth"] or row["merge_parent"] == revision or parent == revision:
                    fail("Inconsistent revision ancestry")
                state = before.copy()
                for item in row["items"]:
                    for op in item["ops"]:
                        obj = op["record"]["id"] if op["op"] == "put" else op["id"]
                        if _version(state, obj) != op.get("before"):
                            fail("Operation preimage differs from its history")
                        if op["op"] == "put":
                            record = op["record"]
                            saved = db.execute(
                                "SELECT payload FROM versions WHERE id=? AND object_id=?",
                                (record["version"], obj),
                            ).fetchone()
                            if not saved or json.loads(saved[0]) != record:
                                fail("Operation and immutable version disagree")
                            state[obj] = record
                            used.add(record["version"])
                        elif op["op"] == "delete" and obj in state:
                            del state[obj]
                        else:
                            fail("Invalid history operation")
                delta = {
                    obj: _version(state, obj)
                    for obj in state.keys() | before.keys()
                    if _version(state, obj) != _version(before, obj)
                }
                if delta != row["delta"]:
                    fail("Revision delta disagrees with its operations")
                self._validate_state(state, db)
                for origin in row["adoptions"]:
                    origin_row = db.execute(
                        "SELECT items FROM revisions WHERE id=?", (origin["revision"],)
                    ).fetchone()
                    accepted_item = (
                        next(
                            (it for it in json.loads(origin_row[0]) if it["id"] == origin["item"]),
                            None,
                        )
                        if origin_row
                        else None
                    )
                    if accepted_item is None:
                        fail("Missing adoption provenance")
                    if origin["objects"] != [
                        op["record"]["id"] if op["op"] == "put" else op["id"]
                        for op in accepted_item["ops"]
                    ]:
                        fail("Adoption provenance does not identify its source item's objects")
                    if origin["targetVersions"] != {
                        obj: _version(state, obj) for obj in origin["objects"]
                    }:
                        fail("Adoption target versions disagree with the revision")
                db.execute(
                    "INSERT INTO revisions VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        revision,
                        parent,
                        row["merge_parent"],
                        row["actor"],
                        row["message"],
                        row["created_at"],
                        _json(row["items"]),
                        _json(row["adoptions"]),
                        depth,
                    ),
                )
                db.executemany(
                    "INSERT INTO deltas VALUES(?,?,?)",
                    [(revision, obj, v) for obj, v in delta.items()],
                )
                if depth and depth % 128 == 0:
                    db.execute(
                        "INSERT INTO snapshots VALUES(?,?)",
                        (revision, _json({obj: r["version"] for obj, r in state.items()})),
                    )
            if roots != 1 or len(used) != db.execute("SELECT COUNT(*) FROM versions").fetchone()[0]:
                fail("Orphaned content or invalid project roots")
            refs = _archive_json(archive.read("refs.json"))
            if not isinstance(refs, dict) or "main" not in refs:
                fail("Missing main branch")
            for branch, revision in refs.items():
                db.execute("INSERT INTO branches VALUES(?,?)", (_name(branch, "branch"), revision))
            for row in lines("decisions-and-work.ndjson"):
                if row["type"] == "work":
                    if row["kind"] == "archived_branch" and (
                        row["id"] in refs
                        or not isinstance(row["data"], dict)
                        or not db.execute(
                            "SELECT 1 FROM revisions WHERE id=?", (row["data"].get("head"),)
                        ).fetchone()
                    ):
                        fail("An archived branch ref collides or lacks its original revision")
                    db.execute(
                        "INSERT INTO work_records VALUES(?,?,?)",
                        (
                            _name(row["kind"], "work kind"),
                            _name(row["id"], "work ID"),
                            _json(row["data"]),
                        ),
                    )
                    originals.update(_blob_ids(row["data"]))
                elif row["type"] == "receipt":
                    result = row["result"]
                    revision = result["revision"]
                    accepted = db.execute(
                        "SELECT actor,parent,items FROM revisions WHERE id=?", (revision,)
                    ).fetchone()
                    if (
                        not accepted
                        or accepted["actor"] != row["actor"]
                        or result.get("parent") != accepted["parent"]
                        or result.get("key") != row["key"]
                    ):
                        fail("Receipt does not match the recorded commit")
                    changed = {
                        op["record"]["id"] if op["op"] == "put" else op["id"]
                        for item in json.loads(accepted["items"])
                        for op in item["ops"]
                    }
                    if set(result["changed"]) != changed or not re.fullmatch(
                        r"[a-f0-9]{64}", row["request_hash"]
                    ):
                        fail("Invalid commit receipt")
                    db.execute(
                        "INSERT INTO receipts VALUES(?,?,?,?)",
                        (row["actor"], row["key"], row["request_hash"], _json(row["result"])),
                    )
                else:
                    fail("Unrecognized operational record")
            if originals != {name.rsplit("/", 1)[1] for name in names if name.startswith("blobs/")}:
                fail("Archive has missing or unreferenced blobs")
            if (
                db.execute("PRAGMA foreign_key_check").fetchone()
                or db.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
            ):
                fail("Imported database failed its integrity checks")
            _progress(progress, cancelled, "preparing world index", 0, 1, "indexes")
            self._prime_indexes(db, "main", refs["main"])
            _progress(progress, cancelled, "preparing world index", 1, 1, "indexes")
