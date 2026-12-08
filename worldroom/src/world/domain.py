"""Shared validation and scoped semantics for edits from every transport."""

from __future__ import annotations

import hashlib
import json
import re
from decimal import Decimal, InvalidOperation
from copy import deepcopy


def fail(code, message, status=422):
    from .storage import DomainError

    raise DomainError(code, message, status)


def canonical(value):
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def fingerprint(record):
    """Same assertion, holder, scope and evidence lineage share a decision."""
    fields = (
        "kind",
        "subject",
        "predicate",
        "value",
        "mode",
        "holder",
        "continuity",
        "valid",
        "refs",
        "anchors",
        "polarity",
    )
    key = {k: record[k] for k in fields if k in record}
    for k in ("refs", "anchors"):
        if isinstance(key.get(k), list):
            key[k] = sorted(key[k], key=canonical)
    if "predicate" not in record:
        key.update(title=record.get("title"), text=record.get("text"))
    return hashlib.sha256(canonical(key).encode()).hexdigest()


def refs(record):
    result = set(record.get("refs", []))
    for field in (
        "subject",
        "holder",
        "parentFrame",
        "frame",
        "binds",
        "represents",
        "ruleId",
        "practiceId",
        "operatorId",
        "specId",
        "targetId",
        "typeId",
        "redirectTo",
        "selectedOption",
        "questionId",
    ):
        if isinstance(record.get(field), str):
            result.add(record[field])
    value = record.get("value")
    if isinstance(value, dict) and isinstance(value.get("ref"), str):
        result.add(value["ref"])
    result.update(record.get("types", []))
    if record.get("kind") == "Scene":
        if isinstance(record.get("source"), str):
            result.add(record["source"])
        for mark in record.get("marks", []):
            if isinstance(mark, dict):
                result.update(
                    mark[f] for f in ("bind", "asset") if isinstance(mark.get(f), str) and mark[f]
                )
    for pin in record.get("identitySources", []):
        if isinstance(pin, dict) and isinstance(pin.get("id"), str):
            result.add(pin["id"])
    for k in ("domain", "range"):
        if record.get("kind") == "PredicateDef" and k in record:
            v = record[k]
            result.update([v] if isinstance(v, str) else v)
    if record.get("kind") == "Register":
        result.update(record.get("members", []))
    for inp in record.get("inputs", []) if isinstance(record.get("inputs"), list) else []:
        if isinstance(inp, dict) and isinstance(inp.get("id"), str):
            result.add(inp["id"])
        if isinstance(inp, str) and "@" in inp:
            result.add(inp.split("@", 1)[0])
    if record.get("kind") == "Rule" and isinstance(record.get("check"), dict):
        result.update(
            record["check"][k]
            for k in ("register", "typeId", "practiceId")
            if isinstance(record["check"].get(k), str)
        )

    def typed(v):
        if isinstance(v, dict):
            if isinstance(v.get("ref"), str):
                result.add(v["ref"])
            for entry in v.values():
                typed(entry)
        if isinstance(v, list):
            for entry in v:
                typed(entry)

    for k in ("roles", "participants", "value", "inputs", "outputs"):
        if k in record:
            typed(record[k])
    return result


def reveal_at(record, track=None):
    reveal = record.get("reveal", 0)
    if isinstance(reveal, dict):
        if "track" in reveal and not isinstance(reveal["track"], str):
            fail("BAD_REVEAL", "The reveal track must be named.")
        tracks = reveal.get("tracks")
        if tracks is not None:
            if (
                not isinstance(tracks, dict)
                or not tracks
                or not all(
                    isinstance(k, str) and k and type(v) is int and v >= 0
                    for k, v in tracks.items()
                )
            ):
                fail("BAD_REVEAL", "Use named reveal tracks with nonnegative positions.")
            if track is not None and track not in tracks:
                return float("inf")
            return tracks[track] if track is not None else min(tracks.values())
        if track is not None and reveal.get("track") not in {None, "", track}:
            return float("inf")
        reveal = reveal.get("from", 0)
    if type(reveal) is not int or reveal < 0:
        fail("BAD_REVEAL", "Reveal order must be a nonnegative integer.")
    return reveal


