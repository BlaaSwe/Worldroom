"""Scoped agent workflows over existing Worldroom domain actions, not owner endpoints."""

from __future__ import annotations

import base64
import binascii

from fastapi import Request

from ..analysis import checks
from ..domain import refs
from ..importers import inspect_import
from ..timeviews import timeline
from . import _list, _text
from .bridge import TOOLS, WORKFLOW_TOOLS
from .policy import fail, integer

_AUDIENCES = {"reader", "player", "gm", "developer", "collaborator"}
_IMPORT_BYTES = 2_000_000


def _page(body):
    return integer(body, "offset", 0, 0, 1_000_000), integer(body, "limit", 30, 1, 100)


def _slice(rows, offset, limit):
    end = offset + limit
    return {
        "offset": offset,
        "total": len(rows),
        "nextOffset": end if end < len(rows) else None,
    }


def _summary(record):
    return {
        **{
            k: record[k]
            for k in ("id", "kind", "title", "version", "editorial")
            if k in record
        },
        "excerpt": str(record.get("text", ""))[:500],
    }


def _source_input(body):
    if ("content" in body) == ("contentBase64" in body):
        fail(422, "supply exactly one of content or contentBase64")
    if "contentBase64" in body:
        encoded = _text(body, "contentBase64", 2_666_668)
        try:
            content = base64.b64decode(encoded, validate=True)
        except (ValueError, binascii.Error):
            fail(422, "invalid source encoding")
    else:
        try:
            content = _text(body, "content", _IMPORT_BYTES).encode("utf-8")
        except UnicodeError:
            fail(422, "source must be valid UTF-8")
    if not content or len(content) > _IMPORT_BYTES:
        fail(413, "agent source imports are limited to 2 MB")
    return content, inspect_import(
        _text(body, "format", 30), content, _text(body, "title", 500)
    )


def _candidate(item):
    records = [op["record"] for op in item["ops"]]
    return {
        "id": item["id"],
        "title": item["title"],
        "requires": item["requires"],
        "records": [
            {**_summary(record), "sourceLocator": record["sourceLocator"]}
            for record in records
        ],
    }


