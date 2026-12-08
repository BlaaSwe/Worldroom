"""Prepare approved raster renditions and ephemeral, scope-specific similarity indexes."""

import base64
from contextlib import closing
import hashlib
import io
import json
import math
import sqlite3
import warnings

from PIL import Image, ImageOps

from .. import projections
from .policy import digest, fail


def raster(data, max_side=1280):
    if not data or len(data) > 16 * 1024 * 1024:
        fail(422, "image exceeds allowed size")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as original:
                if original.width * original.height > 24_000_000 or original.format not in {
                    "PNG",
                    "JPEG",
                    "WEBP",
                    "GIF",
                }:
                    fail(422, "unsupported or oversized raster")
                frame = ImageOps.exif_transpose(original).convert("RGBA")
                frame.thumbnail((max_side, max_side))
                # Construct fresh pixels to discard metadata, layers, animation frames and text chunks.
                clean = Image.frombytes("RGBA", frame.size, frame.tobytes())
                out = io.BytesIO()
                clean.save(out, format="PNG")
                data = out.getvalue()
                if len(data) > 8 * 1024 * 1024:
                    fail(422, "rendition exceeds size limit")
                return data
    except (OSError, ValueError, Image.DecompressionBombError, Image.DecompressionBombWarning):
        fail(422, "invalid raster")


def attachment(store, room, spec, packet):
    rid = spec.get("assetId")
    selected = next((r for r in packet["records"] if r["id"] == rid and r["kind"] == "Asset"), None)
    if not selected:
        fail(404, "approved asset unavailable in this view")
    raw = store.state(spec["branch"], spec["rev"])
    obj = (
        raw.get(rid)
        if spec["view"] == "author"
        else next(
            (
                r
                for r in raw.values()
                if projections.object_handle(room.secret, spec["view"], r["id"])
                == selected.get("assetHandle")
            ),
            None,
        )
    )
    if (
        not obj
        or obj.get("approvedRendition") is not True
        or not obj.get("blob")
        or ("approvedBlob" in obj and obj["approvedBlob"] != obj["blob"])
    ):
        fail(404, "approved asset unavailable in this view")
    approved_blob = obj.get("approvedBlob") or obj["blob"]
    data = raster(room.rendition(approved_blob))
    return {
        "id": rid,
        "mediaType": "image/png",
        "bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "preview": "data:image/png;base64," + base64.b64encode(data).decode("ascii"),
    }


def score_vectors(store, spec, ids, texts, vectors):
    if len(vectors) != len(texts) or not vectors:
        fail(502, "invalid embedding count")
    dim = len(vectors[0])
    if not 1 <= dim <= 8192 or any(len(v) != dim for v in vectors):
        fail(502, "invalid embedding dimensions")
    norms = []
    for v in vectors:
        if any(type(x) not in (int, float) or not math.isfinite(x) for x in v):
            fail(502, "invalid embedding values")
        n = math.sqrt(sum(x * x for x in v))
        if not math.isfinite(n) or n <= 0:
            fail(502, "invalid embedding magnitude")
        norms.append(n)
    partition = digest(
        [
            spec["branch"],
            spec["rev"],
            spec["view"],
            spec["reveal"],
            spec.get("revealTrack"),
            spec["endpoint"],
            spec["model"],
            spec["jobId"],
            dim,
        ]
    )
    path = store.path / "cache"
    path.mkdir(exist_ok=True)
    with closing(sqlite3.connect(path / "vectors.sqlite")) as db, db:
        db.execute(
            "CREATE TABLE IF NOT EXISTS vectors (partition TEXT, fingerprint TEXT, vec TEXT, PRIMARY KEY(partition,fingerprint))"
        )
        db.executemany(
            "INSERT OR REPLACE INTO vectors VALUES(?,?,?)",
            (
                (partition, digest([rid, text]), json.dumps(vec))
                for rid, text, vec in zip(ids, texts[1:], vectors[1:])
            ),
        )
    scores = [
        {"id": rid, "score": sum(x * y for x, y in zip(vectors[0], vec)) / (norms[0] * n)}
        for rid, vec, n in zip(ids, vectors[1:], norms[1:])
    ]
    scores.sort(key=lambda hit: (-hit["score"], hit["id"]))
    return scores, partition


def related(store, partition, records, rid):
    path = store.path / "cache/vectors.sqlite"
    if not path.is_file():
        fail(409, "rebuild this embedding index with a new approved job")
    vectors = {}
    with closing(sqlite3.connect(path)) as db:
        for r in records:
            text = " ".join((r.get("title", ""), r.get("text", ""))) or r["kind"]
            hit = db.execute(
                "SELECT vec FROM vectors WHERE partition=? AND fingerprint=?",
                (partition, digest([r["id"], text])),
            ).fetchone()
            if hit:
                v = json.loads(hit[0])
                n = math.sqrt(sum(i * i for i in v))
                vectors[r["id"]] = [i / n for i in v]
    root = vectors.get(rid)
    if root is None:
        fail(404, "record unavailable in the current embedding view")
    matches = [
        {"id": key, "score": sum(a * b for a, b in zip(root, vec))}
        for key, vec in vectors.items()
        if key != rid
    ]
    return sorted(matches, key=lambda item: (-item["score"], item["id"]))