def validate_items(state, items):
    if not isinstance(items, list) or not 1 <= len(items) <= 1000:
        fail("BAD_ITEMS", "Supply between one and 1,000 review items.")
    next_state = dict(state)
    changed = set()
    item_ids = set()
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
            fail("BAD_ITEM", "Each change needs an item ID.")
        if item["id"] in item_ids:
            fail("BAD_ITEM", "Two items have the same ID.")
        item_ids.add(item["id"])
        if not isinstance(item.get("requires", []), list) or not all(
            isinstance(dep, str) for dep in item.get("requires", [])
        ):
            fail("BAD_ITEM", "Prerequisites must be item IDs.")
        if not isinstance(item.get("ops"), list) or not item["ops"]:
            fail("BAD_OP", "Each change must contain operations.")
        for op in item["ops"]:
            if not isinstance(op, dict):
                fail("BAD_OP", "Invalid operation.")
            if op.get("op") == "delete":
                rid = op.get("id")
                if not isinstance(rid, str) or rid not in next_state:
                    fail("MISSING", "The object to retire is missing.")
                next_state.pop(rid)
                changed.add(rid)
                continue
            r = op.get("record")
            if op.get("op") != "put" or not isinstance(r, dict):
                fail("BAD_OP", "Use a put or delete operation.")
            rid = r.get("id")
            if not isinstance(rid, str) or not re.fullmatch(r"[\w.:-]{1,160}", rid):
                fail("BAD_ID", "Object IDs must be short identifiers.")
            if not isinstance(r.get("kind"), str) or not 1 <= len(r["kind"]) <= 100:
                fail("BAD_KIND", "Supply an object kind.")
            if rid in state and r["kind"] != state[rid]["kind"]:
                fail(
                    "KIND_CHANGED",
                    "An object's kind is immutable. Use a project type to reclassify it.",
                )
            if not all(
                isinstance(r.get(k, ""), str)
                for k in ("title", "text", "publicTitle", "publicText")
            ):
                fail("BAD_TEXT", "Title and text must be strings.")
            if not isinstance(r.get("visibility", "author"), str) or r.get(
                "visibility", "author"
            ) not in {"author", "public"}:
                fail("BAD_VISIBILITY", "Choose author or public visibility.")
            if "audiences" in r and (
                not isinstance(r["audiences"], list)
                or not all(
                    isinstance(v, str)
                    and v in {"player", "reader", "gm", "developer", "collaborator"}
                    for v in r["audiences"]
                )
            ):
                fail("BAD_AUDIENCE", "Choose supported disclosure audiences.")
            if r["kind"] == "Scene" and ("layers" in r or "marks" in r):
                for field in ("layers", "marks"):
                    members = r.get(field, [])
                    if (
                        not isinstance(members, list)
                        or any(
                            not isinstance(m, dict)
                            or not isinstance(m.get("id"), str)
                            or not m["id"]
                            for m in members
                        )
                        or len({m["id"] for m in members}) != len(members)
                    ):
                        fail("BAD_SCENE", "Each drawing layer and mark requires a unique ID.")
                layers = {m["id"] for m in r.get("layers", [])}
                if any(
                    not isinstance(m.get("layer"), str) or m["layer"] not in layers
                    for m in r.get("marks", [])
                ):
                    fail("BAD_SCENE", "Choose an existing layer for every mark.")
            if not isinstance(r.get("editorial", "accepted"), str) or r.get(
                "editorial", "accepted"
            ) not in {"proposed", "accepted", "rejected", "superseded"}:
                fail("BAD_STATUS", "Invalid editorial status.")
            for field in ("refs", "types", "aliases", "publicAliases"):
                if not isinstance(r.get(field, []), list) or not all(
                    isinstance(v, str) for v in r.get(field, [])
                ):
                    fail("BAD_REFERENCE", f"{field} must be a list of strings.")
            if "localizedAliases" in r and (
                not isinstance(r["localizedAliases"], list)
                or not all(
                    isinstance(a, dict)
                    and isinstance(a.get("text"), str)
                    and isinstance(a.get("language"), str)
                    for a in r["localizedAliases"]
                )
            ):
                fail("BAD_ALIAS", "A localized alias needs its text and language tag.")
            if r["kind"] == "Register" and (
                not isinstance(r.get("members", []), list)
                or not all(isinstance(m, str) for m in r.get("members", []))
            ):
                fail("BAD_REGISTER", "Register members must be a list of IDs.")
            if (
                r["kind"] == "Asset"
                and r.get("approvedRendition")
                and (
                    "approvedBlob" in r
                    or (rid in state and r.get("blob") != state[rid].get("blob"))
                )
                and r.get("approvedBlob") != r.get("blob")
            ):
                fail(
                    "RENDITION_REVIEW",
                    "Review the replacement bytes before publishing this rendition.",
                )
            if r["kind"] == "PredicateDef":
                for field in ("domain", "range"):
                    if field in r and not (
                        isinstance(r[field], str)
                        or isinstance(r[field], list)
                        and all(isinstance(t, str) for t in r[field])
                    ):
                        fail("BAD_SCHEMA", "Predicate domain and range require type IDs.")
                if r.get("cardinality", "many") not in ("one", "many"):
                    fail("BAD_SCHEMA", "Choose one or many values per scope.")
            for field in (
                "mode",
                "holder",
                "subject",
                "predicate",
                "continuity",
                "operatorId",
                "frame",
                "parentFrame",
                "binds",
                "targetId",
                "selectedOption",
                "questionId",
                "redirectTo",
            ):
                if field in r and not isinstance(r[field], str):
                    fail("BAD_FIELD", f"{field} must be a string.")
            if r.get("mode") in {
                "belief",
                "testimony",
                "rumour",
                "propaganda",
                "knowledge",
            } and not r.get("holder"):
                fail("HOLDER_REQUIRED", "An attributed account needs its holder.")
            if r["kind"] == "TypeDef":
                fields = r.get("fields", {})
                if not isinstance(fields, dict) or not all(
                    isinstance(s, dict)
                    and isinstance(s.get("type", "any"), str)
                    and s.get("type", "any") in _TYPES
                    for s in fields.values()
                ):
                    fail("BAD_SCHEMA", "Invalid field definitions.")
            if r["kind"] == "PredicateDef" and (
                not isinstance(r.get("valueType", "any"), str)
                or r.get("valueType", "any") not in _TYPES
            ):
                fail("BAD_SCHEMA", "Unknown predicate value type.")
            if r["kind"] == "Rule":
                spec = r.get("check", {})
                if not isinstance(spec, dict) or not all(
                    isinstance(spec[f], str)
                    for f in ("kind", "op", "field", "register", "operatorField", "typeId")
                    if f in spec
                ):
                    fail("BAD_RULE", "Invalid rule descriptor.")
            if "anchors" in r and (
                not isinstance(r["anchors"], list)
                or not all(isinstance(a, dict) for a in r["anchors"])
            ):
                fail("BAD_ANCHOR", "Invalid evidence anchors.")
            if "valid" in r and not isinstance(r["valid"], dict):
                fail("BAD_TIME", "Validity needs a time expression.")
            if "when" in r and (
                not isinstance(r["when"], dict)
                or any(
                    k in r["when"] and not isinstance(r["when"][k], str)
                    for k in ("calendar", "event", "kind", "relation", "sourceText", "precision")
                )
            ):
                fail("BAD_TIME", "Event time needs a calendar-local or relative expression.")
            reveal_at(r)
            if len(canonical(r).encode()) > 1_000_000:
                fail("RECORD_LIMIT", "Split this record into smaller blocks.")
            next_state[rid] = r
            changed.add(rid)
    retired = {rid for rid in changed if rid not in next_state}
    definitions = {
        rid
        for rid in changed
        if rid in next_state and next_state[rid]["kind"] in {"TypeDef", "PredicateDef"}
    }
    affected = {rid for rid in changed if rid in next_state}
    type_changes = {
        rid
        for rid in changed
        if rid in state
        and rid in next_state
        and state[rid].get("types", []) != next_state[rid].get("types", [])
    }
    if retired or definitions or type_changes:
        for rid, r in next_state.items():
            if (
                retired.intersection(refs(r))
                or definitions.intersection(r.get("types", []))
                or r.get("predicate") in definitions
                or r.get("predicate") in retired
                or bool(type_changes.intersection(refs(r)))
            ):
                affected.add(rid)
    from .ontology import schema_issues, multiplicity_issues, type_ids

    issues = []
    for rid in affected:
        r = next_state[rid]
        missing = {rid for rid in refs(r) if rid not in next_state}
        if missing:
            fail("PREREQUISITE", f"{r['id']} needs {', '.join(sorted(missing))}.")
        if "selectedOption" in r and next_state[r["selectedOption"]]["kind"] != "Option":
            fail("BAD_OPTION", "A selected answer must identify a recorded option.")
        if r.get("predicate") in retired:
            fail("PREREQUISITE", "Migrate current uses before retiring their definition.")
        if r["kind"] == "Frame" and "parentFrame" in r:
            visited = {rid}
            other = r
            hierarchical = False
            while other.get("parentFrame"):
                hierarchical |= (
                    other.get("hierarchical") is True or other.get("hierarchy") == "tree"
                )
                pointer = other["parentFrame"]
                if pointer in visited:
                    if hierarchical:
                        fail("FRAME_CYCLE", "A declared frame hierarchy cannot contain a cycle.")
                    break
                visited.add(pointer)
                other = next_state.get(pointer, {})
                if other.get("kind") != "Frame":
                    fail("BAD_FRAME", "Parent frames must identify a map frame.")
        if r.get("redirectTo"):
            visited = {rid}
            other = r
            while other.get("redirectTo"):
                nxt = other["redirectTo"]
                if nxt in visited or next_state.get(nxt, {}).get("kind") != "Entity":
                    fail(
                        "BAD_REDIRECT",
                        "Entity redirects require a reachable entity and cannot cycle.",
                    )
                visited.add(nxt)
                other = next_state[nxt]
        if r.get("kind") == "PredicateDef" and any(
            next_state.get(t, {}).get("kind") != "TypeDef"
            for t in type_ids(r.get("domain")) + type_ids(r.get("range"))
        ):
            fail("BAD_SCHEMA", "Domain and range must identify project type definitions.")
        for tid in r.get("types", []):
            schema = next_state[tid]
            if schema["kind"] != "TypeDef":
                fail("TYPE_REQUIRED", f"{tid} is not a type definition.")
        issues.extend(schema_issues(r, next_state))
    for tid in definitions:
        if state.get(tid, {}).get("cardinality") != "one":
            issues.extend(multiplicity_issues(next_state, tid))
    if issues:
        from .storage import DomainError

        raise DomainError(
            "MIGRATION_REQUIRED", "Review incompatible schema uses.", 422, {"issues": issues}
        )
    required = {
        r["id"]
        for r in next_state.values()
        if r["kind"] == "Rule" and r.get("enforcement") == "required"
    }
    if required:
        from .analysis import checks

        violations = [
            r
            for r in checks(next_state, "candidate")["results"]
            if r["rule"] in required and r["status"] == "fail"
        ]
        if violations:
            from .storage import DomainError

            raise DomainError(
                "CONSTRAINT", "A declared required rule failed.", 422, {"findings": violations}
            )


