"""Audience materialization, evidence retrieval and independently readable publications."""

from __future__ import annotations

from collections import defaultdict, deque
import hashlib
import hmac
import html
import re
from copy import deepcopy

from .domain import canonical, fail, refs, reveal_at


def handle(secret, value):
    return hmac.new(secret, value.encode(), hashlib.sha256).hexdigest()[:32]


def object_handle(secret, view, identity):
    prefix = "object/" if view == "player" else view + "/object/"
    return handle(secret, prefix + identity)


def public_value(value, mapped):
    if type(value) in {str, int, float, bool} or value is None:
        return value
    if isinstance(value, list):
        return [public_value(item, mapped) for item in value]
    if not isinstance(value, dict):
        return None
    if isinstance(value.get("ref"), str):
        return {"ref": mapped[value["ref"]]} if value["ref"] in mapped else None
    if isinstance(value.get("unit"), str) and type(value.get("amount")) in {str, int, float}:
        return {"unit": mapped.get(value["unit"], value["unit"]), "amount": value["amount"]}
    if isinstance(value.get("language"), str) and isinstance(value.get("text"), str):
        return {k: value[k] for k in ("language", "text")}
    if isinstance(value.get("term"), str):
        return {"term": value["term"]}
    if "kind" in value:
        visible = {
            k: v
            for k, v in value.items()
            if k
            in {
                "kind",
                "precision",
                "relation",
                "sourceText",
                "start",
                "end",
                "ordinal",
                "includeStart",
                "includeEnd",
            }
            and type(v) in {str, int, float, bool}
        }
        for field in ("calendar", "event"):
            if isinstance(value.get(field), str) and value[field] in mapped:
                visible[field] = mapped[value[field]]
        return visible
    return None


