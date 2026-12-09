"""Loopback HTTP boundary for the local owner and scoped external integrations."""

from __future__ import annotations

from contextlib import closing
from io import BytesIO
from hashlib import sha256
import json
from pathlib import Path
import re
import secrets
import time
import uuid

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field

from . import __version__, adaptations, analysis, evidence as passages, projections, publications
from .application import Workroom, now, stable
from .commands import Commands
from .archives import ArchiveJobs
from .extensions import Extensions, verify_descriptor
from .domain import fail, refs
from .fixture import load_demo
from .lifecycle import (
    launcher_proof, registered_worlds, rename_registered_world,
    verify_browser_ticket, world_open_link,
)
from .storage import DomainError
from .timeviews import overlap, timeline
from . import ontology


SURFACES = {
    "notebook": ["Document", "Block", "Note", "Turn", "Option", "Question", "Intent"],
    "atlas": [
        "Frame",
        "Entity",
        "SceneElement",
        "SpatialFeature",
        "Feature",
        "RenewalCircle",
        "Claim",
        "Relationship",
        "Route",
    ],
    "sketchbook": ["Scene", "Asset", "DesignSpec", "TraitObservation"],
    "timeline": ["Calendar", "Event", "Claim", "Continuity"],
    "research": ["Source", "Research", "Translation", "Extract", "Derivation", "DesignSpec"],
    "systems": [
        "Rule",
        "Exception",
        "Register",
        "ScenarioModel",
        "Process",
        "Finding",
        "PredicateDef",
        "ScenarioRun",
    ],
    "experiments": [],
    "review": ["Decision"],
    "connections": [],
    "publish": ["Adaptation"],
    "index": None,
}


