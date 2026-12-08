"""Reviewable ontology migrations and identity changes over ordinary versioned records."""

from copy import deepcopy
from .domain import canonical, fail, stripped, type_matches, validate_items
from .application import stable
from .timeviews import overlap


def type_ids(value):
    return [value] if isinstance(value, str) else value or []


def schema_issues(record, state):
    issues = []

    def problem(field, reason):
        issues.append({"id": record["id"], "field": field, "reason": reason})

    for tid in record.get("types", []):
        definition = state.get(tid, {})
        for field, spec in definition.get("fields", {}).items():
            if field not in record:
                if spec.get("required"):
                    problem(field, "A required property is missing.")
            elif not type_matches(record[field], spec.get("type", "any")):
                problem(field, "The stored value has a different type.")
            elif spec.get("unit") and (
                not isinstance(record[field], dict) or record[field].get("unit") != spec["unit"]
            ):
                problem(field, "Review the value and explicitly convert its unit.")
    if record.get("kind") not in {"Claim", "Relationship"} or record.get("editorial") in {
        "rejected",
        "superseded",
    }:
        return issues
    p = state.get(record.get("predicate"), {})
    if p.get("kind") != "PredicateDef":
        return issues
    value = record.get("value")
    if "value" in record and not type_matches(value, p.get("valueType", "any")):
        problem("value", "Value does not fit the predicate's value type.")
    if (
        p.get("unit")
        and "value" in record
        and (not isinstance(value, dict) or value.get("unit") != p["unit"])
    ):
        problem("value", "The predicate requires its declared unit.")
    for name, rid in (
        ("domain", record.get("subject")),
        ("range", value.get("ref") if isinstance(value, dict) else None),
    ):
        expected = type_ids(p.get(name))
        if expected and rid and not set(expected).intersection(state.get(rid, {}).get("types", [])):
            problem(
                "subject" if name == "domain" else "value",
                "The referenced entity has none of the declared " + name + " types.",
            )
    return issues


def multiplicity_issues(state, identity):
    definition = state.get(identity, {})
    if definition.get("kind") != "PredicateDef" or definition.get("cardinality") != "one":
        return []
    seen = {}
    issues = []
    for r in state.values():
        if (
            r.get("predicate") != identity
            or r.get("editorial", "accepted") != "accepted"
            or r.get("kind") not in {"Claim", "Relationship"}
        ):
            continue
        key = (r.get("subject"), r.get("holder"), r.get("continuity"), r.get("mode", "world"))
        for earlier in seen.get(key, []):
            if (
                r.get("value") != earlier.get("value")
                and overlap(r.get("valid", {}), earlier.get("valid", {})) is True
            ):
                issues.append(
                    {
                        "id": r["id"],
                        "field": "value",
                        "other": earlier["id"],
                        "reason": "Two accepted values overlap in this scope. Supersede one or correct their validity.",
                    }
                )
        seen.setdefault(key, []).append(r)
    return issues


