"""Read-only import previews. Source capture and candidate adoption are independent commands."""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid

from .storage import DomainError


_MEDIA = {
    "text": "text/plain",
    "markdown": "text/markdown",
    "json": "application/json",
    "azgaar": "application/json",
}
_MAX_CANDIDATES = 500
_AZGAAR_BASELINE = "2f7c7742e2bb2058bb58a3535bc195c5acc32412"


def _read_json(text):
    def unique(pairs):
        record = {}
        for key, value in pairs:
            if key in record:
                raise ValueError("Duplicate key in JSON")
            record[key] = value
        return record

    def invalid(value):
        raise ValueError("Non-finite JSON number")

    def finite(value):
        number = float(value)
        if not math.isfinite(number):
            return invalid(value)
        return number

    try:
        return json.loads(
            text, object_pairs_hook=unique, parse_constant=invalid, parse_float=finite
        )
    except (ValueError, RecursionError) as exc:
        raise DomainError(
            "BAD_IMPORT", "Supply valid UTF-8 JSON with unambiguous keys", 422
        ) from exc


def inspect_import(format, content_bytes, title):
    """Return original-byte descriptor and independently reviewable transcription items.

    The caller stages content_bytes using Store.stage_blob. The returned source does
    not become a claim. Callers use normal source-capture and proposal operations.
    """
    if not isinstance(format, str):
        raise DomainError("BAD_IMPORT", "Choose a supported source format", 422)
    fmt = {"txt": "text", "md": "markdown", "azgaar-json": "azgaar"}.get(format, format)
    if fmt not in _MEDIA or not isinstance(title, str) or not 1 <= len(title.strip()) <= 500:
        raise DomainError("BAD_IMPORT", "Choose a supported format and a short source title", 422)
    if not isinstance(content_bytes, bytes) or len(content_bytes) > 16 * 1024 * 1024:
        raise DomainError("IMPORT_LIMIT", "Source preview handles files up to 16 MiB", 413)
    try:
        text = content_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise DomainError("BAD_ENCODING", "This text importer supports UTF-8", 422) from exc
    digest = hashlib.sha256(content_bytes).hexdigest()

    def identity(key):
        return str(uuid.uuid5(uuid.NAMESPACE_URL, f"worldroom/import/v1/{digest}/{key}"))

    sid = identity("source")
    preview_chars = min(len(text), 40000)
    source = {
        "id": sid,
        "kind": "Source",
        "title": title,
        "text": text[:preview_chars],
        "blob": digest,
        "format": fmt,
        "mediaType": _MEDIA[fmt],
        "encoding": "utf-8-sig" if content_bytes.startswith(b"\xef\xbb\xbf") else "utf-8",
        "visibility": "author",
        "rights": "unknown",
        "originalBytes": len(content_bytes),
        "fullTextInBlob": preview_chars < len(text),
    }
    items, warnings = [], []
    offered = 0

    def candidate(label, record, locator, needs=()):
        nonlocal offered
        offered += 1
        item_id = identity("item/" + label)
        if len(items) >= _MAX_CANDIDATES:
            return item_id
        record = {
            **record,
            "id": identity("object/" + label),
            "editorial": "proposed",
            "visibility": "author",
            "refs": list(dict.fromkeys([sid, *record.get("refs", [])])),
            "sourceLocator": {"sourceId": sid, "sourceDigest": digest, **locator},
        }
        items.append(
            {
                "id": item_id,
                "title": record["title"],
                "reason": "Transcribed from the selected source.",
                "requires": list(needs),
                "reads": {},
                "ops": [{"op": "put", "record": record}],
            }
        )
        return item_id

    if fmt in {"text", "markdown"}:
        # Every offset refers to the decoded original, including untouched CRLF sequences.
        for n, match in enumerate(re.finditer(r"(?ms)\S.*?(?=\r?\n[^\S\r\n]*\r?\n|\Z)", text)):
            part = match[0]
            if not part.strip():
                continue
            start, end = match.span()
            candidate(
                f"paragraph/{n}",
                {"kind": "Block", "title": part.splitlines()[0][:140], "text": part[:40000]},
                {
                    "start": start,
                    "end": end,
                    "unit": "unicode-code-point",
                    "quotePrefix": part[:80],
                },
            )
            if len(part) > 40000:
                warnings.append(
                    "A long paragraph is excerpted in its proposed block. The source retains it in full."
                )
    elif fmt == "json":
        value = _read_json(text)
        entries = (
            value.items()
            if isinstance(value, dict)
            else enumerate(value) if isinstance(value, list) else [("", value)]
        )
        for key, entry in entries:
            pointer = (
                "/" + str(key).replace("~", "~0").replace("/", "~1")
                if isinstance(value, (dict, list))
                else ""
            )
            excerpt = json.dumps(entry, ensure_ascii=False, indent=2)
            candidate(
                "json" + pointer,
                {"kind": "Block", "title": str(key)[:140] or "JSON value", "text": excerpt[:40000]},
                {"jsonPointer": pointer, "excerpt": len(excerpt) > 40000},
            )
    else:
        data = _read_json(text)
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("info"), dict)
            or not isinstance(data.get("pack"), dict)
        ):
            raise DomainError(
                "BAD_AZGAAR",
                "Choose an Azgaar Full or Minimal JSON export with info and pack sections",
                422,
            )
        info, pack = data["info"], data["pack"]
        if not isinstance(pack.get("burgs"), list) or not isinstance(pack.get("routes", []), list):
            raise DomainError(
                "BAD_AZGAAR", "Expected an Azgaar settlement array and optional route array", 422
            )
        source["exporter"] = {
            "name": "Azgaar Fantasy Map Generator",
            "version": str(info.get("version", "unknown"))[:150],
            "mappingRevision": _AZGAAR_BASELINE,
        }
        frame_id = identity("object/frame")
        frame_item = candidate(
            "frame",
            {
                "kind": "Frame",
                "space": "unscaled-planar",
                "title": str(info.get("mapName") or title)[:500],
            },
            {"jsonPointer": "/info"},
        )
        burgs, cells = {}, {}
        for n, burg in enumerate(pack["burgs"]):
            if (
                not isinstance(burg, dict)
                or burg.get("removed")
                or type(burg.get("i")) is not int
                or burg["i"] <= 0
            ):
                continue
            key = "burg/" + str(burg["i"])
            if key in burgs:
                raise DomainError(
                    "BAD_AZGAAR", "Duplicate settlement identifier in this export", 422
                )
            label = (str(burg.get("name") or f"Settlement {burg['i']}"))[:500]
            pointer = {"jsonPointer": f"/pack/burgs/{n}"}
            place = identity("object/" + key)
            place_item = candidate(
                key, {"kind": "Entity", "title": label, "sourceClass": "settlement"}, pointer
            )
            burgs[key] = place
            if type(burg.get("cell")) is int:
                cells.setdefault(burg["cell"], []).append((place, place_item))
            if all(
                type(burg.get(axis)) in (int, float) and abs(burg[axis]) <= 1e15
                for axis in ("x", "y")
            ):
                candidate(
                    key + "/mark",
                    {
                        "kind": "SceneElement",
                        "title": label + " · map position",
                        "frame": frame_id,
                        "binds": place,
                        "role": "label",
                        "layout": {"x": burg["x"], "y": burg["y"], "units": "source-canvas"},
                    },
                    pointer,
                    [frame_item, place_item],
                )
        seen_routes = set()
        for n, route in enumerate(pack.get("routes", [])):
            if (
                not isinstance(route, dict)
                or route.get("removed")
                or type(route.get("i")) is not int
                or route["i"] < 0
            ):
                continue
            key = "route/" + str(route["i"])
            if key in seen_routes:
                raise DomainError("BAD_AZGAAR", "Duplicate route identifier in this export", 422)
            seen_routes.add(key)
            label = str(route.get("name") or f"Route {route['i']}")[:500]
            points = route.get("points", [])
            if (
                not isinstance(points, list)
                or len(points) > 10000
                or not all(
                    isinstance(p, list)
                    and len(p) >= 2
                    and all(type(x) in (int, float) and abs(x) <= 1e15 for x in p[:2])
                    for p in points
                )
            ):
                warnings.append(
                    f"{label} has unsupported geometry. Its original route remains in the source."
                )
                continue
            connected = []
            if points:
                for end in (points[0], points[-1]):
                    if len(end) > 2 and type(end[2]) is int and len(cells.get(end[2], [])) == 1:
                        connected.extend(cells[end[2]])
            candidate(
                key,
                {
                    "kind": "Route",
                    "title": label,
                    "frame": frame_id,
                    "sourceGroup": str(route.get("group", ""))[:100],
                    "points": [p[:2] for p in points],
                    "units": "source-canvas",
                    "refs": [ref for ref, _ in connected],
                },
                {"jsonPointer": f"/pack/routes/{n}"},
                list(dict.fromkeys([frame_item, *[dep for _, dep in connected]])),
            )
        warnings.append(
            "Coordinates use the source canvas. Climate, populations, cultures and political fields remain available in the original export."
        )
    if offered > len(items):
        warnings.append(
            f"Preview shows {len(items)} of {offered} possible items. Original bytes are retained."
        )
    return {
        "format": fmt,
        "source": source,
        "candidates": items,
        "warnings": list(dict.fromkeys(warnings)),
    }