def project(
    state, current, view, reveal, secret, withdrawn=(), reveal_track=None, media_digest=None
):
    if view == "author":
        return {rid: deepcopy(record) for rid, record in state.items()}
    if view not in {"player", "reader", "developer", "collaborator", "gm"} or reveal < 0:
        fail("BAD_VIEW", "Unknown audience or reveal point.")
    track = reveal_track or {"player": "players", "reader": "readers"}.get(view, view)
    internal = {
        "Decision",
        "Rule",
        "Run",
        "ScenarioRun",
        "TraitObservation",
        "Proposal",
        "Grant",
        "Research",
        "Question",
        "Intent",
        "Finding",
        "Extension",
        "Exception",
        "SchemaMigration",
        "IdentityMerge",
        "ProjectInfo",
        "Scene",
    }
    allowed = {
        rid
        for rid, r in state.items()
        if rid in current
        and rid not in withdrawn
        and r["kind"] not in internal
        and r.get("visibility") == "public"
        and current[rid].get("visibility") == "public"
        and all(
            "audiences" not in entry or view in entry["audiences"] for entry in (r, current[rid])
        )
        and (
            view != "developer"
            or r["kind"] != "Asset"
            or (r.get("redistributable") is True and current[rid].get("redistributable") is True)
        )
        and r.get("editorial", "accepted") == "accepted"
        and current[rid].get("editorial", "accepted") == "accepted"
        and max(reveal_at(r, track), reveal_at(current[rid], track)) <= reveal
        and (
            r["kind"] != "Asset"
            or r.get("approvedRendition") is True
            and current[rid].get("approvedRendition") is True
            and all(
                a.get("approvedBlob", a.get("blob")) == a.get("blob") for a in (r, current[rid])
            )
        )
    }
    if state is not current:
        current_visible = project(
            current, current, view, reveal, secret, withdrawn, track, media_digest
        )
        allowed = {rid for rid in allowed if object_handle(secret, view, rid) in current_visible}
    renditions = {}
    if media_digest:
        from .storage import DomainError

        for rid in tuple(allowed):
            r = state[rid]
            if r["kind"] == "Asset":
                try:
                    if not r.get("blob"):
                        allowed.remove(rid)
                    else:
                        renditions[rid] = media_digest(r["blob"])
                except DomainError:
                    allowed.remove(rid)
    # A relationship, quote or image backed by private material needs its own
    # explicitly reviewed independent publication text before it can cross scopes.
    dependents = defaultdict(list)
    blocked = deque()
    for rid in allowed:
        r = state[rid]
        if r.get("approvedExtract") is True and isinstance(r.get("publicText"), str):
            continue
        basis = refs(r) | {
            a["sourceId"] for a in r.get("anchors", []) if isinstance(a, dict) and "sourceId" in a
        }
        basis.update(
            p["id"]
            for p in (r["inputs"] if isinstance(r.get("inputs"), list) else [])
            if isinstance(p, dict) and isinstance(p.get("id"), str)
        )
        if r["kind"] == "Event":
            basis.update(
                x
                for x in (r.get("when", {}).get("calendar"), r.get("when", {}).get("event"))
                if x in state
            )
        if r.get("predicate") in state:
            basis.add(r["predicate"])
        pending = [r.get("value"), r.get("valid")]
        if isinstance(r.get("continuity"), str) and r["continuity"] in state:
            basis.add(r["continuity"])
        while pending:
            value = pending.pop()
            if isinstance(value, list):
                pending.extend(value)
            if isinstance(value, dict):
                basis.update(
                    value[k]
                    for k in ("calendar", "event", "unit")
                    if isinstance(value.get(k), str) and value[k] in state
                )
                pending.extend(value.values())
        if any(dependency not in allowed for dependency in basis):
            blocked.append(rid)
        for dependency in basis:
            dependents[dependency].append(rid)
    while blocked:
        rid = blocked.popleft()
        if rid in allowed:
            allowed.remove(rid)
            blocked.extend(dependents[rid])
    mapped = {rid: object_handle(secret, view, rid) for rid in allowed}
    out = {}
    for rid in sorted(allowed):
        r = state[rid]
        obj = {
            "id": mapped[rid],
            "kind": r["kind"],
            "title": r.get("publicTitle", r.get("title", "")),
            "text": r.get("publicText", r.get("text", "")),
            "visibility": "public",
            "reveal": reveal_at(r, track),
            "refs": sorted(mapped[x] for x in refs(r) if x in mapped),
        }
        if r.get("publicAliases"):
            current_names = set(current[rid].get("publicAliases", []))
            names = [a for a in r["publicAliases"] if a in current_names]
            if names:
                obj["aliases"] = names
        for field in ("mode", "editorial"):
            if field in r:
                obj[field] = r[field]
        for field in (
            "subject",
            "holder",
            "binds",
            "frame",
            "parentFrame",
            "represents",
            "targetId",
            "redirectTo",
            "continuity",
        ):
            if r.get(field) in mapped:
                obj[field] = mapped[r[field]]
        if r["kind"] in {"Claim", "Relationship"} and not r.get("approvedExtract"):
            if "predicate" in r and (r["predicate"] in mapped or r["predicate"] not in state):
                obj["predicate"] = mapped.get(r["predicate"], r["predicate"])
            for field in ("value", "valid", "polarity"):
                if field in r:
                    value = public_value(r[field], mapped)
                    if value is not None:
                        obj[field] = value
        if r["kind"] == "Frame" and r.get("space") in {
            "schematic",
            "qualitative",
            "underground",
            "planar",
            "network",
            "orbital",
        }:
            obj["space"] = r["space"]
        if r["kind"] in {"Route", "SpatialFeature"} and not r.get("approvedExtract"):
            points = r.get("points", [])
            if isinstance(points, list) and all(
                isinstance(p, list) and len(p) == 2 and all(type(n) in {int, float} for n in p)
                for p in points
            ):
                obj["points"] = points
            for name, options in (
                ("shape", ("route", "boundary", "connection")),
                ("precision", ("approximate", "exact", "schematic")),
                ("units", ("scene",)),
            ):
                if r.get(name) in options:
                    obj[name] = r[name]
        if r["kind"] == "SceneElement" and isinstance(r.get("layout"), dict):
            obj["layout"] = {
                k: v for k, v in r["layout"].items() if k in {"x", "y"} and type(v) in {int, float}
            }
        if (
            r["kind"] == "Event"
            and isinstance(r.get("when"), dict)
            and not r.get("approvedExtract")
        ):
            expr = r["when"]
            visible = {
                k: expr[k]
                for k in ("kind", "precision", "relation", "sourceText", "start", "end", "ordinal")
                if k in expr and isinstance(expr[k], (int, float, str))
            }
            for field in ("calendar", "event"):
                if expr.get(field) in mapped:
                    visible[field] = mapped[expr[field]]
            obj["when"] = visible
        if r["kind"] == "Asset" and r.get("approvedRendition"):
            obj["assetHandle"] = mapped[rid]
            if rid in renditions:
                obj["renditionVersion"] = handle(secret, view + "/pixels/" + renditions[rid])
        if view == "developer" and r.get("releaseId"):
            obj["releaseId"] = r["releaseId"]
        if r["kind"] == "Adaptation":
            obj["profile"] = r.get("profile", "world")
            obj["appliesToSource"] = r.get("sourceVersion") is not None and r[
                "sourceVersion"
            ] == state.get(r.get("targetId"), {}).get("version")
            if view == "developer" and isinstance(r.get("mechanics"), dict):
                obj["mechanics"] = r["mechanics"]
        obj["version"] = handle(secret, canonical(obj))
        out[obj["id"]] = obj
    return out