def migrate(store, body, commit=False):
    head = body.expectedHead
    state = store.state(body.branch, head)
    definition = deepcopy(body.definition)
    tid = definition.get("id")
    if not isinstance(tid, str) or definition.get("kind") not in {"TypeDef", "PredicateDef"}:
        fail("BAD_SCHEMA", "Select a named type or predicate definition.")
    usage = [r for r in state.values() if tid in r.get("types", []) or r.get("predicate") == tid]
    allowed = {r["id"] for r in usage}
    edits = {}
    for fix in body.migrations:
        rid = fix.id
        if rid not in allowed or rid in edits or {"id", "kind", "version"} & fix.patch.keys():
            fail("BAD_MIGRATION", "Each patch must address one use of this definition.")
        changed = {**stripped(state[rid]), **fix.patch}
        edits[rid] = changed
    items = [
        {
            "id": "migration",
            "ops": [{"op": "put", "record": r} for r in [definition, *edits.values()]],
        }
    ]
    issues = []
    from .storage import DomainError

    try:
        validate_items(state, items)
    except DomainError as exc:
        issues.extend(exc.details.get("issues", []) if exc.details else [])
        if not issues:
            issues.append({"id": tid, "field": "definition", "reason": str(exc)})
    if not commit:
        if store.head(body.branch) != head:
            fail("STALE_HEAD", "Review the current definition.", 409)
        used = [
            {"id": r["id"], "title": r.get("title", ""), "version": r["version"]} for r in usage
        ]
        return {
            "revision": head,
            "ready": not issues,
            "uses": used,
            "affected": used,
            "issues": issues,
        }
    if issues:
        raise DomainError(
            "MIGRATION_REQUIRED", "Review every incompatible use.", 422, {"issues": issues}
        )
    audit = {
        "id": stable(tid, body.key, "migration"),
        "kind": "SchemaMigration",
        "title": "Migrate " + definition.get("title", tid),
        "visibility": "author",
        "refs": [tid],
        "basis": head,
        "previousDefinition": state.get(tid, {}).get("version"),
        "conversion": canonical([{"id": r.id, "patch": r.patch} for r in body.migrations]),
        "affectedCount": len(usage),
    }
    items[0]["ops"].append({"op": "put", "record": audit})
    return store.commit(body.branch, head, items, "owner", body.key, audit["title"])


def merge_identity(store, body, commit=False):
    state = store.state(body.branch, body.expectedHead)
    source, target = state.get(body.source, {}), state.get(body.target, {})
    if body.source == body.target or any(
        r.get("kind") != "Entity" or r.get("redirectTo") for r in (source, target)
    ):
        fail("BAD_MERGE", "Select two distinct active entities.")
    affected = []

    def rewrite(value):
        if isinstance(value, list):
            return [rewrite(v) for v in value]
        if isinstance(value, dict):
            return {
                k: (body.target if k == "ref" and v == body.source else rewrite(v))
                for k, v in value.items()
            }
        return value

    for r in state.values():
        if r["id"] in {body.source, body.target} or r["kind"] in {
            "Decision",
            "SchemaMigration",
            "IdentityMerge",
        }:
            continue
        changed = stripped(r)
        for field in (
            "subject",
            "holder",
            "binds",
            "represents",
            "operatorId",
            "targetId",
            "redirectTo",
        ):
            if changed.get(field) == body.source:
                changed[field] = body.target
        for field in ("refs", "members"):
            if body.source in changed.get(field, []):
                changed[field] = list(
                    dict.fromkeys(body.target if x == body.source else x for x in changed[field])
                )
        for field in ("value", "roles", "participants", "inputs", "outputs"):
            if field in changed:
                changed[field] = rewrite(changed[field])
        if changed.get("kind") == "Scene":
            for mark in changed.get("marks", []):
                if mark.get("bind") == body.source:
                    mark["bind"] = body.target
        if changed != stripped(r):
            affected.append(changed)
    if not commit:
        if store.head(body.branch) != body.expectedHead:
            fail("STALE_HEAD", "The branch changed.", 409)
        return {
            "source": body.source,
            "target": body.target,
            "revision": body.expectedHead,
            "affected": [{"id": r["id"], "title": r.get("title", "")} for r in affected],
        }
    receipt = {
        "id": stable(body.source, body.key, "identity"),
        "kind": "IdentityMerge",
        "title": "Merge entity identities",
        "visibility": "author",
        "refs": [body.source, body.target],
        "basis": body.expectedHead,
        "affected": [r["id"] for r in affected],
    }
    for r in affected:
        # Preserve the original contributor's disclosure policy across ref rewrites.
        r.setdefault("identitySources", []).append(
            {"id": body.source, "version": source["version"]}
        )
    redirect = {**stripped(source), "redirectTo": body.target}
    return store.commit(
        body.branch,
        body.expectedHead,
        [
            {
                "id": "identity",
                "ops": [{"op": "put", "record": r} for r in [redirect, *affected, receipt]],
            }
        ],
        "owner",
        body.key,
        "Review and merge " + source.get("title", body.source),
    )