_TYPES = {
    "any",
    "text",
    "localizedText",
    "term",
    "date",
    "interval",
    "boolean",
    "number",
    "reference",
    "list",
    "quantity",
    "object",
}


def type_matches(value, kind):
    if kind == "quantity":
        if (
            not isinstance(value, dict)
            or not isinstance(value.get("unit"), str)
            or not value["unit"]
        ):
            return False
        try:
            return Decimal(str(value.get("amount"))).is_finite()
        except InvalidOperation:
            return False
    return {
        "any": True,
        "text": isinstance(value, str),
        "boolean": type(value) is bool,
        "number": type(value) in {int, float},
        "reference": isinstance(value, dict) and isinstance(value.get("ref"), str),
        "list": isinstance(value, list),
        "localizedText": isinstance(value, dict)
        and isinstance(value.get("text"), str)
        and isinstance(value.get("language"), str),
        "term": isinstance(value, dict) and isinstance(value.get("term"), str),
        "date": isinstance(value, dict)
        and value.get("kind") in ("point", "relative", "unknown", "unspecified"),
        "interval": isinstance(value, dict) and value.get("kind") == "interval",
        "object": isinstance(value, dict),
    }.get(kind, False)


def stripped(record):
    return {k: deepcopy(v) for k, v in record.items() if k != "version"}