def view_revision(records, secret):
    return handle(secret, canonical(sorted((r["id"], r["version"]) for r in records.values())))


def section(r):
    if r.get("editorial") in {"rejected", "superseded"}:
        return "decisionHistory"
    if r["kind"] in {"Decision", "IdentityMerge", "SchemaMigration"}:
        return "decisionHistory"
    if r.get("editorial") == "proposed":
        return "possibilities"
    if r["kind"] == "Question":
        return "questions"
    if r["kind"] == "Intent" or r.get("mode") in {
        "analogy",
        "preference",
        "intention",
        "intent",
        "constraint",
    }:
        return "authorIntent"
    if r["kind"] in {
        "Source",
        "Document",
        "Block",
        "Turn",
        "Option",
        "Translation",
        "Research",
        "Extract",
        "Derivation",
        "Asset",
        "Scene",
        "TraitObservation",
    }:
        return "sources"
    if r["kind"] in {"ScenarioModel", "ScenarioRun", "Finding", "Run"}:
        return "investigations"
    if r["kind"] in {"TypeDef", "PredicateDef", "Extension"}:
        return "definitions"
    if r.get("mode") in {"belief", "testimony", "rumour", "propaganda", "knowledge"}:
        return "accounts"
    if r.get("mode") in {"hypothesis", "possibility"}:
        return "possibilities"
    return "established"


def packet(records, revision, branch, task, focus=None, limit=30, budget=18000, history=False):
    words = set(re.findall(r"\w{3,}", task.casefold()))
    focus = [focus] if isinstance(focus, str) else (focus or [])
    direct = set(focus) & records.keys()
    pool = {rid: r for rid, r in records.items() if history or section(r) != "decisionHistory"}

    def score(r):
        label = " ".join(
            [
                r.get("title", ""),
                *r.get("aliases", []),
                *(a["text"] for a in r.get("localizedAliases", [])),
            ]
        ).casefold()
        body = r.get("text", "").casefold()
        return (
            sum(4 * (w in label) + (w in body) for w in words)
            + 100 * (r["id"] in direct)
            + 10 * bool(refs(r) & direct)
        )

    ordered = sorted(pool.values(), key=lambda r: (-score(r), r.get("title", ""), r["id"]))
    roots = direct | {r["id"] for r in ordered[:5] if score(r) > 0}
    linked = set().union(
        *(
            refs(pool[rid])
            | {a.get("sourceId") for a in pool[rid].get("anchors", []) if isinstance(a, dict)}
            for rid in roots
            if rid in pool
        )
    )
    linked.update(rid for rid, r in pool.items() if refs(r) & roots)
    mandatory = {r["id"] for r in pool.values() if r.get("mandatory") or r["id"] in direct}
    ordered.sort(
        key=lambda r: (
            r["id"] not in mandatory,
            r["id"] not in roots,
            r["id"] not in linked,
            -score(r),
        )
    )
    output = []
    total = 0
    for record in ordered:
        size = len(canonical(record))
        if total + size > budget or len(output) >= limit:
            if record["id"] in mandatory:
                fail(
                    "CONTEXT_LIMIT",
                    "Required evidence exceeds the packet budget. Narrow the task.",
                    422,
                )
            continue
        total += size
        output.append(record)
    buckets = {}
    for r in output:
        buckets.setdefault(section(r), []).append(r["id"])
    return {
        "branch": branch,
        "revision": revision,
        "task": task,
        "sections": buckets,
        "records": output,
        "omittedForBudget": len(pool) - len(output),
        "characters": total,
    }


