"""Install Worldroom's agent bridge and app-run inference surfaces."""

from __future__ import annotations

import json
import hmac
import math
import secrets
from contextlib import closing
from copy import deepcopy
from functools import wraps
import threading
import time
import uuid
import socket

from fastapi import HTTPException, Request, Response

from . import providers
from . import media
from .bridge import WORKFLOW_TOOLS
from .contracts import read_page, track_kwargs
from ..commands import Commands
from .. import projections
from ..research import fetch_source
from ..storage import DomainError
from .policy import Grants, digest, fail, integer, vault_key


AUTHOR_ACTIONS = {"apply", "research", "import", "review", "audience", "compare"}
GRANT_ACTIONS = AUTHOR_ACTIONS | {"read", "context", "propose"}


def _text(data, key, max_length=4000, default=None):
    value = data.get(key, default)
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        fail(422, f"invalid {key}")
    return value


def _list(data, key, limit=30):
    value = data.get(key, [])
    if (
        not isinstance(value, list)
        or len(value) > limit
        or any(not isinstance(i, str) or len(i) > 180 for i in value)
    ):
        fail(422, f"invalid {key}")
    return value


class Journal:
    def __init__(self, store):
        self.store = store
        self.lock = threading.RLock()
        with closing(store.connect()) as con, con:
            con.execute(
                "CREATE TABLE IF NOT EXISTS work_records(kind TEXT,id TEXT,data TEXT NOT NULL,PRIMARY KEY(kind,id))"
            )

    def put(self, kind, rid, data):
        with closing(self.store.connect()) as con, con:
            con.execute(
                "INSERT INTO work_records(kind,id,data) VALUES(?,?,?) ON CONFLICT(kind,id) "
                "DO UPDATE SET data=excluded.data",
                (kind, rid, json.dumps(data, ensure_ascii=False)),
            )

    def get(self, kind, rid):
        with closing(self.store.connect()) as con:
            row = con.execute("SELECT data FROM work_records WHERE kind=? AND id=?", (kind, rid)).fetchone()
        if not row:
            fail(404, "record unavailable")
        return json.loads(row["data"])

    def find(self, kind, rid):
        try:
            return self.get(kind, rid)
        except HTTPException as exc:
            if exc.status_code != 404:
                raise
            return None

    def all(self, kind):
        with closing(self.store.connect()) as con:
            return [
                json.loads(r["data"])
                for r in con.execute(
                    "SELECT data FROM work_records WHERE kind=? ORDER BY rowid DESC", (kind,)
                )
            ]