def install_workflow_routes(
    app, store, grants, grant_lock, agent_scope, tracked, attach_reads, propose_fn
):
    room = app.state.workroom

    def snapshot(grant):
        branch, view, reveal = grant["branch"], grant["view"], grant["reveal"]
        return room.records(branch, None, view, reveal, grant.get("revealTrack"))

    def catalog(data, body):
        kinds = set(_list(body, "kinds", 30))
        rows = sorted(
            (r for r in data.values() if not kinds or r["kind"] in kinds),
            key=lambda r: (r.get("title", "").casefold(), r["id"]),
        )
        offset, limit = _page(body)
        return {
            "records": [_summary(r) for r in rows[offset : offset + limit]],
            **_slice(rows, offset, limit),
        }

    def read_workflow(operation, grant, body):
        branch, view = grant["branch"], grant["view"]
        private = view == "author"
        if operation == "capabilities":
            return {
                "project": store.project_id if private else "published",
                "branch": branch if private else "published",
                "view": view,
                "reveal": grant["reveal"],
                "revealTrack": grant.get("revealTrack"),
                "tools": [
                    name for name, tool in TOOLS.items() if tool[0] in grant["actions"]
                ],
                "actions": grant["actions"],
                "compareBranches": grant.get("compareBranches", []),
                "allowHistory": grant.get("allowHistory", False),
                "maxOperations": grant["maxOperations"],
                "expiresAt": grant["expiresAt"],
            }
        if private and operation in {"catalog", "search", "neighborhood"}:
            rev = store.head(branch)
            if operation == "catalog":
                offset, limit = _page(body)
                rows = store.catalog(
                    branch,
                    rev=rev,
                    kinds=_list(body, "kinds", 30) or None,
                    limit=limit,
                    offset=offset,
                )
                total = rows["total"]
                return {
                    "revision": rev,
                    "records": [_summary(r) for r in rows["records"]],
                    "total": total,
                    "offset": offset,
                    "nextOffset": offset + limit if offset + limit < total else None,
                }
            limit = integer(body, "limit", 30, 1, 100)
            if operation == "search":
                records = store.search(
                    branch, _text(body, "query", 500), rev=rev, limit=limit
                )
                return {"revision": rev, "records": [_summary(r) for r in records]}
            result = store.neighborhood(
                branch,
                _text(body, "id", 180),
                rev=rev,
                limit=limit,
                depth=integer(body, "depth", 1, 1, 2),
            )
            return {
                "revision": rev,
                "records": [_summary(r) for r in result["records"]],
                "links": [
                    {"from": e["source"], "to": e["target"]} for e in result["links"]
                ],
                "truncated": result["truncated"],
            }
        data, rev = snapshot(grant)
        if operation == "catalog":
            return {"revision": rev, **catalog(data, body)}
        if operation == "search":
            records = room.audience_navigation(data).search(
                _text(body, "query", 500), integer(body, "limit", 30, 1, 100)
            )
            return {"revision": rev, "records": [_summary(r) for r in records]}
        if operation == "neighborhood":
            identity = _text(body, "id", 180)
            if identity not in data:
                fail(404, "record unavailable")
            result = room.audience_navigation(data).neighborhood(
                identity,
                integer(body, "depth", 1, 1, 2),
                integer(body, "limit", 30, 1, 100),
            )
            return {
                **result,
                "records": [_summary(r) for r in result["records"]],
                "revision": rev,
            }
        result = timeline(data, rev)
        calendars = {
            r["id"]: t["calendar"] for t in result["tracks"] for r in t["events"]
        }
        order = result["partialOrder"] + sorted(
            set(result["cycles"]) | set(result["blockedByCycles"])
        )
        offset, limit = _page(body)
        page = order[offset : offset + limit]
        selected = set(page)
        cycles = set(result["cycles"])
        blocked = set(result["blockedByCycles"])
        return {
            "revision": rev,
            "coverage": result["coverage"],
            **_slice(order, offset, limit),
            "events": [
                {
                    **_summary(data[rid]),
                    "calendar": calendars.get(rid),
                    "when": data[rid].get("when"),
                    "cycle": rid in cycles,
                    "blockedByCycle": rid in blocked,
                }
                for rid in page
            ],
            "relations": [
                link
                for link in result["relations"]
                if link["before"] in selected or link["after"] in selected
            ][:400],
        }

    def source_text(grant, body):
        branch = grant["branch"]
        rev = store.head(branch)
        record = store.lookup(branch, _text(body, "id", 180), rev)
        if (
            not record
            or record["kind"] != "Source"
            or room.work("withdrawal", record["id"])
        ):
            fail(404, "source unavailable")
        saved = record.get("text", "")
        raw = saved
        if record.get("blob") and record.get("format") in {
            "text",
            "markdown",
            "json",
            "azgaar",
        }:
            raw = store.blob(record["blob"]).decode("utf-8-sig")
        return rev, record, raw

    def source_excerpt(grant, body):
        rev, record, raw = source_text(grant, body)
        start = integer(body, "start", 0, 0, _IMPORT_BYTES)
        length = integer(body, "length", 4000, 1, 40000)
        if start > len(raw):
            fail(422, "excerpt starts after the end of the source")
        end = min(start + length, len(raw))
        quote = raw[start:end]
        anchor = _anchor(record, start, end, quote)
        return {
            "revision": rev,
            "id": record["id"],
            "version": record["version"],
            "text": quote,
            "start": start,
            "end": end,
            "totalCharacters": len(raw),
            "anchor": anchor,
            "nextStart": end if end < len(raw) else None,
        }

    def source_coverage(grant, body):
        rev, source, raw = source_text(grant, body)
        sid = source["id"]
        withdrawn = {r["id"] for r in room.entries("withdrawal")}
        rows, spans = [], {"transcription": [], "interpretation": []}
        for record in store.state(grant["branch"], rev).values():
            if (
                record["id"] in withdrawn
                or record["id"] == sid
                or record["kind"] == "Decision"
            ):
                continue
            group = (
                "transcription"
                if record["kind"] in {"Block", "Extract", "Translation"}
                else "interpretation"
            )
            current, stale = [], 0
            for anchor in record.get("anchors", []):
                if anchor.get("sourceId") != sid:
                    continue
                start, end = anchor.get("start"), anchor.get("end")
                if (
                    anchor.get("version") == source["version"]
                    and type(start) is int
                    and type(end) is int
                    and 0 <= start < end <= len(raw)
                    and raw[start:end] == anchor.get("quote")
                ):
                    current.append([start, end])
                else:
                    stale += 1
            if current or stale or sid in refs(record):
                rows.append(
                    {
                        **_summary(record),
                        "group": group,
                        "spans": current[:20],
                        "staleAnchors": stale,
                    }
                )
                spans[group].extend(current)
        offset, limit = _page(body)
        rows.sort(key=lambda r: (r.get("title", "").casefold(), r["id"]))
        return {
            "id": sid,
            "version": source["version"],
            "revision": rev,
            "characters": len(raw),
            "coverage": "Counts exact current-version quotation ranges, not semantic completeness.",
            "transcribedCharacters": _covered(spans["transcription"]),
            "interpretedCharacters": _covered(spans["interpretation"]),
            "unanchoredRecords": sum(
                not r["spans"] and not r["staleAnchors"] for r in rows
            ),
            "staleAnchors": sum(r["staleAnchors"] for r in rows),
            "records": rows[offset : offset + limit],
            **_slice(rows, offset, limit),
        }

    def _covered(intervals):
        end = total = 0
        for start, next_end in sorted(intervals):
            total += max(0, next_end - max(start, end))
            end = max(end, next_end)
        return total

    def world_check(grant, body):
        data, rev = snapshot(grant)
        withdrawn = {r["id"] for r in room.entries("withdrawal")}
        at = body.get("at")
        if at is not None and not isinstance(at, dict):
            fail(422, "at must be a calendar-local time expression")
        report = checks(
            {rid: r for rid, r in data.items() if rid not in withdrawn},
            rev,
            at,
            _list(body, "focus", 100),
        )
        rows = report.pop("results")
        offset, limit = _page(body)
        bounded = []
        for row in rows[offset : offset + limit]:
            keep = {
                k: v
                for k, v in row.items()
                if k not in {"witnesses", "versions", "missing"}
            }
            for key in ("witnesses", "missing"):
                if key in row:
                    keep[key] = row[key][:100]
                    keep[key + "Count"] = len(row[key])
            if "versions" in row:
                keep["versions"] = {
                    k: v for k, v in list(row["versions"].items())[:100]
                }
            bounded.append(keep)
        return {**report, **_slice(rows, offset, limit), "results": bounded}

    def _anchor(source, start, end, quote):
        text = source.get("text", "")
        if (
            start is not None
            and end is not None
            and 0 <= start < end <= len(text)
            and text[start:end] == quote
        ):
            return {
                "sourceId": source["id"],
                "version": source["version"],
                "start": start,
                "end": end,
                "quote": quote,
            }
        return None

    def source_import(request, operation, grant, body):
        content, result = _source_input(body)
        source = result["source"]
        candidates = result["candidates"]
        source_meta = {k: v for k, v in source.items() if k != "text"}
        if operation == "import-preview":
            offset, limit = _page(body)
            return {
                "source": source_meta,
                "warnings": result["warnings"],
                "candidates": [
                    _candidate(i) for i in candidates[offset : offset + limit]
                ],
                **_slice(candidates, offset, limit),
            }
        branch = grant["branch"]
        selected = _list(body, "selected", 100)
        if len(set(selected)) != len(selected):
            fail(422, "select each candidate only once")
        with grant_lock:
            grants.authorize(
                request.headers.get("authorization", ""), "propose", consume=False
            )
            manifest = attach_reads(body, grant)
            rev = manifest["rev"]
            key = _text(body, "key", 180)
            if rev != store.head(branch):
                fail(409, "branch changed; refresh context before importing")
            existing = store.lookup(branch, source["id"], rev)
            if existing and room.work("withdrawal", source["id"]):
                fail(404, "source unavailable")
            if existing and (
                existing["kind"] != "Source" or existing.get("blob") != source["blob"]
            ):
                fail(409, "the computed source ID is already in use")
            if not selected and existing:
                return {
                    "state": "already_preserved",
                    "source": source_meta,
                    "sourceVersion": existing["version"],
                }
            if selected and not existing:
                fail(
                    409,
                    "have the owner accept the source before proposing its interpretations",
                )
            if selected:
                index = {i["id"]: i for i in candidates}
                if not set(selected) <= index.keys():
                    fail(
                        422,
                        "unknown import candidate; preview this exact byte sequence again",
                    )
                closure = set(selected)
                pending = list(selected)
                while pending:
                    for required in index[pending.pop()]["requires"]:
                        if required not in index:
                            fail(
                                422,
                                "the candidate's prerequisite is outside the preview",
                            )
                        if required not in closure:
                            closure.add(required)
                            pending.append(required)
                if closure != set(selected):
                    return {
                        "state": "prerequisites_required",
                        "required": sorted(closure - set(selected)),
                    }
                items = [i for i in candidates if i["id"] in closure]
                written_ids = [
                    op["record"]["id"] for item in items for op in item["ops"]
                ]
                if store.lookup_many(branch, written_ids, rev):
                    fail(
                        409,
                        "an import candidate already exists; edit that record through normal review",
                    )
                decoded = content.decode("utf-8-sig")
                for item in items:
                    item["reads"] = {
                        **manifest["reads"],
                        existing["id"]: existing["version"],
                        **{op["record"]["id"]: None for op in item["ops"]},
                    }
                    for op in item["ops"]:
                        rec = op["record"]
                        loc = rec["sourceLocator"]
                        start, end = loc.get("start"), loc.get("end")
                        if start is not None and end is not None:
                            exact = _anchor(existing, start, end, decoded[start:end])
                            if exact:
                                rec["anchors"] = [exact]
            else:
                items = [
                    {
                        "id": "preserve-original",
                        "title": "Preserve exact source bytes",
                        "reads": {**manifest["reads"], source["id"]: None},
                        "requires": [],
                        "ops": [{"op": "put", "record": source}],
                    }
                ]
            if sum(len(i["ops"]) for i in items) > grant["maxOperations"]:
                fail(422, "proposal operation limit; use a smaller reviewed batch")
            if not selected and store.stage_blob(content) != source["blob"]:
                fail(409, "source checksum changed during import")
            proposal = propose_fn(
                {
                    "branch": branch,
                    "baseRev": rev,
                    "key": "import:" + key,
                    "title": source["title"],
                    "items": items,
                    "context": body["contextReceipt"],
                },
                "agent:" + grant["id"],
            )
            return {
                "state": "proposed",
                "proposal": proposal["id"],
                "proposalVersion": proposal["digest"],
                "revision": rev,
                "headAdvanced": False,
                "source": source_meta,
                "items": [i["id"] for i in items],
                "warnings": result["warnings"],
            }

    def review(operation, grant, body):
        branch = grant["branch"]
        head = store.head(branch)
        offset, limit = _page(body)
        actor = "agent:" + grant["id"]
        if operation == "review-list":
            rows = [
                p
                for p in room.entries("proposal")
                if p["branch"] == branch and p["actor"] == actor
            ]
            return {
                "revision": head,
                **_slice(rows, offset, limit),
                "proposals": [
                    {
                        **{k: p[k] for k in ("id", "title", "digest", "baseRev")},
                        "itemCount": len(p["items"]),
                        "stale": p["baseRev"] != head,
                    }
                    for p in rows[offset : offset + limit]
                ],
            }
        proposal = room.work("proposal", _text(body, "id", 180))
        if not proposal or proposal["branch"] != branch or proposal["actor"] != actor:
            fail(404, "proposal unavailable")
        details = room.describe(proposal, store.state(branch, head), head)
        items = details["items"]
        mapping = {i["id"]: i for i in items}
        selected = set(_list(body, "selected", 100))
        if not selected <= mapping.keys():
            fail(422, "unknown selected item")
        needed, checking = selected.copy(), list(selected)
        while checking:
            for dep in mapping[checking.pop()].get("requires", []):
                if dep not in needed:
                    needed.add(dep)
                    checking.append(dep)
        ready = (
            bool(selected)
            and needed == selected
            and proposal["baseRev"] == head
            and all(
                mapping[i]["status"] == "proposed"
                and mapping[i].get("validation", {}).get("ready")
                and not mapping[i].get("changed")
                for i in selected
            )
        )
        return {
            "id": proposal["id"],
            "revision": head,
            "title": proposal["title"],
            "version": proposal["digest"],
            "baseRevision": proposal["baseRev"],
            "freshness": details["freshness"],
            **_slice(items, offset, limit),
            "selected": sorted(selected),
            "required": sorted(needed - selected),
            "canAccept": ready,
            "items": [
                {
                    **{
                        k: item[k]
                        for k in (
                            "id",
                            "title",
                            "status",
                            "requires",
                            "changed",
                            "reads",
                            "validation",
                        )
                        if k in item
                    },
                    "operations": [
                        {
                            "op": op["op"],
                            **(
                                _summary(op["record"])
                                if "record" in op
                                else {"id": op["id"]}
                            ),
                        }
                        for op in item["ops"]
                    ],
                }
                for item in items[offset : offset + limit]
            ],
        }

    def experiment_compare(grant, body):
        other = _text(body, "otherBranch", 180)
        branch = grant["branch"]
        if other not in grant.get("compareBranches", []) or other == branch:
            fail(403, "the counterpart branch was not explicitly granted")
        direction = body.get("direction", "into-grant")
        if direction not in ("into-grant", "from-grant"):
            fail(422, "invalid comparison direction")
        selected = _list(body, "selected", 100) if "selected" in body else None
        target, source = (
            (branch, other) if direction == "into-grant" else (other, branch)
        )
        baseline = _text(body, "baseline", 180) if "baseline" in body else None
        result = store.preview(target, source, selected, baseline)
        rows = result.pop("items")
        # Comparison replays branch history. Do not expose a historical
        # operation that the owner has withdrawn from external disclosure.
        withdrawn = {r["id"] for r in room.entries("withdrawal")}
        if withdrawn and any(
            (set(item.get("reads", {})) & withdrawn)
            or any(
                (
                    {op.get("id"), op.get("record", {}).get("id")}
                    | refs(op.get("record", {}))
                )
                & withdrawn
                for op in item["ops"]
            )
            for item in rows
        ):
            fail(403, "this comparison contains withdrawn material; review locally")
        offset, limit = _page(body)
        return {
            **result,
            **_slice(rows, offset, limit),
            "items": [
                {
                    **{
                        k: item[k]
                        for k in ("id", "title", "requires", "revision")
                        if k in item
                    },
                    "operations": [
                        {
                            "op": op["op"],
                            **(
                                _summary(op["record"])
                                if "record" in op
                                else {"id": op["id"]}
                            ),
                        }
                        for op in item["ops"]
                    ],
                }
                for item in rows[offset : offset + limit]
            ],
        }

    routes = {
        route: (action, fields)
        for action, route, _, fields, _ in WORKFLOW_TOOLS.values()
    }

    @tracked
    def workflow(request: Request, body: dict):
        operation = request.url.path.rsplit("/", 1)[-1]
        action, fields = routes[operation]
        grant = agent_scope(request, action, body)
        if set(body) - fields.keys():
            fail(422, "unknown workflow argument")
        if action != "read" and grant["view"] != "author":
            fail(403, "this workflow requires an author grant")
        if action == "read":
            result = read_workflow(operation, grant, body)
            if (
                grant["view"] != "author"
                and operation != "capabilities"
                and snapshot(grant)[1] != result["revision"]
            ):
                fail(409, "the disclosed view changed; retrieve it again")
        elif action == "import":
            result = source_import(request, operation, grant, body)
        elif action == "review":
            if operation == "source-excerpt":
                result = source_excerpt(grant, body)
            elif operation == "source-coverage":
                result = source_coverage(grant, body)
            elif operation == "check":
                result = world_check(grant, body)
            else:
                result = review(operation, grant, body)
        elif action == "compare":
            result = experiment_compare(grant, body)
        else:
            audience = _text(body, "audience", 30)
            if audience not in _AUDIENCES:
                fail(422, "choose a non-author audience")
            at = integer(body, "at", 1, 0, 1_000_000)
            track = _text(body, "track", 180) if "track" in body else None
            data, revision = room.records(grant["branch"], None, audience, at, track)
            result = {"audience": audience, "revision": revision, **catalog(data, body)}
            if room.records(grant["branch"], None, audience, at, track)[1] != revision:
                fail(409, "the disclosed view changed; retrieve it again")
        grants.authorize(
            request.headers.get("authorization", ""), action, consume=False
        )
        return result

    for route in routes:
        app.add_api_route(
            "/v1/agent/" + route, workflow, methods=["POST"], name="agent_" + route
        )