def publication(records, profile, fmt, media=None, media_path=None):
    if profile not in {"book", "campaign", "game", "world"}:
        fail("BAD_PROFILE", "Unknown publication profile.")
    entries = [dict(r) for r in records.values()]
    # Adaptations explicitly select a production and target, with an authored override.
    overrides = {}
    for r in entries:
        target = r.get("targetId")
        if (
            r["kind"] == "Adaptation"
            and r.get("profile") == profile
            and (
                r.get("appliesToSource")
                or (
                    r.get("sourceVersion") is not None
                    and r["sourceVersion"] == records.get(target, {}).get("version")
                )
            )
        ):
            if target in overrides:
                fail("SELECT_ADAPTATION", "Choose a specific production for this target.", 409)
            overrides[target] = r
    entries = [r for r in entries if r["kind"] != "Adaptation"]
    for r in entries:
        adapter = overrides.get(r["id"])
        if adapter:
            r.update(
                text=adapter.get("text", r.get("text", "")),
                title=adapter.get("outputTitle", r["title"]),
            )
            if profile == "game" and "mechanics" in adapter:
                r["mechanics"] = adapter["mechanics"]
    entries.sort(
        key=lambda r: (
            reveal_at(r) if profile == "book" else 0,
            r.get("kind", ""),
            r.get("title", ""),
        )
    )
    manifest = {
        "schema": "worldroom.publication-manifest/1",
        "profile": profile,
        "items": [
            {
                "id": r["id"],
                "kind": r["kind"],
                "digest": hashlib.sha256(canonical(r).encode()).hexdigest(),
            }
            for r in entries
        ],
        "assets": [
            r["id"]
            for r in entries
            if r["kind"] == "Asset" and (r.get("assetHandle") or r.get("blob"))
        ],
    }
    if fmt == "manifest":
        return canonical(manifest), "application/json"
    if fmt == "json":
        return canonical(
            {
                "format": "worldroom.publication/1",
                "profile": profile,
                "manifest": manifest,
                "records": entries,
            }
        ), "application/json"
    if fmt == "html":
        sections = []
        for r in entries:
            title = html.escape(r.get("title", ""))
            body = html.escape(r.get("text", ""))
            artwork = ""
            if r["kind"] == "Asset" and media_path and r["id"] in media_path:
                artwork = (
                    '<img alt="'
                    + title
                    + '" src="'
                    + html.escape(media_path[r["id"]], quote=True)
                    + '">'
                )
            elif media and r["kind"] == "Asset" and (r.get("assetHandle") or r.get("blob")):
                from base64 import b64encode

                data = media(r)
                if data:
                    artwork = (
                        '<img alt="'
                        + title
                        + '" src="data:image/png;base64,'
                        + b64encode(data).decode()
                        + '">'
                    )
            if r["kind"] == "Frame":
                labels = [
                    i for i in entries if i.get("frame") == r["id"] and i["kind"] == "SceneElement"
                ]
                features = [
                    i
                    for i in entries
                    if i.get("frame") == r["id"] and i["kind"] in {"Route", "SpatialFeature"}
                ]
                mapped = []
                for feature in features:
                    vertices = feature.get("points", [])
                    if not vertices or not all(
                        isinstance(p, list)
                        and len(p) == 2
                        and all(type(n) in {int, float} for n in p)
                        for p in vertices
                    ):
                        continue
                    shape = "polygon" if feature.get("shape") == "boundary" else "polyline"
                    points = " ".join(f"{x},{y}" for x, y in vertices)
                    mapped.append(
                        f'<{shape} points="{points}" fill="none" stroke="currentColor"><title>{html.escape(feature["title"])}</title></{shape}>'
                    )
                for label in labels:
                    pos = label.get("layout", {})
                    if all(type(pos.get(k)) in {int, float} for k in ("x", "y")):
                        x, y = pos["x"], pos["y"]
                        mapped.append(
                            f'<circle cx="{x}" cy="{y}" r="4"/><text x="{x + 7}" y="{y}">{html.escape(label["title"])}</text>'
                        )
                if mapped:
                    artwork = (
                        '<svg viewBox="0 0 640 360" role="img" aria-label="'
                        + title
                        + '">'
                        + "".join(mapped)
                        + "</svg><ul>"
                        + "".join(
                            "<li>" + html.escape(l["title"]) + "</li>" for l in labels + features
                        )
                        + "</ul>"
                    )
            sections.append(f"<article><h2>{title}</h2><p>{body}</p>{artwork}</article>")
        return (
            '<!doctype html><meta charset="utf-8"><title>World dossier</title><main>'
            + "<style>main{max-width:52rem;margin:3rem auto;font:18px/1.6 Georgia,serif;padding:1rem}img,svg{max-width:100%}article{break-inside:avoid}p{white-space:pre-wrap}</style>"
            + "".join(sections)
            + "</main>"
        ), "text/html"
    if fmt not in {"markdown", "md"}:
        fail("BAD_FORMAT", "Choose Markdown, HTML or JSON.")
    return "# World dossier\n\n" + "\n\n".join(
        f"## {r.get('title', '')}\n\n{r.get('text', '')}" for r in entries
    ), "text/markdown"