def install_routes(app, store, owner, context_fn, propose_fn, commit_fn=None, origin=None):
    """owner(Request) must authenticate the local UI and validate mutating origins."""
    grants = Grants(store, origin)
    journal = Journal(store)
    previews = {}
    preview_lock = threading.Lock()
    grant_lock = threading.RLock()
    active_jobs = threading.BoundedSemaphore(2)
    active_connections = {}
    negotiated = {}

    def profile_key(provider, model, origin):
        secret = vault_key(providers.credential_id(provider, origin))
        credential = hmac.digest(
            app.state.workroom.secret, (secret or "unconfigured").encode(), "sha256"
        ).hex()
        return digest([provider, origin, model, credential, providers.ADAPTER_VERSION])

    # Never resubmit an interrupted billable call on service restart.
    for existing in journal.all("ai_job"):
        if existing["state"] in {"queued", "running"}:
            existing.update(
                state="paused", error="Service restarted; provider completion and usage may be unknown."
            )
            existing["steps"].append(
                {"seq": len(existing["steps"]) + 1, "stage": "interrupted", "at": time.time()}
            )
            journal.put("ai_job", existing["id"], existing)

    def policy_args(body):
        branch = _text(body, "branch", 180, "main")
        store.head(branch)
        view = body.get("view", "player")
        if not isinstance(view, str) or view not in {
            "author",
            "reader",
            "player",
            "gm",
            "developer",
            "collaborator",
        }:
            fail(422, "unknown view")
        reveal = integer(body, "reveal", 1, 0, 1_000_000)
        return branch, view, reveal

    def scope(body):
        branch, view, reveal = policy_args(body)
        track = _text(body, "revealTrack", 180) if body.get("revealTrack") is not None else None
        head = store.head(branch)
        rev = body.get("rev") or head
        if not isinstance(rev, str) or len(rev) > 180:
            fail(422, "invalid revision")
        task = _text(body, "task", 12000)
        focus = _list(body, "focus")
        operation = body.get("operation", "text")
        if operation not in ("text", "vision", "embeddings", "image", "tools", "investigate"):
            fail(422, "unsupported operation")
        asset_id = _text(body, "assetId", 180) if operation == "vision" else None
        region = body.get("region")
        if region is not None and (
            not asset_id
            or not isinstance(region, list)
            or len(region) != 4
            or any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in region)
            or region[2] <= 0
            or region[3] <= 0
            or region[0] + region[2] > 1
            or region[1] + region[3] > 1
        ):
            fail(422, "region must be a normalized x, y, width and height inside the selected image")
        if asset_id and asset_id not in focus:
            focus = [asset_id, *focus]
        limit = integer(body, "maxRecords", 30, 1, 100)
        chars = integer(body, "contextCharacters", 18000, 256, 50000)
        if view != "author" and rev != head:
            current = context_fn(
                branch,
                head,
                view,
                reveal,
                task,
                focus or None,
                limit=limit,
                budget=chars,
                **track_kwargs(track),
            )
            if rev == current["revision"]:
                rev = head
        packet = context_fn(
            branch, rev, view, reveal, task, focus or None, limit=limit, budget=chars, **track_kwargs(track)
        )
        return {
            "branch": branch,
            "rev": rev,
            "view": view,
            "reveal": reveal,
            "revealTrack": track,
            "task": task,
            "focus": focus,
            "operation": operation,
            "assetId": asset_id,
            "region": region,
            "maxRecords": limit,
            "contextCharacters": chars,
        }, packet

    def agent_scope(request, action, body):
        grant = grants.authorize(request.headers.get("authorization", ""), action)
        permitted_branch = {grant["branch"]} if grant["view"] == "author" else {"published"}
        if (
            "branch" in body
            and (not isinstance(body["branch"], str) or body["branch"] not in permitted_branch)
        ) or ("view" in body and body["view"] != grant["view"]):
            fail(403, "outside grant")
        if "reveal" in body and body["reveal"] != grant["reveal"]:
            fail(403, "outside grant")
        if "revealTrack" in body and body["revealTrack"] != grant.get("revealTrack"):
            fail(403, "outside grant")
        if "version" in body and (type(body["version"]) is not int or body["version"] != 1):
            fail(400, "unsupported command version")
        if "project" in body and body["project"] != (
            store.project_id if grant["view"] == "author" else "published"
        ):
            fail(403, "outside grant")
        if (
            "method" in body
            and body["method"]
            != {
                "read": "world.read",
                "context": "context.build",
                "propose": "changes.propose",
                "apply": "changes.commit",
                "research": "source.capture",
            }.get(action)
        ):
            fail(400, "wrong command for this tool")
        trace_call(request, grant, action)
        return grant

    def trace_call(request, grant, action):
        protocol = request.headers.get("X-Worldroom-MCP-Version")
        if protocol not in {"2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25", "2026-07-28"}:
            protocol = None
        rid = str(uuid.uuid4())
        request.state.agent_call_id = rid
        journal.put(
            "agent_call",
            rid,
            {
                "id": rid,
                "grant": grant["id"],
                "action": action,
                "admitted": True,
                "reportedProtocol": protocol,
                "at": time.time(),
            },
        )

    def tracked(fn):
        @wraps(fn)
        def call(request: Request, body: dict):
            began = time.monotonic()
            status = "failed"
            evidence = {}
            try:
                result = fn(request, body)
                status = "returned"
                for field in ("contextReceipt", "proposal", "revision", "state"):
                    if field in result:
                        evidence[field] = result[field]
                return result
            except DomainError as exc:
                status = exc.code
                raise
            except HTTPException as exc:
                status = "HTTP_" + str(exc.status_code)
                raise
            finally:
                rid = getattr(request.state, "agent_call_id", None)
                if rid:
                    prior = journal.get("agent_call", rid)
                    for field in ("context", "contextReceipt", "baseRev", "expectedHead"):
                        if field in body and isinstance(body[field], str):
                            evidence.setdefault(field, body[field][:180])
                    journal.put(
                        "agent_call",
                        rid,
                        {
                            **prior,
                            "outcome": status,
                            "elapsedMs": round((time.monotonic() - began) * 1000),
                            "references": evidence,
                            "externalModel": "unknown",
                            "externalSpend": "unknown",
                        },
                    )

        return call

    def save_receipt(grant, branch, rev, packet, task):
        rid = str(uuid.uuid4())
        rows = packet.get("records", [])
        reads = {
            r["id"]: r["version"] for r in rows if isinstance(r, dict) and r.get("id") and r.get("version")
        }
        journal.put(
            "agent_context",
            rid,
            {
                "grant": grant["id"],
                "branch": branch,
                "rev": rev,
                "visibleRev": packet.get("revision", rev),
                "reads": reads,
                "task": task,
                "packetDigest": digest(packet),
                "at": time.time(),
            },
        )
        return rid

    @app.get("/v1/agent/grants")
    def list_grants(request: Request):
        owner(request)
        return {"grants": grants.list()}

    @app.get("/v1/agent/grants/{gid}/calls")
    def grant_calls(gid: str, request: Request):
        owner(request)
        if not any(row["id"] == gid for row in grants.list()):
            fail(404, "grant unavailable")
        with closing(store.connect()) as con:
            rows = con.execute(
                "SELECT data FROM work_records WHERE kind='agent_call' AND json_extract(data,'$.grant')=? ORDER BY rowid DESC LIMIT 50",
                (gid,),
            )
            return {"calls": [json.loads(r[0]) for r in rows]}

    @app.post("/v1/agent/grants")
    def add_grant(request: Request, body: dict):
        owner(request)
        branch, view, reveal = policy_args(body)
        actions = body.get("actions", ["read", "context"])
        if (
            not isinstance(actions, list)
            or not actions
            or any(not isinstance(x, str) or x not in GRANT_ACTIONS for x in actions)
        ):
            fail(422, "invalid grant actions")
        if view != "author" and any(a in actions for a in AUTHOR_ACTIONS):
            fail(422, "restricted projections support reads and private suggestions")
        ids, kinds = _list(body, "allowedIds", 100), _list(body, "allowedKinds", 30)
        hosts = _list(body, "allowHosts", 16)
        if "research" in actions and (not hosts or "propose" not in actions):
            fail(
                422,
                "research requires proposal permission and explicit public HTTPS hosts",
            )
        counterparts = _list(body, "compareBranches", 16)
        if "import" in actions and "propose" not in actions:
            fail(422, "import requires proposal permission")
        if "compare" in actions:
            if not counterparts or branch in counterparts:
                fail(
                    422, "compare requires an explicitly allowlisted counterpart branch"
                )
            for counterpart in counterparts:
                store.head(counterpart)
        elif counterparts:
            fail(422, "counterpart branches require comparison permission")
        if "apply" in actions and (commit_fn is None or (branch == "main" and not ids)):
            fail(422, "main auto-apply needs an object allowlist")
        policy = {
            "branch": branch,
            "view": view,
            "reveal": reveal,
            "revealTrack": _text(body, "revealTrack", 180)
            if body.get("revealTrack") is not None
            else None,
            "allowHistory": view == "author" and body.get("allowHistory") is True,
            "actions": sorted(set(actions)),
            "allowedIds": ids,
            "allowedKinds": kinds,
            "allowHosts": hosts,
            "compareBranches": sorted(set(counterparts)),
            "maxResearchBytes": integer(
                body, "maxResearchBytes", 200_000, 256, 2_000_000
            ),
            "maxOperations": integer(body, "maxOperations", 10, 1, 100),
        }
        with grant_lock:
            return grants.create(
                policy,
                integer(body, "ttlMinutes", 60, 1, 10080),
                integer(body, "maxCalls", 100, 1, 10000),
            )

    @app.delete("/v1/agent/grants/{gid}")
    def revoke_grant(gid: str, request: Request):
        owner(request)
        with grant_lock:
            grants.revoke(gid)
        return {"revoked": True}

    @app.get("/v1/agent/tools")
    def allowed_tools(request: Request):
        grant = grants.authorize(
            request.headers.get("authorization", ""), consume=False
        )
        return {
            "actions": grant["actions"],
            "view": grant["view"],
            "workflowTools": [
                name
                for name, tool in WORKFLOW_TOOLS.items()
                if tool[0] in grant["actions"]
            ],
        }

    @app.get("/v1/agent/discovery/{gid}")
    def prove_service(gid: str, nonce: str):
        return grants.answer_challenge(gid, nonce)

    @app.post("/v1/agent/context")
    @app.post("/v1/agent/read")
    @tracked
    def agent_read(request: Request, body: dict):
        one = request.url.path.endswith("/read")
        grant = agent_scope(request, "read" if one else "context", body)
        branch = grant["branch"]
        private = grant["view"] == "author"
        requested = body.get("revision") or body.get("rev")
        if requested is not None and (not isinstance(requested, str) or len(requested) > 180):
            fail(422, "invalid revision")
        rev = (requested if private else None) or store.head(branch)
        task = _text(body, "task", 12000, "Read a world record" if one else "Explore this world")
        focus = [_text(body, "id", 180)] if one else _list(body, "focus")
        track = grant.get("revealTrack")
        if one:
            read = read_page(
                app.state.workroom,
                branch,
                rev,
                grant["view"],
                grant["reveal"],
                focus[0],
                body.get("cursor"),
                integer(body, "limit", 100, 1, 100),
                reveal_track=track,
            )
            if private and read["backlinks"]:
                linked = store.lookup_many(branch, read["backlinks"], rev)
            elif read["backlinks"]:
                linked = app.state.workroom.records(
                    branch, rev, grant["view"], grant["reveal"], **track_kwargs(track)
                )[0]
            else:
                linked = {}
            rows = [read["record"], *[linked[rid] for rid in read["backlinks"] if rid in linked]]
            packet = {"records": rows, "revision": read["revision"]}
        else:
            if body.get("history") and not grant.get("allowHistory"):
                fail(403, "explicit history permission required")
            packet = context_fn(
                branch,
                rev,
                grant["view"],
                grant["reveal"],
                task,
                focus or None,
                limit=integer(body, "limit", 30, 1, 100),
                budget=integer(body, "budget", 18_000, 256, 50_000),
                history=bool(body.get("history")),
                **track_kwargs(track),
            )
        if not private and requested and requested != packet.get("revision"):
            fail(409, "view changed")
        rid = save_receipt(grant, branch, rev, packet, task)
        grants.authorize(request.headers.get("authorization", ""), consume=False)
        if not private:
            current, visible_rev = app.state.workroom.records(
                branch, None, grant["view"], grant["reveal"], **track_kwargs(track)
            )
            if visible_rev != packet["revision"] or any(
                current.get(r["id"], {}).get("version") != r.get("version") for r in packet["records"]
            ):
                fail(409, "the disclosed view changed; retrieve it again")
        if one:
            return {**read, "contextReceipt": rid, "project": store.project_id if private else "published"}
        return {**packet, "contextReceipt": rid, "project": store.project_id if private else "published"}

    def attach_reads(body, grant):
        rid = _text(body, "contextReceipt", 180, body.get("context"))
        manifest = journal.get("agent_context", rid)
        if (
            manifest["grant"] != grant["id"]
            or manifest["branch"] != grant["branch"]
            or body.get("baseRev", body.get("expectedHead")) != manifest.get("visibleRev", manifest["rev"])
        ):
            fail(403, "context receipt outside this grant or revision")
        return manifest

    from .workflows import install_workflow_routes

    install_workflow_routes(
        app, store, grants, grant_lock, agent_scope, tracked, attach_reads, propose_fn
    )

    @app.post("/v1/agent/research")
    @tracked
    def agent_research(request: Request, body: dict):
        grant = agent_scope(request, "research", body)
        manifest = attach_reads(body, grant)
        key = _text(body, "key", 180)
        rid = digest([grant["id"], key])
        request_hash = digest(body)
        with journal.lock:
            prior = journal.find("agent_research", rid)
            if prior and prior["requestHash"] != request_hash:
                fail(409, "research key reused for a different source")
            if prior and prior["state"] == "proposed":
                return prior["result"]
            if prior and prior["state"] == "fetching":
                fail(409, "capture in flight or interrupted; inspect the run before retrying with a new key")
            step = {
                "id": rid,
                "requestHash": request_hash,
                "grant": grant["id"],
                "state": "fetching",
                "basis": manifest["rev"],
            }
            journal.put("agent_research", rid, step)
        try:
            source = fetch_source(
                store,
                _text(body, "url", 2048),
                grant["allowHosts"],
                _text(body, "title", 300),
                limit=grant["maxResearchBytes"],
            )
            with grant_lock:
                grants.authorize(request.headers.get("authorization", ""), "propose", consume=False)
                item = {
                    "id": "source",
                    "ops": [{"op": "put", "record": source}],
                    "reads": manifest["reads"],
                    "requires": [],
                }
                prop = propose_fn(
                    {
                        "branch": grant["branch"],
                        "baseRev": manifest["rev"],
                        "key": "research-" + key,
                        "title": source["title"],
                        "items": [item],
                        "context": body.get("contextReceipt") or body.get("context"),
                    },
                    "agent:" + grant["id"],
                )
                result = {
                    "proposal": prop["id"],
                    "state": "proposed",
                    "source": source["id"],
                    "locator": source["locator"],
                    "bytes": source["originalBytes"],
                    "excerpt": source["text"][:1500],
                    "rights": source["rights"],
                }
                journal.put("agent_research", rid, {**step, "state": "proposed", "result": result})
                return result
        except Exception:
            journal.put("agent_research", rid, {**step, "state": "failed"})
            raise

    @app.post("/v1/agent/proposals")
    @tracked
    def submit(request: Request, body: dict):
        with grant_lock:
            grant = agent_scope(request, "propose", body)
            manifest = attach_reads(body, grant)
            items = body.get("items")
            if not isinstance(items, list) or not items or len(items) > grant["maxOperations"]:
                fail(422, "proposal item limit")
            title = _text(body, "title", 500, "Proposed changes")
            if grant["view"] != "author":
                # Never interpret a restricted caller's arbitrary ID as an internal world ID.
                # Keep the submitted wording as private evidence for the owner, along with
                # actual read guards mapped solely through the caller's prior visible packet.
                room = app.state.workroom
                state = store.state(grant["branch"], manifest["rev"])
                seen = {
                    rid: r["version"]
                    for rid, r in state.items()
                    if projections.object_handle(room.secret, grant["view"], rid) in manifest["reads"]
                }
                scope_key = _text(body, "key", 180)
                wrapped = []
                for idx, item in enumerate(items):
                    if not isinstance(item, dict) or len(json.dumps(item, ensure_ascii=False)) > 18_000:
                        fail(422, "invalid private suggestion")
                    draft_id = "inbox-" + digest([grant["id"], scope_key, idx])[:32]
                    record = {
                        "id": draft_id,
                        "kind": "Document",
                        "title": str(item.get("title", title))[:300],
                        "text": json.dumps(item, ensure_ascii=False, indent=2),
                        "editorial": "proposed",
                        "visibility": "author",
                        "refs": list(seen),
                        "submittedView": grant["view"],
                        "inputRevision": manifest["rev"],
                    }
                    wrapped.append(
                        {
                            "id": str(idx + 1),
                            "ops": [{"op": "put", "record": record}],
                            "requires": [],
                            "reads": seen,
                        }
                    )
                propose_fn(
                    {
                        "branch": grant["branch"],
                        "baseRev": manifest["rev"],
                        "key": scope_key,
                        "title": title,
                        "items": wrapped,
                        "context": body.get("contextReceipt") or body.get("context"),
                    },
                    "agent:" + grant["id"],
                )
                return {"state": "queued_for_review"}
            try:
                items = [Commands.normalize_item(item) for item in items]
            except (TypeError, KeyError, AttributeError, ValueError):
                fail(400, "invalid proposal item")
            for item in items:
                if not isinstance(item, dict) or not isinstance(item.get("reads", {}), dict):
                    fail(422, "invalid proposal item")
                item["reads"] = {**item.get("reads", {}), **manifest["reads"]}
            payload = {
                "branch": grant["branch"],
                "baseRev": manifest["rev"],
                "key": _text(body, "key", 180),
                "title": title,
                "items": items,
                "context": body.get("contextReceipt") or body.get("context"),
            }
            result = propose_fn(payload, "agent:" + grant["id"])
            for item in result["items"]:
                item["state"] = item.get("status", "proposed")
                item["conflicts"] = [
                    {"code": "READ_CHANGED", "object": rid, "expectedVersion": item["reads"].get(rid)}
                    for rid in item.get("changed", [])
                ]
            return {
                **result,
                "proposal": result["id"],
                "proposalVersion": result["digest"],
                "basis": manifest["rev"],
                "storedAtHead": store.head(grant["branch"]),
                "headAdvanced": False,
            }

    @app.post("/v1/agent/apply")
    @tracked
    def apply(request: Request, body: dict):
        with grant_lock:
            grant = agent_scope(request, "apply", body)
            manifest = attach_reads(body, grant)
            branch = grant["branch"]
            state = store.state(branch, manifest["rev"])
            ops = body.get("ops")
            if not isinstance(ops, list) or not 1 <= len(ops) <= grant["maxOperations"]:
                fail(422, "operation limit")
            try:
                ops = [
                    part
                    for i, op in enumerate(ops)
                    for part in (
                        Commands.normalize_item({"id": str(i), **op})["ops"] if "action" in op else [op]
                    )
                ]
            except (TypeError, KeyError, AttributeError, ValueError):
                fail(400, "invalid delegated action")
            if not ops or len(ops) > grant["maxOperations"]:
                fail(429, "delegated operation budget exceeded")
            for op in ops:
                if (
                    not isinstance(op, dict)
                    or op.get("op") != "put"
                    or not isinstance(op.get("record"), dict)
                ):
                    fail(403, "apply accepts scoped record edits")
                rec = op["record"]
                rid = rec.get("id")
                if not isinstance(rid, str) or not isinstance(rec.get("kind"), str):
                    fail(422, "automatic edits need a record ID and kind")
                prior = state.get(rid, {})
                if grant["allowedIds"] and rid not in grant["allowedIds"]:
                    fail(403, "object outside grant")
                if grant["allowedKinds"] and rec.get("kind") not in grant["allowedKinds"]:
                    fail(403, "kind outside grant")
                if prior and rec["kind"] != prior.get("kind"):
                    fail(403, "changing a record's kind requires review")
                if rec["kind"].lower() in {
                    "decision",
                    "grant",
                    "disclosure",
                    "policy",
                    "permission",
                    "extension",
                    "adoption",
                    "exception",
                }:
                    fail(403, "protected record")
                protected = (
                    "visibility",
                    "reveal",
                    "audience",
                    "audiences",
                    "editorial",
                    "status",
                    "decision",
                    "decisionId",
                    "mode",
                    "holder",
                    "continuity",
                    "publicText",
                    "publicTitle",
                    "publicAliases",
                    "approvedBlob",
                    "approvedExtract",
                    "approvedRendition",
                    "releaseId",
                    "redistributable",
                )
                if branch == "main":
                    if not prior:
                        fail(403, "bounded main edits require an existing target")
                    ignored = {"version", "versionId", "refs"}
                    # Restrict automatic main edits to links. All other fields must be unchanged.
                    if {k: v for k, v in prior.items() if k not in ignored} != {
                        k: v for k, v in rec.items() if k not in ignored
                    }:
                        fail(403, "only bounded reference updates allowed on main")
                    links = rec.get("refs", [])
                    if not isinstance(links, list) or not all(isinstance(s, str) for s in links):
                        fail(422, "record references must be a list of IDs")
                    if not set(prior.get("refs", [])).issubset(links):
                        fail(403, "removing an existing reference requires review")
                else:
                    if prior.get("editorial") in {"rejected", "superseded"}:
                        fail(403, "reopening a decision requires review")
                    if rec.get("editorial") != "proposed" or rec.get("visibility", "author") != "author":
                        fail(403, "experiment edits must create a private proposed version")
                    if any(
                        rec.get(k)
                        for k in (
                            "decision",
                            "decisionId",
                            "approvedExtract",
                            "approvedRendition",
                            "approvedBlob",
                            "publicAliases",
                            "releaseId",
                            "redistributable",
                        )
                    ):
                        fail(403, "an experiment draft cannot inherit acceptance or publication approval")
                    # Preserve classification on existing records even when deriving a private,
                    # proposed revision of an accepted object with the same stable identity.
                    editable = {
                        "editorial",
                        "visibility",
                        "decision",
                        "decisionId",
                        "approvedExtract",
                        "approvedRendition",
                        "releaseId",
                        "redistributable",
                    }
                    if prior and any(rec.get(k) != prior.get(k) for k in protected if k not in editable):
                        fail(403, "authority or disclosure change requires review")
            grants.reserve_writes(grant, _text(body, "key", 180), body, len(ops))
            result = commit_fn(
                {
                    "branch": branch,
                    "expectedHead": manifest["rev"],
                    "key": _text(body, "key", 180),
                    "items": [{"id": "delegated", "ops": ops, "requires": [], "reads": manifest["reads"]}],
                    "message": _text(body, "title", 500),
                },
                "agent:" + grant["id"],
            )
            return {**result, "parents": [result["parent"]], "receipt": result["key"]}

    @app.get("/v1/ai/providers")
    def provider_list(request: Request):
        owner(request)
        return {
            "providers": [
                {
                    "id": key,
                    "label": name,
                    "configured": key == "ollama" or bool(vault_key(key)),
                    "endpoint": providers.ORIGINS[key],
                    "capabilities": {f: "unknown" for f in providers.FEATURES},
                    "availableOperations": providers.OPERATIONS[key],
                }
                for key, name in (
                    ("ollama", "Local or self-hosted Ollama"),
                    ("openai", "OpenAI Responses"),
                    ("anthropic", "Claude Messages"),
                )
            ]
        }

    @app.post("/v1/ai/providers/{provider}/key")
    def set_key(provider: str, body: dict, request: Request):
        owner(request)
        origin = providers.endpoint(provider, body.get("endpoint"))
        vault_key(providers.credential_id(provider, origin), _text(body, "key", 4096))
        return {"configured": True}

    @app.delete("/v1/ai/providers/{provider}/key")
    def remove_key(provider: str, request: Request, endpoint: str | None = None):
        owner(request)
        selected = providers.endpoint(provider, endpoint)
        cid = providers.credential_id(provider, selected)
        vault_key(cid, clear=True)
        return {"vaultCleared": True, "configured": bool(vault_key(cid))}

    @app.post("/v1/ai/probe")
    def probe_model(body: dict, request: Request):
        owner(request)
        provider = _text(body, "provider", 20)
        model = _text(body, "model", 200)
        origin = providers.endpoint(provider, body.get("endpoint"))
        p = providers.probe(provider, model, origin)
        profile = profile_key(provider, model, origin)
        p["adapterOperations"] = providers.OPERATIONS[provider]
        for job in journal.all("ai_job"):
            if (job["provider"], job["model"], job["endpoint"]) != (provider, model, origin):
                continue
            if job.get("profileKey") != profile or (
                p.get("modelRevision") and p["modelRevision"] != job.get("modelRevision")
            ):
                continue
            if job["state"] not in {"awaiting_review", "completed"}:
                continue
            feat = {
                "text": "text",
                "vision": "vision",
                "tools": "tools",
                "investigate": "structured",
                "embeddings": "embeddings",
                "image": "imageGeneration",
            }[job.get("operation", "text")]
            if feat == "structured" and not job.get("result", {}).get("finding"):
                continue
            if feat != "tools" or any(s["stage"].startswith("read_evidence") for s in job["steps"]):
                p["observed"].setdefault(feat, "completed request")
            if job.get("outputMode") == "json" and "structured" in job.get("result", {}):
                p["observed"].setdefault("structured", "validated JSON object")
        if len(negotiated) >= 128:
            negotiated.pop(next(iter(negotiated)))
        negotiated[profile] = p
        return p

    @app.post("/v1/ai/preview")
    def preview(body: dict, request: Request):
        owner(request)
        spec, packet = scope(body)
        if "provider" in body:
            provider = _text(body, "provider", 20)
            spec["intendedRecipient"] = {
                "provider": provider,
                "model": _text(body, "model", 200),
                "endpoint": providers.endpoint(provider, body.get("endpoint")),
            }
        key = secrets.token_urlsafe(24)
        raw = json.dumps(packet, ensure_ascii=False).encode()
        if len(raw) > 1_000_000:
            fail(422, "context too large; narrow focus")
        with preview_lock:
            for k, (_, _, _, expiry) in list(previews.items()):
                if time.time() > expiry:
                    del previews[k]
            if len(previews) >= 64:
                fail(429, "preview capacity; allow stale previews to expire")
            attached = (
                media.attachment(store, app.state.workroom, spec, packet)
                if spec["operation"] == "vision"
                else None
            )
            previews[key] = (spec, packet, attached, time.time() + 300)
        return {
            "packet": packet,
            "digest": key,
            "contentHash": digest(packet),
            "bytes": len(raw) + (attached["bytes"] if attached else 0),
            "attachments": [attached] if attached else [],
            "recipient": spec.get("intendedRecipient"),
        }

    def update(jid, state=None, stage=None, **changes):
        with journal.lock:
            j = journal.get("ai_job", jid)
            if j["state"] in {"cancelled", "failed", "completed", "awaiting_review"}:
                return j
            if state:
                j["state"] = state
            if stage:
                j["steps"].append({"seq": len(j["steps"]) + 1, "stage": stage, "at": time.time()})
            j.update(changes)
            journal.put("ai_job", jid, j)
            return j

    def worker(jid, spec, packet, attached):
        try:
            if update(jid, "running", "sending context")["state"] != "running":
                return
            if spec["rev"] != store.head(spec["branch"]):
                update(
                    jid,
                    "paused",
                    "head changed before dispatch",
                    error="Preview the current world again before sending.",
                )
                return
            _, now = scope(spec)
            # A changed disclosure or withdrawn excerpt invalidates the consented packet.
            if digest(now) != digest(packet):
                update(jid, "paused", "context policy changed", error="A fresh context preview is required.")
                return
            tick = 0

            def observe(n):
                nonlocal tick
                if time.monotonic() - tick > 0.7:
                    update(jid, stage="receiving output", outputBytes=n)
                    tick = time.monotonic()

            def cancelled():
                return journal.get("ai_job", jid)["state"] == "cancelled"

            def register(connection, request_bytes):
                with journal.lock:
                    if cancelled() or time.time() >= spec["deadline"]:
                        raise providers.ProviderFailure("cancelled")
                    if store.head(spec["branch"]) != spec["rev"] or digest(scope(spec)[1]) != digest(packet):
                        raise providers.ProviderFailure("world or disclosure scope changed before dispatch")
                    if profile_key(spec["provider"], spec["model"], spec["endpoint"]) != spec["profileKey"]:
                        raise providers.ProviderFailure("provider credential scope changed before dispatch")
                    job = journal.get("ai_job", jid)
                    attempt = job.get("providerCallsStarted", 0) + 1
                    image_bytes = len(attached["preview"].split(",", 1)[1]) if attached else 0
                    text_bytes = job.get("reservedTextBytes", 0) + max(0, request_bytes - image_bytes)
                    if attempt > job["maxProviderCalls"] or text_bytes > spec["maxInputBytes"]:
                        raise providers.ProviderFailure("provider call or input byte budget exhausted")
                    update(
                        jid,
                        stage=f"authorized provider request {attempt}",
                        providerCallsStarted=attempt,
                        reservedTextBytes=text_bytes,
                        reservedWireBytes=job.get("reservedWireBytes", 0) + request_bytes,
                    )
                    active_connections[jid] = connection

            spec = {**spec, "_register": register, "jobId": jid}
            mode = spec["operation"]
            if mode == "vision":
                current_rendition = media.attachment(store, app.state.workroom, spec, now)
                if current_rendition["sha256"] != attached["sha256"]:
                    update(jid, "paused", "rendition changed", error="Preview the current rendition.")
                    return
                spec["attachment"] = attached
            if mode == "image":
                data, usage = providers.generate_image(spec, packet, cancelled)
                png = media.raster(data, max_side=2048)
                result = {
                    "blob": store.stage_blob(png),
                    "bytes": len(png),
                    "mediaType": "image/png",
                    "usage": usage,
                }
            elif mode == "embeddings":
                result = providers.embed_and_rank(spec, packet, cancelled, store)
            elif mode == "tools":

                def tool_checkpoint(label):
                    if (
                        cancelled()
                        or store.head(spec["branch"]) != spec["rev"]
                        or digest(scope(spec)[1]) != digest(packet)
                    ):
                        raise providers.ProviderFailure("authorization context changed")
                    update(jid, stage=label)

                result = providers.lookup_run(spec, packet, cancelled, tool_checkpoint)
                permitted = any(
                    s["stage"] == "read_evidence · permitted record"
                    for s in journal.get("ai_job", jid)["steps"]
                )
                result["toolUse"] = "permitted evidence read" if permitted else "no permitted evidence read"
                if not permitted:
                    result["validation"] = (
                        "The model answered without a permitted evidence lookup. Review the reply as a text suggestion."
                    )
            else:
                try:
                    result = providers.generate(spec, packet, observe, cancelled)
                except providers.ProviderFailure as exc:
                    if (
                        not spec["retryLimit"]
                        or exc.code != "provider HTTP 429"
                        or cancelled()
                        or time.time() + 1 >= spec["deadline"]
                    ):
                        raise
                    update(jid, stage="rate limited; one authorized retry")
                    time.sleep(0.8 + secrets.randbelow(400) / 1000)
                    if (
                        cancelled()
                        or store.head(spec["branch"]) != spec["rev"]
                        or digest(scope(spec)[1]) != digest(packet)
                    ):
                        raise providers.ProviderFailure("context changed before retry")
                    result = providers.generate(spec, packet, observe, cancelled)
            if mode in {"text", "vision", "investigate", "tools"} and not result.get("text", "").strip():
                update(
                    jid,
                    "failed",
                    "empty model response",
                    result=result,
                    error="The provider returned no usable text.",
                    usageUnknown=not bool(result.get("usage")),
                )
                return
            if mode == "investigate":
                try:
                    result["finding"] = providers.validated_finding(json.loads(result["text"]), packet)
                except ValueError:
                    result["validation"] = (
                        "Unsupported investigation output. Review the text and verify its evidence."
                    )
            elif spec.get("outputMode") == "json":
                try:
                    result["structured"] = providers.validated_options(json.loads(result["text"]), packet)
                except ValueError:
                    result["validation"] = (
                        "Option schema or evidence validation failed; preserved as editable text."
                    )
            update(
                jid,
                "completed" if mode == "embeddings" else "awaiting_review",
                "results ready",
                result=result,
                usageUnknown=not bool(result.get("usage")),
                stale=store.head(spec["branch"]) != spec["rev"],
            )
        except providers.ProviderFailure as exc:
            update(
                jid,
                "paused" if exc.uncertain else "failed",
                "provider stopped",
                error=exc.code,
                usageUnknown=exc.uncertain,
            )
        except Exception:
            update(
                jid,
                "paused",
                "provider stopped",
                error="Provider call failed; check connection and configuration.",
                usageUnknown=True,
            )
        finally:
            with journal.lock:
                active_connections.pop(jid, None)
            active_jobs.release()

    @app.post("/v1/ai/jobs")
    def start_job(body: dict, request: Request):
        principal = owner(request)
        provider = _text(body, "provider", 20)
        origin = providers.endpoint(provider, body.get("endpoint"))
        if body.get("allowEgress") is not True:
            fail(403, "approve sending the preview to the selected endpoint")
        if provider != "ollama" and not vault_key(provider):
            fail(422, "configure credentials before submitting")
        if body.get("hardCostLimit") is not None:
            fail(422, "hard currency cap unavailable for this adapter; use endpoint-enforced quota")
        key = _text(body, "expectedDigest", 200)
        # A preview handle is also the submit idempotency key. A repeat cannot cause another charge.
        with preview_lock:
            jid = digest([store.project_id, key])[:32]
            previous = journal.find("ai_job", jid)
            if previous:
                if previous.get("requestHash") != digest(body):
                    fail(409, "job key reused with changed request")
                return previous
            if key not in previews or previews[key][3] < time.time():
                fail(409, "preview expired")
            spec, packet, attached, _ = previews[key]
            target = {"provider": provider, "model": _text(body, "model", 200), "endpoint": origin}
            if spec.get("intendedRecipient") and spec["intendedRecipient"] != target:
                fail(409, "the approved recipient changed; preview the destination and material again")
            resume = body.get("resumeFrom")
            if resume:
                previous = journal.get("ai_job", _text(body, "resumeFrom", 180))
                if (
                    previous["state"] not in ("failed", "paused", "cancelled")
                    or previous["branch"] != spec["branch"]
                ):
                    fail(409, "only a stopped job on this branch can resume")
                if (previous.get("usageUnknown") or previous["state"] == "paused") and body.get(
                    "acceptPossibleDuplicateCharge"
                ) is not True:
                    fail(409, "confirm possible prior provider charges before starting another request")
            for field in (
                "task",
                "branch",
                "rev",
                "view",
                "reveal",
                "revealTrack",
                "focus",
                "operation",
                "assetId",
                "region",
                "maxRecords",
                "contextCharacters",
            ):
                actual = body.get(field)
                if (
                    field == "focus"
                    and spec.get("assetId")
                    and isinstance(actual, list)
                    and spec["assetId"] not in actual
                ):
                    actual = [spec["assetId"], *actual]
                if field == "rev" and actual == packet["revision"]:
                    actual = spec["rev"]
                if field in body and actual != spec[field]:
                    fail(409, "preview and job scope differ")
            if spec["rev"] != store.head(spec["branch"]):
                fail(409, "world changed; build a fresh preview")
            spec = {
                **spec,
                "provider": provider,
                "model": _text(body, "model", 200),
                "endpoint": origin,
                "maxOutputTokens": integer(body, "maxOutputTokens", 512, 16, 8192),
                "maxInputBytes": integer(body, "maxInputBytes", 128000, 128, 1000000),
                "maxSeconds": integer(body, "maxSeconds", 90, 5, 600),
                "outputMode": body.get("outputMode", "text"),
                "retryLimit": integer(body, "retryLimit", 0, 0, 1),
                "profileKey": profile_key(provider, target["model"], origin),
            }
            operation = spec["operation"]
            capabilities = negotiated.get(spec["profileKey"], {})
            if time.time() - capabilities.get("checkedAt", 0) > 3600:
                capabilities = {}
            feature = {
                "tools": "tools",
                "vision": "vision",
                "image": "imageGeneration",
                "investigate": "structured",
                "embeddings": "embeddings",
                "text": "structured" if spec["outputMode"] == "json" else "text",
            }[operation]
            if capabilities.get("declared", {}).get(feature) == "unsupported":
                fail(
                    422,
                    "the selected model does not advertise this operation; choose a different model or a text-only task",
                )
            spec["adapterVersion"] = providers.ADAPTER_VERSION
            spec["modelRevision"] = capabilities.get("modelRevision")
            spec["capabilityCheckedAt"] = capabilities.get("checkedAt")
            spec["resourceLimits"] = {
                "maximumImages": 1 if operation == "image" else 0,
                "maximumInputImages": 1 if attached else 0,
                "imageDimensions": "1024x1024" if operation == "image" else None,
                "embeddingInputs": 1 + len(packet.get("records", [])) if operation == "embeddings" else 0,
            }
            if (operation == "image" and provider != "openai") or (
                operation == "embeddings" and provider == "anthropic"
            ):
                fail(422, "operation unavailable with this adapter")
            if operation == "tools" and spec["maxOutputTokens"] < 32:
                fail(422, "tool runs need at least 32 output tokens")
            if operation == "tools" and not packet.get("records"):
                fail(422, "no visible evidence records to look up; a text task can explore an open question")
            if operation not in ("text", "vision") and (spec["retryLimit"] or spec["outputMode"] != "text"):
                fail(422, "unsupported combination of job settings")
            if spec["outputMode"] not in ("text", "json"):
                fail(422, "unsupported output mode")
            if (
                len(json.dumps(packet, ensure_ascii=False).encode()) + len(spec["task"].encode())
                > spec["maxInputBytes"]
            ):
                fail(422, "context exceeds input byte budget")
            if attached and attached["bytes"] > integer(body, "maxImageBytes", 2_000_000, 256, 8_000_000):
                fail(422, "rendition exceeds authorized image bytes")
            if not active_jobs.acquire(blocking=False):
                fail(429, "two local jobs are already running")
            spec["deadline"] = time.time() + spec["maxSeconds"]
            j = {
                "id": jid,
                **spec,
                "actor": str(principal),
                "state": "queued",
                "requestHash": digest(body),
                "resumedFrom": resume,
                "packetHash": digest(packet),
                "steps": [{"seq": 1, "stage": "queued", "at": time.time()}],
                "contextReceipt": packet.get("manifest"),
                "evidence": [
                    {"id": r.get("id"), "version": r.get("version")} for r in packet.get("records", [])
                ],
                "templateVersion": 1,
                "maxProviderCalls": 2 if operation == "tools" else 1 + spec["retryLimit"],
                "approvedDestination": origin,
                "attachmentReceipt": (
                    {k: v for k, v in attached.items() if k != "preview"} if attached else None
                ),
            }
            try:
                journal.put("ai_job", jid, j)
                threading.Thread(
                    target=worker, args=(jid, spec, packet, attached), daemon=True, name="worldroom-model-job"
                ).start()
            except BaseException:
                active_jobs.release()
                raise
            del previews[key]
        return j

    @app.get("/v1/ai/jobs")
    def list_jobs(request: Request):
        owner(request)
        return {"jobs": journal.all("ai_job")}

    @app.get("/v1/ai/jobs/{jid}")
    def get_job(jid: str, request: Request, after: int = 0):
        owner(request)
        j = journal.get("ai_job", jid)
        if j.get("proposalId"):
            prop = app.state.workroom.work("proposal", j["proposalId"])
            if prop:
                status = app.state.workroom.describe(prop, store.state(j["branch"]), store.head(j["branch"]))[
                    "status"
                ]
                j = {**j, "reviewStatus": status}
                if status == "reviewed":
                    j["state"] = "completed"
        if after < 0:
            fail(400, "invalid progress sequence")
        return {
            **j,
            "steps": [s for s in j["steps"] if s["seq"] > after],
            "nextSequence": j["steps"][-1]["seq"],
            "stale": store.head(j["branch"]) != j["rev"],
        }

    @app.get("/v1/ai/jobs/{jid}/related")
    def related(jid: str, id: str, request: Request):
        owner(request)
        j = journal.get("ai_job", jid)
        partition = j.get("result", {}).get("indexPartition")
        if j.get("operation") != "embeddings" or not partition:
            fail(404, "embedding index unavailable")
        _, packet = scope(j)
        return {"matches": media.related(store, partition, packet["records"], id)}

    @app.post("/v1/ai/jobs/{jid}/cancel")
    def cancel_job(jid: str, request: Request):
        owner(request)
        with journal.lock:
            result = update(
                jid,
                "cancelled",
                "cancel requested; no further world writes",
                usageUnknown=True,
                localLease="revoked",
                remoteCancellation="unconfirmed",
            )
            connection = active_connections.get(jid)
            if connection and connection.sock:
                try:
                    connection.sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass
                connection.close()
            return result

    @app.get("/v1/ai/jobs/{jid}/image")
    def job_image(jid: str, request: Request):
        owner(request)
        job = journal.get("ai_job", jid)
        if job.get("operation") != "image" or "blob" not in job.get("result", {}):
            fail(404, "generated rendition unavailable")
        return Response(
            store.blob(job["result"]["blob"]),
            media_type="image/png",
            headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
        )

    @app.post("/v1/ai/jobs/{jid}/propose")
    def propose_job(jid: str, body: dict, request: Request):
        owner(request)
        original = journal.get("ai_job", jid)
        if original["state"] != "awaiting_review":
            fail(409, "job has no reviewable result")
        job = deepcopy(original)
        if job["view"] != "author":
            # Only the owner promotes a released-view suggestion into a private draft.
            # The stored run retains exactly the handles and versions the model received.
            room = app.state.workroom
            visible, _ = room.records(
                job["branch"], job["rev"], job["view"], job["reveal"], **track_kwargs(job.get("revealTrack"))
            )
            seen = {e["id"]: e["version"] for e in job["evidence"]}
            if any(visible.get(k, {}).get("version") != v for k, v in seen.items()):
                fail(
                    409, "the evidence is no longer available to the original audience; build a fresh preview"
                )
            state = store.state(job["branch"], job["rev"])
            mapping = {
                key: rid
                for rid in state
                if (key := projections.object_handle(room.secret, job["view"], rid)) in seen
            }
            if set(mapping) != set(seen):
                fail(409, "the original evidence could not be resolved")
            job["evidence"] = [{"id": rid, "version": state[rid]["version"]} for rid in mapping.values()]
            if job.get("assetId"):
                job["assetId"] = mapping[job["assetId"]]
            finding = job["result"].get("finding")
            if finding:
                finding["evidence"] = [mapping[k] for k in finding["evidence"]]
                finding["evidenceVersions"] = {rid: state[rid]["version"] for rid in finding["evidence"]}
            for option in job["result"].get("structured", {}).get("options", []):
                option["evidence"] = [mapping[k] for k in option["evidence"]]
        title = _text(body, "title", 300, "Agent exploration")

        def save_choices(choices):
            proposal = propose_fn(
                {
                    "branch": job["branch"],
                    "baseRev": job["rev"],
                    "key": "job-proposal-" + jid,
                    "title": title,
                    "items": choices,
                    "context": job.get("contextReceipt"),
                },
                "job:" + jid,
            )
            if job.get("proposalId") != proposal["id"]:
                journal.put("ai_job", jid, {**original, "proposalId": proposal["id"]})
            return proposal

        if job["operation"] == "image":
            design = {
                "id": "spec-" + jid,
                "kind": "DesignSpec",
                "title": title + " · visual specification",
                "text": job["task"],
                "visibility": "author",
                "inputRevision": job["rev"],
                "runId": jid,
            }
            art = {
                "id": "image-" + jid,
                "kind": "Asset",
                "title": title,
                "blob": job["result"]["blob"],
                "media": "image/png",
                "refs": [design["id"]],
                "specId": design["id"],
                "inputRevision": job["rev"],
                "model": job["model"],
                "runId": jid,
                "visibility": "author",
                "approvedRendition": False,
            }
            ops = [{"op": "put", "record": r} for r in (design, art)]
        elif job["operation"] == "vision" and job.get("region") is not None:
            asset = job["assetId"]
            record = {
                "id": "observation-" + jid,
                "kind": "TraitObservation",
                "title": title,
                "text": job["result"]["text"],
                "refs": [asset],
                "assetId": asset,
                "region": job["region"],
                "regionUnits": "normalizedXYWH",
                "basisVersion": next(e["version"] for e in job["evidence"] if e["id"] == asset),
                "renditionSha256": job["attachmentReceipt"]["sha256"],
                "runId": jid,
                "inputRevision": job["rev"],
                "editorial": "proposed",
                "mode": "observation",
                "visibility": "author",
            }
            ops = [{"op": "put", "record": record}]
        elif job["operation"] == "investigate" and job["result"].get("finding"):
            finding = job["result"]["finding"]
            rec = {
                "id": "finding-" + jid,
                "kind": "Finding",
                "title": title,
                "text": finding["hypothesis"],
                "visibility": "author",
                "mode": "hypothesis",
                "refs": finding["evidence"],
                "runId": jid,
                "inputRevision": job["rev"],
                "assumptions": finding["assumptions"],
                "uncertainty": finding["uncertainty"],
                "unchecked": finding["unchecked"],
                "evidenceVersions": finding["evidenceVersions"],
                "support": finding["support"],
            }
            ops = [{"op": "put", "record": rec}]
        elif job["result"].get("structured", {}).get("options"):
            choices = []
            for idx, opt in enumerate(job["result"]["structured"]["options"], 1):
                record = {
                    "id": "draft-" + jid + "-" + str(idx),
                    "kind": "Document",
                    "title": opt["label"],
                    "text": opt["interpretation"],
                    "refs": opt["evidence"],
                    "runId": jid,
                    "visibility": "author",
                }
                choices.append(
                    {
                        "id": "option-" + str(idx),
                        "title": opt["label"],
                        "ops": [{"op": "put", "record": record}],
                        "requires": [],
                        "reads": {r["id"]: r["version"] for r in job["evidence"] if r["id"] and r["version"]},
                    }
                )
            return save_choices(choices)
        else:
            record = {
                "id": "draft-" + jid,
                "kind": "Document",
                "title": title,
                "text": job["result"]["text"],
                "visibility": "author",
                "runId": jid,
            }
            ops = [{"op": "put", "record": record}]
        return save_choices(
            [
                {
                    "id": "draft",
                    "ops": ops,
                    "requires": [],
                    "reads": {r["id"]: r["version"] for r in job["evidence"] if r["id"] and r["version"]},
                }
            ]
        )