class Wire(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Commit(Wire):
    branch: str = "main"
    expectedHead: str
    key: str = Field(min_length=1, max_length=512)
    items: list[dict]
    message: str = ""


class Proposal(Wire):
    branch: str = "main"
    baseRev: str
    key: str
    title: str = "Proposed changes"
    items: list[dict]
    context: str | None = None


class Review(Wire):
    branch: str = "main"
    expectedHead: str
    key: str
    proposal: str
    accept: list[str] = []
    reject: list[str] = []
    reason: str = ""
    reopen: bool = False


class Head(Wire):
    branch: str = "main"
    expectedHead: str


class Restore(Head):
    revision: str
    key: str


class RestoreRecord(Restore):
    id: str


class Rebase(Head):
    key: str


class PatchUse(Wire):
    id: str
    patch: dict


class SchemaPreview(Head):
    definition: dict
    migrations: list[PatchUse] = Field(default_factory=list, max_length=10000)


class SchemaApply(SchemaPreview):
    key: str


class IdentityPreview(Head):
    source: str
    target: str


class IdentityMerge(IdentityPreview):
    key: str


class BranchName(Wire):
    branch: str


class Bookmark(BranchName):
    revision: str


class WorkspaceUpdate(Wire):
    lastBranch: str | None = None
    lastSurface: str | None = None
    bookmark: Bookmark | None = None


class ProjectTitle(Rebase):
    title: str = Field(min_length=1, max_length=150)


class Adaptation(Rebase):
    id: str | None = None
    targetId: str
    profile: str
    title: str = Field(min_length=1, max_length=300)
    text: str
    visibility: str = "author"
    mechanics: dict | None = None


class Fork(Wire):
    name: str = Field(min_length=1, max_length=100)
    baseRev: str


class Preview(Wire):
    target: str
    source: str
    selected: list[str] | None = None
    baseline: str | None = None


class Adopt(Preview):
    expectedHead: str
    sourceHead: str
    selected: list[str]
    key: str
    preview: str
    digest: str


class Envelope(BaseModel):
    model_config = ConfigDict(extra="allow", strict=True)
    method: str
    project: str
    version: int = 1


class Context(Wire):
    branch: str = "main"
    revision: str | None = None
    view: str = "author"
    reveal: int = 1
    revealTrack: str | None = None
    task: str = ""
    focus: list[str] | str | None = None
    history: bool = False
    limit: int = Field(default=30, ge=1, le=200)
    budget: int = Field(default=18000, ge=256, le=100000)


class Draft(Wire):
    branch: str = "main"
    document: str
    session: str
    text: str = Field(max_length=1000000)
    baseVersion: str | None = None


class SessionRequest(Wire):
    token: str


class Withdrawal(Wire):
    id: str
    reason: str = ""


class FetchSource(Wire):
    url: str = Field(max_length=4000)
    allowedHosts: list[str]
    title: str = ""
    allowEgress: bool = False


class Check(Wire):
    branch: str = "main"
    revision: str | None = None
    at: str | dict | None = None
    view: str = "author"
    reveal: int = 1
    revealTrack: str | None = None
    focus: list[str] = Field(default_factory=list, max_length=500)


class Scenario(Check):
    parameters: dict = Field(default_factory=dict)


class ScenarioChoice(Rebase):
    selection: str
    text: str = Field(min_length=1, max_length=20000)


class PassageChoice(Rebase):
    sourceVersion: str
    start: int
    end: int
    quote: str = Field(min_length=1, max_length=40000)


class LocalBoundary:
    def __init__(self, app, origin):
        self.app = app
        self.origin = origin
        self.host = origin.split("://", 1)[1]

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        unsafe = scope["method"] not in {"GET", "HEAD", "OPTIONS"}
        external = scope["path"].startswith("/v1/agent/") and headers.get(
            b"authorization", b""
        ).startswith(b"Bearer ")
        provided_origin = headers.get(b"origin", b"").decode("latin1")
        if (
            headers.get(b"host", b"").decode("latin1") != self.host
            or (provided_origin and provided_origin != self.origin)
            or (unsafe and not external and provided_origin != self.origin)
        ):
            return await JSONResponse({"error": "Unrecognized local origin."}, 403)(
                scope, receive, send
            )
        if unsafe:
            limit = (
                64 * 1024 * 1024
                if scope["path"] in {"/v1/exchange/import", "/v1/import/preview"}
                else (32 * 1024 * 1024 if scope["path"] == "/v1/assets" else 4 * 1024 * 1024)
            )
            data = bytearray()
            while True:
                event = await receive()
                if event["type"] == "http.disconnect":
                    return
                data.extend(event.get("body", b""))
                if len(data) > limit:
                    return await JSONResponse({"error": "Request exceeds its size limit."}, 413)(
                        scope, receive, send
                    )
                if not event.get("more_body"):
                    break
            original = receive
            consumed = False

            async def replay():
                nonlocal consumed
                if consumed:
                    return await original()
                consumed = True
                return {"type": "http.request", "body": bytes(data), "more_body": False}

            receive = replay

        async def secured(event):
            if event["type"] == "http.response.start":
                event["headers"] += [
                    (b"x-content-type-options", b"nosniff"),
                    (b"referrer-policy", b"no-referrer"),
                    (b"cache-control", b"no-store"),
                    (b"x-frame-options", b"DENY"),
                    (
                        b"content-security-policy",
                        b"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; connect-src 'self'; font-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
                    ),
                ]
            await send(event)

        await self.app(scope, receive, secured)


def create_app(store, origin, launch_token, ui=None, *, launcher_token=None):
    room = Workroom(store)
    commands = Commands(room)
    archives = ArchiveJobs(store)
    extensions = Extensions(room)
    app = FastAPI(
        title="Worldroom", version=__version__, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.add_middleware(LocalBoundary, origin=origin)
    app.state.workroom = room
    launch = [launch_token, time.monotonic() + 300]
    sessions = {}
    redeemed = {}
    # Cookie names need to differ because cookies are not scoped by TCP port.
    cookie = "worldroom-session-" + sha256(origin.encode()).hexdigest()[:16]

    @app.exception_handler(DomainError)
    async def domain_error(request, error):
        return JSONResponse(
            {"code": error.code, "detail": str(error), "details": error.details},
            status_code=error.status,
        )

    def owner(request: Request):
        sid = request.cookies.get(cookie, "")
        entry = sessions.get(sid)
        if not entry or entry[1] < time.monotonic():
            raise HTTPException(401, "Use your Worldroom launcher to reopen this world. The server and your work stay running.")
        if request.method not in {"GET", "HEAD"} and not secrets.compare_digest(
            entry[0], request.headers.get("X-CSRF-Token", "")
        ):
            raise HTTPException(403, "Refresh the local session before making changes.")
        return "owner"

    @app.get("/v1/launcher/identity")
    def launcher_identity(nonce: str):
        try:
            if not launcher_token:
                raise ValueError("No current launcher registration")
            return {"proof": launcher_proof(launcher_token, nonce)}
        except ValueError as exc:
            raise HTTPException(404, "Worldroom launcher is not available.") from exc

    @app.post("/v1/session")
    def session(body: SessionRequest, response: Response):
        with room.lock:
            tick = time.monotonic()
            for old, until in list(redeemed.items()):
                if tick >= until:
                    del redeemed[old]
            for old, (_, until) in list(sessions.items()):
                if tick >= until:
                    del sessions[old]
            initial = (
                launch[0] and tick <= launch[1] and body.token.isascii()
                and secrets.compare_digest(launch[0], body.token)
            )
            ticket = (
                launcher_token
                and body.token not in redeemed
                and verify_browser_ticket(launcher_token, body.token)
            )
            if not (initial or ticket):
                raise HTTPException(403, "This launch link expired or was already used.")
            if initial:
                launch[0] = None
            else:
                redeemed[body.token] = tick + 180
            sid, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            sessions[sid] = (csrf, tick + 86400)
        response.set_cookie(cookie, sid, httponly=True, samesite="strict", path="/", max_age=86400)
        return {"csrf": csrf}

    @app.get("/v1/session", dependencies=[Depends(owner)])
    def resume(request: Request):
        return {"csrf": sessions[request.cookies[cookie]][0]}

    from fastapi import APIRouter

    api = APIRouter(prefix="/v1", dependencies=[Depends(owner)])

    @api.get("/worlds")
    def worlds():
        return {"worlds": [
            {"id": row["id"], "name": row["name"], "running": row["running"]}
            for row in registered_worlds() if row.get("origin") != origin
        ]}

    @api.post("/worlds/open")
    def switch_world(body: dict):
        identity = body.get("id")
        if set(body) != {"id"} or not isinstance(identity, str) or not re.fullmatch(r"[0-9a-f]{64}", identity):
            raise HTTPException(422, "Choose a registered world.")
        try:
            return {"url": world_open_link(identity)}
        except (ValueError, KeyError) as exc:
            raise HTTPException(404, "That world is not registered.") from exc
        except (OSError, RuntimeError) as exc:
            raise HTTPException(503, "Could not open that world. Try its local launcher.") from exc

    @api.get("/health")
    def readiness():
        with closing(store.connect()) as db:
            sqlite, source_id = db.execute("SELECT sqlite_version(),sqlite_source_id()").fetchone()
            status = {
                "foreignKeys": db.execute("PRAGMA foreign_keys").fetchone()[0] == 1,
                "wal": db.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal",
                "fullSync": db.execute("PRAGMA synchronous").fetchone()[0] == 2,
                "fts5": bool(
                    db.execute("SELECT 1 FROM pragma_module_list WHERE name='fts5'").fetchone()
                ),
                "backup": callable(getattr(db, "backup", None)),
                "format": db.execute("SELECT value FROM world_meta WHERE key='format'").fetchone()[
                    0
                ]
                == "1",
            }
        ready = all(status.values())
        return JSONResponse(
            {
                "ready": ready,
                "version": __version__,
                "sqlite": sqlite,
                "sourceId": source_id,
                "checks": status,
            },
            status_code=200 if ready else 503,
        )

    @api.get("/workspace")
    def workspace():
        return {"lastBranch": "main", "lastSurface": "notebook", "bookmarks": {}} | (
            room.work("workspace", "owner") or {}
        )

    @api.post("/workspace")
    def save_workspace(body: WorkspaceUpdate):
        with room.lock:
            prefs = workspace()
            if body.lastBranch is not None:
                store.head(body.lastBranch)
                prefs["lastBranch"] = body.lastBranch
            if body.lastSurface is not None:
                if body.lastSurface not in SURFACES and body.lastSurface not in {"sketch"}:
                    fail("BAD_SURFACE", "Choose a workroom surface.")
                prefs["lastSurface"] = body.lastSurface
            if body.bookmark:
                store.catalog(body.bookmark.branch, rev=body.bookmark.revision, limit=1)
                prefs["bookmarks"][body.bookmark.branch] = body.bookmark.revision
            room.save("workspace", "owner", prefs)
            return prefs

    project_info = stable(store.project_id, "project-info")

    @api.post("/project/title")
    def rename(body: ProjectTitle):
        title = body.title.strip()
        if not title:
            fail("BAD_TITLE", "Give the world a name.")
        record = {"id": project_info, "kind": "ProjectInfo", "title": title, "visibility": "author"}
        revision = store.commit(
            body.branch,
            body.expectedHead,
            [{"id": "name", "ops": [{"op": "put", "record": record}]}],
            "owner",
            body.key,
            "Name this world",
        )
        if body.branch == "main" and launcher_token:
            # Renaming the world must succeed even if its launcher hint cannot be saved.
            try:
                rename_registered_world(store.path, title)
            except (OSError, RuntimeError):
                pass
        return {**revision, "projectTitle": title}

    @api.get("/state")
    def state(
        branch: str = "main",
        view: str = "author",
        reveal: int = 1,
        revision: str | None = None,
        compact: bool = False,
        surface: str = "index",
        page: int = 0,
        revealTrack: str | None = None,
    ):
        with room.lock:
            if page < 0 or page > 10000000 or surface not in SURFACES:
                fail("BAD_PAGE", "Invalid page or work surface.")
            if compact and view == "author":
                rev = revision or store.head(branch)
                summary = store.catalog(branch, rev=rev, limit=1)
                if summary["total"] > 1000:
                    kinds = SURFACES[surface]
                    listing = (
                        store.catalog(branch, rev=rev, kinds=kinds, limit=120, offset=page * 120)
                        if kinds != []
                        else {"records": [], "total": 0}
                    )
                    hist = (
                        store.history_page(branch, 120, page * 120)
                        if surface == "experiments"
                        else {"records": [], "total": 0}
                    )
                    proposals = []
                    ptotal = 0
                    if surface == "review" and not revision:
                        inbox = [p for p in room.entries("proposal") if p["branch"] == branch]
                        ptotal = len(inbox)
                        if inbox:
                            current = store.state(branch, rev)
                            proposals = [
                                room.describe(p, current, rev)
                                for p in inbox[page * 120 : (page + 1) * 120]
                            ]
                    info = store.lookup(branch, project_info, rev) or {}
                    return {
                        "project": store.project_id,
                        "projectTitle": info.get("title", "My World"),
                        "branch": branch,
                        "revision": rev,
                        "branches": store.branches(),
                        "records": listing["records"],
                        "history": hist["records"],
                        "proposals": proposals,
                        "paged": True,
                        "page": page,
                        "pageSize": 120,
                        "totalRecords": summary["total"],
                        "matchedRecords": max(listing["total"], hist["total"], ptotal),
                    }
            data, rev = room.records(branch, revision, view, reveal, revealTrack)
            private = view == "author"
            if compact and not private and len(data) > 1000:
                kinds = SURFACES[surface]
                matched = sorted(
                    (r for r in data.values() if kinds is None or r["kind"] in kinds),
                    key=lambda r: (r.get("title", ""), r["id"]),
                )
                return {
                    "project": "Published world",
                    "projectTitle": "Published world",
                    "branch": "published",
                    "revision": rev,
                    "branches": {},
                    "records": matched[page * 120 : (page + 1) * 120],
                    "history": [],
                    "proposals": [],
                    "paged": True,
                    "page": page,
                    "pageSize": 120,
                    "totalRecords": len(data),
                    "matchedRecords": len(matched),
                }
            proposals = (
                [
                    room.describe(p, data, rev)
                    for p in room.entries("proposal")
                    if p["branch"] == branch
                ]
                if private and not revision
                else []
            )
            return {
                "project": store.project_id if private else "Published world",
                "projectTitle": data.get(project_info, {}).get("title", "My World")
                if private
                else "Published world",
                "branch": branch if private else "published",
                "revision": rev,
                "branches": store.branches() if private else {},
                "records": sorted(data.values(), key=lambda r: (r.get("title", ""), r["id"])),
                "proposals": proposals,
                "history": store.history(branch) if private else [],
                "paged": False,
                "totalRecords": len(data),
                "matchedRecords": len(data),
                "page": 0,
                "pageSize": 120,
            }

    @api.get("/objects/{identity}")
    def read(
        identity: str,
        branch: str = "main",
        revision: str | None = None,
        view: str = "author",
        reveal: int = 1,
        revealTrack: str | None = None,
        cursor: str | None = None,
        limit: int = 100,
    ):
        from .integrations.contracts import read_page

        return read_page(
            room,
            branch,
            revision,
            view,
            reveal,
            identity,
            cursor=cursor,
            limit=limit,
            reveal_track=revealTrack,
        )

    @api.get("/neighborhood/{identity}")
    def neighborhood(
        identity: str,
        branch: str = "main",
        revision: str | None = None,
        view: str = "author",
        reveal: int = 1,
        limit: int = 100,
        depth: int = 2,
        revealTrack: str | None = None,
    ):
        if not 1 <= limit <= 300 or depth not in {1, 2}:
            fail("BAD_NEIGHBORHOOD", "Use one or two hops, up to 300 records.")
        if view == "author":
            result = store.neighborhood(branch, identity, rev=revision, limit=limit, depth=depth)
            result["links"] = [
                {"from": edge["source"], "to": edge["target"]} for edge in result["links"]
            ]
            return result
        data, rev = room.records(branch, revision, view, reveal, revealTrack)
        if identity not in data:
            fail("NOT_FOUND", "Object not found.", 404)
        return {
            "revision": rev,
            **room.audience_navigation(data).neighborhood(identity, depth, limit),
        }

    @api.get("/timeline")
    def chronology(
        branch: str = "main",
        view: str = "author",
        reveal: int = 1,
        revision: str | None = None,
        revealTrack: str | None = None,
    ):
        data, rev = room.records(branch, revision, view, reveal, revealTrack)
        return timeline(data, rev)

    @api.get("/search")
    def search(
        q: str,
        branch: str = "main",
        revision: str | None = None,
        view: str = "author",
        reveal: int = 1,
        limit: int = 30,
        revealTrack: str | None = None,
    ):
        if not 1 <= limit <= 100 or len(q) > 500:
            fail("BAD_QUERY", "Choose a shorter query or smaller page.")
        if view == "author":
            return {"records": store.search(branch, q, rev=revision, limit=limit)}
        data, _ = room.records(branch, revision, view, reveal, revealTrack)
        return {"records": room.audience_navigation(data).search(q, limit)}

    @api.get("/impacts/{identity}")
    def impacts(identity: str, branch: str = "main"):
        data = store.state(branch)
        if identity not in data:
            fail("NOT_FOUND", "Object not found.", 404)
        r = data[identity]
        dependencies = refs(r)
        dependents = [
            {"id": v["id"], "title": v.get("title", ""), "kind": v["kind"]}
            for v in data.values()
            if identity in refs(v)
        ]
        with closing(store.connect()) as db:
            row = db.execute(
                "SELECT rev.id FROM deltas d JOIN revisions rev ON rev.id=d.revision WHERE d.version=? ORDER BY rev.rowid LIMIT 1",
                (r["version"],),
            ).fetchone()
            # A reused immutable version may originate on another branch.
            basis = store._state(db, row[0]) if row else {}
        return {
            "record": identity,
            "version": r["version"],
            "inputRevision": row[0] if row else None,
            "inputs": [
                {
                    "id": rid,
                    "title": data.get(rid, {}).get("title", ""),
                    "then": basis.get(rid, {}).get("version"),
                    "now": data.get(rid, {}).get("version"),
                    "changed": basis.get(rid, {}).get("version")
                    != data.get(rid, {}).get("version"),
                }
                for rid in sorted(dependencies)
            ],
            "dependents": [v["id"] for v in dependents],
            "dependentsInfo": dependents,
        }

    @api.get("/provenance/{identity}")
    def provenance(identity: str, branch: str = "main", revision: str | None = None):
        return store.provenance(branch, identity, revision)

    @api.get("/evidence/{identity}/{version}")
    def evidence(
        identity: str,
        version: str,
        branch: str = "main",
        revision: str | None = None,
        evidenceFor: str | None = None,
    ):
        return store.record_version(branch, identity, version, revision, evidence_for=evidenceFor)

    @api.get("/anchors/{identity}/{number}")
    def compare_passage(
        identity: str,
        number: int,
        branch: str = "main",
        revision: str | None = None,
        quote: str | None = None,
    ):
        return passages.compare(
            store, branch, revision or store.head(branch), identity, number, quote
        )

    @api.post("/anchors/{identity}/{number}")
    def repin_passage(identity: str, number: int, body: PassageChoice):
        return passages.repin(store, identity, number, body)

    @api.get("/proposals/{identity}/premises")
    def changed_premises(identity: str):
        p = room.work("proposal", identity)
        if not p:
            fail("NOT_FOUND", "Proposal not found.", 404)
        branch = p["branch"]
        head = store.head(branch)
        guards = {rid: version for i in p["items"] for rid, version in i.get("reads", {}).items()}
        changes = []
        for rid, version in guards.items():
            current = store.lookup(branch, rid, head)
            if (current or {}).get("version") == version:
                continue
            previous = store.lookup(branch, rid, p["baseRev"])
            changes.append({"id": rid, "previous": previous, "current": current})
        return {"baseRevision": p["baseRev"], "currentRevision": head, "changes": changes}

    @api.post("/commits")
    def commit(body: Commit | Envelope):
        if isinstance(body, Envelope):
            if body.method != "changes.commit":
                fail("BAD_METHOD", "Use the commits operation.", 400)
            return commands.execute(body.model_dump())
        return room.commit(body.model_dump())

    @api.post("/proposals")
    def propose(body: Proposal | Envelope):
        if isinstance(body, Envelope):
            if body.method != "changes.propose":
                fail("BAD_METHOD", "Use the proposal operation.", 400)
            return commands.execute(body.model_dump())
        return room.propose(body.model_dump())

    @api.post("/commands")
    def command(body: Envelope):
        return commands.execute(body.model_dump())

    @api.post("/review")
    def review(body: Review):
        return room.review(body.model_dump())

    @api.post("/proposals/{identity}/rebase")
    def rebase(identity: str, body: Rebase):
        return room.rebase(identity, body.model_dump())

    @api.post("/context")
    def context(body: Context):
        return room.context(
            body.branch,
            body.revision,
            body.view,
            body.reveal,
            body.task,
            body.focus,
            history=body.history,
            limit=body.limit,
            budget=body.budget,
            reveal_track=body.revealTrack,
        )

    @api.post("/branches")
    def fork(body: Fork):
        return store.fork(body.name, body.baseRev)

    @api.post("/schema/preview")
    def schema_preview(body: SchemaPreview):
        return ontology.migrate(store, body)

    @api.post("/schema/apply")
    def schema_apply(body: SchemaApply):
        return ontology.migrate(store, body, True)

    @api.post("/identities/preview")
    def identities_preview(body: IdentityPreview):
        return ontology.merge_identity(store, body)

    @api.post("/identities/merge")
    def identities_merge(body: IdentityMerge):
        return ontology.merge_identity(store, body, True)

    @api.get("/branches/archived")
    def archived_branches():
        return {"branches": store.archived_branches()}

    @api.post("/branches/archive")
    def archive_branch(body: Head):
        return store.archive_branch(body.branch, body.expectedHead)

    @api.post("/branches/unarchive")
    def unarchive_branch(body: BranchName):
        return store.restore_branch(body.branch)

    @api.post("/comparisons")
    def compare_branches(body: Preview):
        return store.preview(body.target, body.source, body.selected, body.baseline)

    @api.get("/contexts/{manifest}")
    def context_receipt(manifest: str):
        receipt = room.work("context", manifest)
        if not receipt:
            fail("NOT_FOUND", "Context receipt not found.", 404)
        return receipt

    @api.get("/assertions")
    def assertions(
        branch: str = "main",
        revision: str | None = None,
        view: str = "author",
        reveal: int = 1,
        revealTrack: str | None = None,
        continuity: str | None = None,
        holder: str | None = None,
        mode: str | None = None,
        editorial: str | None = None,
        subject: str | None = None,
        predicate: str | None = None,
        polarity: str | None = None,
        at: str | None = None,
        coverage: str = "applies",
        offset: int = 0,
        limit: int = 100,
    ):
        if offset < 0 or not 1 <= limit <= 300:
            fail("BAD_PAGE", "Choose at most 300 assertions at a time.")
        data, rev = room.records(branch, revision, view, reveal, revealTrack)
        if coverage not in {"applies", "outside", "unknown"}:
            fail("BAD_TIME", "Choose applies, outside or unknown coverage.")
        instant = None
        if at is not None:
            try:
                instant = json.loads(at)
            except ValueError:
                fail("BAD_TIME", "Use a JSON calendar-local time expression.")
            if not isinstance(instant, dict):
                fail("BAD_TIME", "Supply a time expression with a kind.")
        relation = {"applies": True, "outside": False, "unknown": None}[coverage]
        filters = {
            "continuity": continuity,
            "holder": holder,
            "mode": mode,
            "editorial": editorial,
            "subject": subject,
            "predicate": predicate,
            "polarity": polarity,
        }
        defaults = {"mode": "world", "editorial": "accepted"}
        items = sorted(
            (
                r
                for r in data.values()
                if r["kind"] in {"Claim", "Relationship", "Intent"}
                and all(v is None or r.get(k, defaults.get(k)) == v for k, v in filters.items())
                and (instant is None or overlap(r.get("valid", {}), instant) is relation)
            ),
            key=lambda r: (r.get("title", ""), r["id"]),
        )
        return {
            "revision": rev,
            "records": items[offset : offset + limit],
            "offset": offset,
            "limit": limit,
            "total": len(items),
        }

    @api.post("/adoptions/preview")
    def preview(body: Preview):
        return commands.prepare(body.target, body.source, body.selected, body.baseline)

    @api.post("/adoptions")
    def adopt(body: Adopt):
        return commands.adopt(body.model_dump())

    @api.post("/restore")
    def restore(body: Restore):
        return store.restore(body.branch, body.expectedHead, body.revision, "owner", body.key)

    @api.post("/restore/record")
    def restore_record(body: RestoreRecord):
        then = store.lookup(body.branch, body.id, body.revision)
        current = store.lookup(body.branch, body.id, body.expectedHead)
        if not current and not then:
            fail("NOT_FOUND", "Record not found in either revision.", 404)
        op = {"op": "put", "record": then} if then else {"op": "delete", "id": body.id}
        return store.commit(
            body.branch,
            body.expectedHead,
            [{"id": "restore-record", "ops": [op]}],
            "owner",
            body.key,
            "Restore record from " + body.revision,
        )

    @api.post("/demo")
    def demo(body: Head):
        return load_demo(room, body.branch, body.expectedHead)

    @api.post("/withdraw")
    def withdraw(body: Withdrawal):
        with room.lock, closing(store.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute(
                "SELECT 1 FROM versions WHERE object_id=? LIMIT 1", (body.id,)
            ).fetchone():
                fail("NOT_FOUND", "Object not found.", 404)
            epoch = db.execute(
                "SELECT count(*)+1 FROM work_records WHERE kind='withdrawal-audit'"
            ).fetchone()[0]
            row = json.dumps(
                {
                    "id": body.id,
                    "reason": body.reason,
                    "actor": "owner",
                    "at": now(),
                    "epoch": epoch,
                }
            )
            db.execute(
                "INSERT OR REPLACE INTO work_records VALUES('withdrawal',?,?)", (body.id, row)
            )
            db.execute("INSERT INTO work_records VALUES('withdrawal-audit',?,?)", (str(epoch), row))
        return {"withdrawn": body.id, "policyEpoch": epoch}

    @api.get("/drafts")
    def drafts(branch: str = "main", session: str = ""):
        return {
            "drafts": [
                r
                for r in room.entries("draft")
                if r["branch"] == branch and (not session or r["session"] == session)
            ]
        }

    @api.post("/drafts")
    def draft(body: Draft):
        store.head(body.branch)
        room.save(
            "draft",
            stable(body.branch, body.document, body.session),
            body.model_dump() | {"updated": now()},
        )
        return {"saved": True}

    @api.post("/assets")
    async def asset(request: Request):
        data = await request.body()
        if not data:
            fail("EMPTY_ASSET", "Choose a file containing data.")
        return {"digest": store.stage_blob(data), "bytes": len(data)}

    @api.post("/import/preview")
    async def import_preview(
        request: Request, format: str = "text", title: str = "Imported source"
    ):
        from .importers import inspect_import

        data = await request.body()
        result = inspect_import(format, data, title)
        digest = store.stage_blob(data)
        if result["source"].get("blob") != digest:
            fail("IMPORT_HASH", "The inspected source does not match the stored bytes.")
        return result

    @api.post("/research/fetch")
    def fetch(body: FetchSource):
        from .research import fetch_source

        if not body.allowEgress:
            fail("EGRESS_DENIED", "Approve contacting this source host first.", 403)
        result = fetch_source(store, body.url, body.allowedHosts, body.title)
        return {"source": result, "candidates": [], "warnings": [], "format": "web"}

    @api.get("/assets/{key}")
    def asset_bytes(
        key: str,
        branch: str = "main",
        view: str = "author",
        reveal: int = 1,
        revealTrack: str | None = None,
    ):
        source_revision = store.head(branch)
        data, rev = room.records(branch, source_revision, view, reveal, revealTrack)
        if view == "author":
            match = next((r for r in data.values() if r.get("blob") == key), None)
        else:
            visible = data.get(key, {})
            match = next(
                (
                    r
                    for r in store.state(branch, source_revision).values()
                    if visible.get("assetHandle") == key
                    and projections.object_handle(room.secret, view, r["id"]) == key
                ),
                None,
            )
        if not match:
            fail("NOT_FOUND", "Asset not found.", 404)
        if view != "author":
            payload = room.rendition(match["blob"])
            allowed, _ = room.records(branch, None, view, reveal, revealTrack)
            if key not in allowed or allowed[key].get("version") != visible.get("version"):
                fail("NOT_FOUND", "Asset not found.", 404)
            return Response(payload, media_type="image/png")
        content = store.blob(match["blob"])
        try:
            with Image.open(BytesIO(content)) as image:
                if image.width * image.height > 32_000_000:
                    fail("IMAGE_LIMIT", "Image is too large to preview.")
                mime = Image.MIME.get(image.format, "application/octet-stream")
                if mime not in {"image/png", "image/jpeg", "image/gif", "image/webp"}:
                    mime = "application/octet-stream"
                return Response(content, media_type=mime)
        except (UnidentifiedImageError, OSError):
            if view != "author":
                fail("NOT_FOUND", "Asset not found.", 404)
            return Response(
                content,
                media_type="application/octet-stream",
                headers={"Content-Disposition": "attachment"},
            )

    @api.get("/archive")
    def archive():
        dest = archives.download_path()
        try:
            store.archive_to(dest)
        except BaseException:
            dest.unlink(missing_ok=True)
            raise
        return FileResponse(
            dest,
            media_type="application/zip",
            filename="worldroom-owner.zip",
            background=BackgroundTask(dest.unlink, missing_ok=True),
        )

    @api.post("/archives")
    def begin_archive():
        return archives.start()

    @api.get("/archives/{key}")
    def archive_status(key: str):
        return archives.describe(key)

    @api.post("/archives/{key}/cancel")
    def cancel_archive(key: str):
        return archives.cancel(key)

    @api.get("/archives/{key}/download")
    def archive_download(key: str):
        return FileResponse(
            archives.file(key), media_type="application/zip", filename="worldroom-owner.zip"
        )

    @api.get("/exchange")
    def exchange(branch: str, baseRev: str):
        return Response(
            store.export_bundle(branch, baseRev),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="worldroom-changes.zip"'},
        )

    @api.post("/exchange/import")
    async def import_changes(request: Request, name: str | None = None):
        return store.import_bundle(await request.body(), name)

    @api.get("/extensions/{identity}/view")
    def extension_view(
        identity: str,
        branch: str = "main",
        view: str = "author",
        reveal: int = 1,
        revealTrack: str | None = None,
    ):
        data, revision = room.records(branch, None, view, reveal, revealTrack)
        descriptor = store.state(branch).get(identity, {})
        verify_descriptor(descriptor, {"worldroom.view/1"})
        spec = descriptor.get("select", {})
        fields = spec.get("fields", ["id", "title", "text"])
        if (
            not isinstance(fields, list)
            or not all(isinstance(v, str) for v in fields)
            or len(fields) > 20
        ):
            fail("BAD_EXTENSION", "Declare up to twenty output fields.")
        return {
            "revision": revision,
            "rows": [
                {f: r.get(f) for f in fields if f in r}
                for r in data.values()
                if not spec.get("kind") or r["kind"] == spec["kind"]
            ],
        }

    @api.post("/extensions/{identity}/authorize")
    def authorize_extension(identity: str, body: dict):
        return extensions.approve(identity, body.get("branch", "main"), body)

    @api.delete("/extensions/{identity}/authorize")
    def revoke_extension(identity: str):
        return extensions.revoke(identity)

    @api.post("/extensions/{identity}/run")
    def run_extension(identity: str, body: dict):
        return extensions.run(identity, body.get("branch", "main"))

    @api.get("/adaptations")
    def adaptation_list(branch: str = "main"):
        return adaptations.listing(room, branch)

    @api.post("/adaptations")
    def save_adaptation(body: Adaptation):
        return adaptations.save(room, body)

    @api.post("/adaptations/{identity}/repin")
    def repin(identity: str, body: Rebase):
        return adaptations.save(room, body, identity)

    @api.get("/export")
    def export(
        branch: str = "main",
        view: str = "player",
        reveal: int = 1,
        format: str = "markdown",
        profile: str = "world",
        revision: str | None = None,
        adaptation: str | None = None,
        revealTrack: str | None = None,
    ):
        input_revision = revision or store.head(branch)

        def capture():
            if adaptation:
                return adaptations.materialize(
                    room, branch, input_revision, view, reveal, profile, adaptation, revealTrack
                )
            return room.records(branch, input_revision, view, reveal, revealTrack)[
                0
            ], input_revision

        data, revision = capture()

        def verify_delivery():
            if view != "author" and capture()[0] != data:
                fail(
                    "STALE_VIEW", "Publication permissions changed. Preview the export again.", 409
                )

        asset_rows = None

        def rendition(r):
            nonlocal asset_rows
            reference = r.get("assetHandle", r.get("blob"))
            # Only the approved version from this materialization is eligible.
            if asset_rows is None:
                actual = store.state(branch, revision)
                asset_rows = {
                    v["id"]
                    if view == "author"
                    else projections.object_handle(room.secret, view, v["id"]): v
                    for v in actual.values()
                    if v["kind"] == "Asset"
                    and (view == "author" or v.get("approvedRendition") is True)
                }
            item = asset_rows.get(r["id"] if view == "author" else reference)
            if not item or not item.get("blob"):
                return None
            return room.rendition(item["blob"])

        if format == "bundle":
            dest = archives.download_path()
            try:
                publications.write_package(dest, data, profile, rendition)
                verify_delivery()
            except BaseException:
                dest.unlink(missing_ok=True)
                raise
            return FileResponse(
                dest,
                media_type="application/zip",
                filename="world-" + profile + ".zip",
                background=BackgroundTask(dest.unlink, missing_ok=True),
            )
        content, mime = projections.publication(data, profile, format, media=rendition)
        verify_delivery()
        ext = {"markdown": "md", "manifest": "manifest.json"}.get(format, format)
        return Response(
            content,
            media_type=mime,
            headers={"Content-Disposition": f'attachment; filename="world-{profile}.{ext}"'},
        )

    @api.post("/checks")
    def check(body: Check):
        data, rev = room.records(
            body.branch, body.revision, body.view, body.reveal, body.revealTrack
        )
        report = analysis.checks(data, rev, body.at, body.focus)
        report.update(id=str(uuid.uuid4()), branch=body.branch, view=body.view, at=now())
        room.save("check", report["id"], report)
        return report

    @api.post("/scenarios")
    def scenario(body: Scenario):
        data, rev = room.records(
            body.branch, body.revision, body.view, body.reveal, body.revealTrack
        )
        report = analysis.scenario(data, rev, body.parameters)
        report.update(id=str(uuid.uuid4()), branch=body.branch, view=body.view, at=now())
        room.save("scenario", report["id"], report)
        return report

    @api.post("/scenarios/{identity}/propose")
    def propose_scenario(identity: str, body: ScenarioChoice):
        run = room.work("scenario", identity)
        if not run or run.get("view") != "author" or run.get("branch") != body.branch:
            fail("NOT_FOUND", "Scenario run not found.", 404)
        if body.expectedHead != store.head(body.branch):
            fail("STALE_HEAD", "The target branch moved.", 409)
        if run.get("status") != "calculated" or body.selection not in run.get("output", {}):
            fail("BAD_OUTPUT", "Choose a calculated scenario output.")
        values = run["parameters"]
        refs_in_run = [values[f] for f in ("model", "register") if isinstance(values.get(f), str)]
        if isinstance(values.get("benches"), dict):
            refs_in_run.extend(values["benches"])
        snapshot = store.state(body.branch, run["revision"])
        sources = [rid for rid in dict.fromkeys(refs_in_run) if rid in snapshot]
        proposal = {
            "id": stable(identity, body.key),
            "kind": "Claim",
            "title": "Scenario interpretation",
            "text": body.text,
            "mode": "hypothesis",
            "refs": sources,
            "editorial": "proposed",
            "visibility": "author",
            "scenarioEvidence": {
                "run": identity,
                "revision": run["revision"],
                "mechanism": run["mechanism"],
                "selected": body.selection,
                "value": run["output"][body.selection],
            },
        }
        return room.propose(
            {
                "branch": body.branch,
                "baseRev": run["revision"],
                "key": body.key,
                "title": "Review scenario consequence",
                "items": [{"id": "interpretation", "ops": [{"op": "put", "record": proposal}]}],
            }
        )

    @api.get("/reports")
    def reports(branch: str = "main"):
        store.head(branch)
        return {
            key: [r for r in room.entries(kind) if r.get("branch", "main") == branch]
            for key, kind in (("checks", "check"), ("scenarios", "scenario"))
        }

    app.include_router(api)
    from .integrations import install_routes

    install_routes(
        app, store, owner, room.context, room.propose, commit_fn=room.commit, origin=origin
    )

    folder = Path(ui) if ui else Path(__file__).resolve().parents[2] / "ui"
    if ui is None and not (folder / "index.html").is_file():
        import sysconfig

        folder = Path(sysconfig.get_path("data")) / "share" / "worldroom" / "ui"

    @app.get("/")
    def index():
        return FileResponse(folder / "index.html")

    @app.get("/style.css")
    def stylesheet():
        return FileResponse(folder / "style.css")

    @app.get("/mark.svg")
    def mark():
        return FileResponse(folder / "mark.svg")

    for subdir in ("dist", "fonts", "art"):
        app.mount(
            "/" + subdir, StaticFiles(directory=str(folder / subdir), check_dir=False), name=subdir
        )
    return app
