from __future__ import annotations

from contextlib import closing
from collections import OrderedDict
from functools import lru_cache
from io import BytesIO
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import secrets
import threading
import uuid

from . import projections
from .domain import canonical, fail, fingerprint, refs, validate_items


def now():
    return datetime.now(timezone.utc).isoformat()


def stable(*parts):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, canonical(parts)))


class Workroom:
    def __init__(self, store):
        self.store = store
        self.lock = threading.RLock()
        self.views = OrderedDict()
        self._navigation = None
        self._navigation_lock = threading.Lock()
        self.rendition_digest = lru_cache(maxsize=256)(
            lambda blob: hashlib.sha256(self.rendition(blob)).hexdigest()
        )
        with closing(store.connect()) as db, db:
            db.execute(
                "INSERT OR IGNORE INTO world_meta VALUES('view_salt',?)", (secrets.token_hex(32),)
            )
            self.secret = bytes.fromhex(
                db.execute("SELECT value FROM world_meta WHERE key='view_salt'").fetchone()[0]
            )

    def work(self, kind, identity):
        with closing(self.store.connect()) as db:
            row = db.execute(
                "SELECT data FROM work_records WHERE kind=? AND id=?", (kind, identity)
            ).fetchone()
        return json.loads(row[0]) if row else None

    def entries(self, kind):
        with closing(self.store.connect()) as db:
            return [
                json.loads(row[0])
                for row in db.execute(
                    "SELECT data FROM work_records WHERE kind=? ORDER BY rowid", (kind,)
                )
            ]

    def save(self, kind, key, data):
        with closing(self.store.connect()) as db, db:
            db.execute(
                "INSERT INTO work_records VALUES(?,?,?) ON CONFLICT(kind,id) DO UPDATE SET data=excluded.data",
                (kind, key, canonical(data)),
            )

    def rendition(self, blob):
        from PIL import Image, ImageOps, UnidentifiedImageError

        try:
            with Image.open(BytesIO(self.store.blob(blob))) as image:
                if image.width * image.height > 32_000_000:
                    fail("IMAGE_LIMIT", "Image is too large to publish.")
                rgba = ImageOps.exif_transpose(image).convert("RGBA")
                clean = Image.frombytes("RGBA", rgba.size, rgba.tobytes())
                out = BytesIO()
                clean.save(out, format="PNG")
                return out.getvalue()
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            fail("BAD_RENDITION", "Choose a supported raster for publication.")

    def records(self, branch="main", rev=None, view="author", reveal=1, reveal_track=None):
        current_head = self.store.head(branch)
        actual = rev or current_head
        if view == "author":
            return self.store.state(branch, actual), actual
        withdrawn = {r["id"] for r in self.entries("withdrawal")}
        key = (branch, actual, current_head, view, reveal, reveal_track, frozenset(withdrawn))
        with self.lock:
            if key in self.views:
                self.views.move_to_end(key)
                return self.views[key]
        state = self.store.state(branch, actual)
        current = self.store.state(branch, current_head) if actual != current_head else state
        material = projections.project(
            state,
            current,
            view,
            reveal,
            self.secret,
            withdrawn,
            reveal_track,
            self.rendition_digest,
        )
        result = material, projections.view_revision(material, self.secret)
        with self.lock:
            self.views[key] = result
            while (
                len(self.views) > 3
                or len(self.views) > 1
                and sum(len(entry[0]) for entry in self.views.values()) > 200000
            ):
                self.views.popitem(last=False)
        return result

    def audience_navigation(self, records):
        from .audience_navigation import AudienceNavigation

        # records() has already applied the current policy and withdrawal overlay.
        # Bind the index to that exact immutable map, including the reveal track.
        # One retained index bounds memory independently of the number of grants.
        with self._navigation_lock:
            if self._navigation is None or self._navigation.records is not records:
                self._navigation = AudienceNavigation(records)
            return self._navigation

    def context(
        self,
        branch,
        rev,
        view,
        reveal,
        task,
        focus=None,
        *,
        history=False,
        limit=30,
        budget=18000,
        reveal_track=None,
    ):
        revision = rev or self.store.head(branch)
        eligible_count = None
        if view == "author" and self.store.catalog(branch, rev=revision, limit=1)["total"] > 1000:
            found = (
                self.store.search(branch, task, rev=revision, limit=100, history=history)
                if task.strip()
                else []
            )
            records = {r["id"]: r for r in found}
            focuses = [focus] if isinstance(focus, str) else list(focus or [])
            roots = list(dict.fromkeys(focuses + [r["id"] for r in found[:5]]))
            for rid in roots[:15]:
                linked = self.store.neighborhood(branch, rid, rev=revision, limit=100, depth=2)
                records.update({r["id"]: r for r in linked["records"]})
            # Mandatory constraints are project-authored. Include all pages even if they exceed the packet budget.
            offset = 0
            while True:
                page = self.store.catalog(
                    branch, rev=revision, kinds=["Rule", "Intent"], limit=120, offset=offset
                )
                records.update({r["id"]: r for r in page["records"] if r.get("mandatory")})
                offset += len(page["records"])
                if offset >= page["total"] or not page["records"]:
                    break
            if not records:
                records = {
                    r["id"]: r
                    for r in self.store.catalog(branch, rev=revision, limit=limit)["records"]
                }
        else:
            records, revision = self.records(branch, rev, view, reveal, reveal_track)
            if view != "author" and len(records) > 1000:
                records, eligible_count = self.audience_navigation(records).context_candidates(
                    task, focus, limit, history
                )
        result = projections.packet(
            records,
            revision,
            branch if view == "author" else "published",
            task,
            focus,
            limit,
            budget,
            history,
        )
        if eligible_count is not None:
            result["eligibleRecords"] = eligible_count
            result["rankedCandidates"] = len(records)
            result["omittedForBudget"] = eligible_count - len(result["records"])
        if view == "author":
            choices = {}
            for record in result["records"]:
                if record.get("selectedOption"):
                    pins = self.store.choice_evidence(branch, record["id"], revision)
                    passages = []
                    for pin in pins:
                        original = self.store.record_version(
                            branch, pin["id"], pin["version"], revision, evidence_for=record["id"]
                        )
                        passages.append(
                            {**pin, "kind": original["kind"], "text": original.get("text", "")}
                        )
                    choices[record["id"]] = passages
            if choices:
                reserve = len(canonical(choices))
                result = projections.packet(
                    records, revision, branch, task, focus, limit, max(0, budget - reserve), history
                )
                keep = {r["id"] for r in result["records"]}
                result["choiceEvidence"] = {
                    rid: links for rid, links in choices.items() if rid in keep
                }
                if result["choiceEvidence"]:
                    result["characters"] += len(canonical(result["choiceEvidence"]))
        manifest = stable(
            self.store.project_id,
            branch,
            view,
            reveal,
            reveal_track,
            revision,
            task,
            focus,
            history,
            limit,
            budget,
            [r["version"] for r in result["records"]],
        )
        result["manifest"] = manifest
        self.save(
            "context",
            manifest,
            {
                "id": manifest,
                "branch": branch,
                "revision": revision,
                "view": view,
                "reveal": reveal,
                "revealTrack": reveal_track,
                "template": "worldroom.context/1",
                "history": history,
                "budget": budget,
                "selections": [
                    {
                        "id": r["id"],
                        "version": r["version"],
                        "selectors": r.get("anchors", []),
                        "reason": "focus"
                        if r["id"] in ([focus] if isinstance(focus, str) else (focus or []))
                        else (
                            "required"
                            if r.get("mandatory")
                            else "task relevance or linked evidence"
                        ),
                    }
                    for r in result["records"]
                ],
                "task": task,
                "sources": [{"id": r["id"], "version": r["version"]} for r in result["records"]],
                "created": now(),
                "packetDigest": hashlib.sha256(canonical(result).encode()).hexdigest(),
            },
        )
        return result

    def commit(self, payload, actor="owner"):
        return self.store.commit(
            payload["branch"],
            payload["expectedHead"],
            payload["items"],
            actor,
            payload["key"],
            payload.get("message", ""),
        )

    def propose(self, payload, actor="owner"):
        with self.lock:
            return self._propose(payload, actor)

    def _propose(self, payload, actor):
        branch, basis, key = payload["branch"], payload["baseRev"], payload["key"]
        identity = stable(self.store.project_id, actor, "propose", key)
        digest = hashlib.sha256(canonical(payload).encode()).hexdigest()
        prior = self.work("proposal", identity)
        if prior:
            if prior["digest"] != digest:
                fail("KEY_REUSED", "This proposal key was already used.", 409)
            return self.describe(prior, self.store.state(branch), self.store.head(branch))
        items = deepcopy(payload["items"])
        if not isinstance(items, list) or not 1 <= len(items) <= 1000:
            fail("BAD_ITEMS", "Supply between one and 1,000 proposal items.")
        if any(
            not isinstance(i, dict)
            or not isinstance(i.get("id"), str)
            or not i["id"]
            or not isinstance(i.get("ops"), list)
            or not i["ops"]
            for i in items
        ):
            fail("BAD_ITEM", "Each proposal item requires an ID and operations.")
        declared = {i["id"] for i in items}
        if len(declared) != len(items):
            fail("BAD_ITEM", "Duplicate proposal item IDs.")
        for item in items:
            requires = item.get("requires", [])
            if not isinstance(requires, list) or any(
                not isinstance(d, str) or d not in declared for d in requires
            ):
                fail("BAD_ITEM", "Every required proposal item must be declared in this proposal.")
        state = self.store.state(branch, basis)
        from .storage import DomainError

        try:
            validate_items(state, items)
            for item in items:
                item["validation"] = {"ready": True, "issues": []}
        except DomainError as exc:
            semantic = {
                "PREREQUISITE",
                "MIGRATION_REQUIRED",
                "CONSTRAINT",
                "TYPE_REQUIRED",
                "MISSING",
            }
            if exc.code not in semantic:
                raise
            grouped = {i["id"]: i for i in items}
            if len(grouped) != len(items):
                fail("BAD_ITEM", "Duplicate proposal item IDs.")
            for item in items:
                # Validate each choice together with its declared prerequisite closure.
                closed = set()
                pending = [item["id"]]
                while pending:
                    name = pending.pop()
                    if name in closed:
                        continue
                    if name not in grouped:
                        break
                    closed.add(name)
                    pending.extend(grouped[name].get("requires", []))
                try:
                    if not set(item.get("requires", [])) <= grouped.keys():
                        fail("PREREQUISITE", "Missing prerequisite item.")
                    validate_items(state, [i for i in items if i["id"] in closed])
                    item["validation"] = {"ready": True, "issues": []}
                except DomainError as issue:
                    if issue.code not in semantic:
                        raise
                    item["validation"] = {
                        "ready": False,
                        "issues": [{"code": issue.code, "reason": str(issue), **issue.details}],
                    }
        current = self.store.state(branch)
        for item in items:
            guards = item.setdefault("reads", {})
            if not isinstance(guards, dict):
                fail("BAD_GUARDS", "Expected an object mapping IDs to versions.")
            for op in item["ops"]:
                record = op.get("record", {})
                identity_written = record.get("id", op.get("id"))
                for rid in refs(record) | {identity_written}:
                    guards.setdefault(rid, state.get(rid, {}).get("version"))
            if any(state.get(rid, {}).get("version") != ver for rid, ver in guards.items()):
                fail("BAD_BASIS", "Read guards do not match the proposal's basis.", 409)
        obj = {
            "id": identity,
            "branch": branch,
            "baseRev": basis,
            "title": payload.get("title", "Proposed changes"),
            "actor": actor,
            "items": items,
            "created": now(),
            "digest": digest,
            "context": payload.get("context"),
            "rebasedFrom": payload.get("rebasedFrom"),
        }
        self.save("proposal", identity, obj)
        return self.describe(obj, current, self.store.head(branch))

    @staticmethod
    def describe(proposal, state, head):
        out = deepcopy(proposal)
        decisions = [r for r in state.values() if r["kind"] == "Decision"]
        established = {
            fingerprint(r)
            for r in state.values()
            if r["kind"] in {"Claim", "Intent", "Relationship"}
            and r.get("editorial", "accepted") == "accepted"
        }
        for item in out["items"]:
            prior = next(
                (
                    d
                    for d in decisions
                    if d.get("proposal") == out["id"]
                    and d.get("item") == item["id"]
                    and d.get("editorial") != "superseded"
                ),
                None,
            )
            prints = {fingerprint(op["record"]) for op in item["ops"] if op["op"] == "put"}
            identical = next(
                (
                    d
                    for d in decisions
                    if prints
                    and prints == set(d.get("fingerprints", []))
                    and d.get("disposition") == "rejected"
                    and d.get("editorial") != "superseded"
                ),
                None,
            )
            known = (
                bool(prints)
                and prints <= established
                and all(
                    op["op"] == "put" and op["record"].get("id") not in state for op in item["ops"]
                )
            )
            item["status"] = (
                prior["disposition"]
                if prior
                else (
                    "duplicate-rejection" if identical else ("established" if known else "proposed")
                )
            )
            item["changed"] = [
                rid
                for rid, ver in item.get("reads", {}).items()
                if state.get(rid, {}).get("version") != ver
            ]
            if identical:
                item["previousDecision"] = identical["id"]
        out["freshness"] = "current" if head == out["baseRev"] else "stale"
        out["status"] = (
            "reviewed" if all(i["status"] != "proposed" for i in out["items"]) else "proposed"
        )
        return out

    def review(self, body, actor="owner"):
        with self.lock:
            branch, expected = body["branch"], body["expectedHead"]
            original = self.work("proposal", body["proposal"])
            if not original or original["branch"] != branch:
                fail("NOT_FOUND", "Proposal not found.", 404)
            state = self.store.state(branch, expected)
            prop = self.describe(original, state, expected)
            accept, reject = set(body["accept"]), set(body["reject"])
            offered = {i["id"] for i in prop["items"]}
            if accept & reject or not accept | reject or (accept | reject) - offered:
                fail("BAD_SELECTION", "Select available items and one disposition per item.")
            if accept and original["baseRev"] != expected:
                reopening = body.get("reopen") and all(
                    i["status"] in {"rejected", "duplicate-rejection"} and not i["changed"]
                    for i in prop["items"]
                    if i["id"] in accept
                )
                if not reopening:
                    fail("STALE_HEAD", "Rebase this proposal and review its evidence again.", 409)
            result = []
            for item in prop["items"]:
                iid = item["id"]
                if iid not in accept | reject:
                    continue
                if item["status"] != "proposed" and not (
                    body.get("reopen")
                    and iid in accept
                    and item["status"] in {"rejected", "duplicate-rejection"}
                ):
                    fail("ALREADY_REVIEWED", "This item already has a decision.", 409)
                accepted = iid in accept
                if accepted and set(item.get("requires", [])) - accept:
                    fail("PREREQUISITE", "Include the proposal item's prerequisites.")
                decision = stable(prop["id"], iid, body["key"])
                ops = deepcopy(item["ops"]) if accepted else []
                for op in ops:
                    r = op.get("record")
                    if r is not None:
                        r["decision"] = decision
                        if r.get("editorial") in {None, "proposed"}:
                            r["editorial"] = "accepted"
                receipt = {
                    "id": decision,
                    "kind": "Decision",
                    "title": ("Accepted" if accepted else "Rejected")
                    + " · "
                    + item.get("title", iid),
                    "visibility": "author",
                    "text": body.get("reason", item.get("reason", "")),
                    "actor": actor,
                    "proposer": prop["actor"],
                    "proposal": prop["id"],
                    "item": iid,
                    "disposition": "accepted" if accepted else "rejected",
                    "basis": prop["baseRev"],
                    "evidence": deepcopy(
                        body.get("itemEvidence", {}).get(iid, item.get("evidence", []))
                    ),
                    "explanation": item.get("reason", ""),
                    "fingerprints": [
                        fingerprint(op["record"]) for op in item["ops"] if op["op"] == "put"
                    ],
                }
                if not accepted:
                    receipt["rejectedInterpretation"] = canonical(item["ops"])
                if body.get("reopen") and item.get("previousDecision"):
                    former = deepcopy(state[item["previousDecision"]])
                    former.update(editorial="superseded", supersededBy=decision)
                    ops.append({"op": "put", "record": former})
                    receipt["supersedes"] = former["id"]
                ops.append({"op": "put", "record": receipt})
                result.append(
                    {
                        "id": iid,
                        "ops": ops,
                        "reads": item["reads"] if accepted else {},
                        "requires": item.get("requires", []) if accepted else [],
                    }
                )
            return self.store.commit(
                branch, expected, result, actor, body["key"], "Review · " + prop["title"]
            )

    def rebase(self, identity, body):
        prop = self.work("proposal", identity)
        if not prop or prop["branch"] != body["branch"]:
            fail("NOT_FOUND", "Proposal not found.", 404)
        current = self.store.head(prop["branch"])
        if current != body["expectedHead"]:
            fail("STALE_HEAD", "The target moved.", 409)
        state = self.store.state(prop["branch"], current)
        desc = self.describe(prop, state, current)
        outstanding = {i["id"] for i in desc["items"] if i["status"] == "proposed"}
        items = deepcopy([i for i in prop["items"] if i["id"] in outstanding])
        if not items:
            fail("ALREADY_REVIEWED", "This proposal has no pending changes.", 409)
        prior = {i["id"]: i for i in desc["items"] if i["status"] == "accepted"}
        for item in items:
            satisfied = set()
            for requirement in item.get("requires", []):
                if requirement in outstanding:
                    continue
                dependency = prior.get(requirement)
                if not dependency:
                    fail("PREREQUISITE", "An earlier prerequisite was not adopted.")
                for op in dependency["ops"]:
                    if op["op"] == "delete":
                        unchanged = op["id"] not in state
                    else:
                        r = op["record"]
                        actual = state.get(r["id"], {})
                        unchanged = all(
                            actual.get(k) == v
                            for k, v in r.items()
                            if k not in {"version", "editorial", "decision"}
                        )
                    if not unchanged:
                        fail("READ_CHANGED", "A previously adopted prerequisite has changed.", 409)
                    satisfied.add(op.get("id") if op["op"] == "delete" else op["record"]["id"])
            for rid, version in item["reads"].items():
                actual = state.get(rid, {}).get("version")
                if actual != version:
                    if rid not in satisfied:
                        fail(
                            "READ_CHANGED",
                            "A premise changed. Create a revised proposal with the new evidence.",
                            409,
                        )
                    item["reads"][rid] = actual
            item["requires"] = [req for req in item.get("requires", []) if req in outstanding]
        return self.propose(
            {
                "branch": prop["branch"],
                "baseRev": current,
                "key": body["key"],
                "items": items,
                "title": prop["title"],
                "context": prop.get("context"),
                "rebasedFrom": identity,
            }
        )
