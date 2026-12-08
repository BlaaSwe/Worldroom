"""Versioned production overrides with independently reviewable world pins."""

from . import projections
from .application import stable
from .domain import fail, stripped


def save(room, body, identity=None):
    branch, revision = body.branch, body.expectedHead
    store = room.store
    if identity:
        old = store.lookup(branch, identity, revision)
        if not old or old["kind"] != "Adaptation":
            fail("NOT_FOUND", "Adaptation not found.", 404)
        record = stripped(old)
    else:
        if body.profile not in {"book", "campaign", "game"}:
            fail("BAD_PROFILE", "Choose book, campaign or game.")
        record = {
            "id": body.id or stable(store.project_id, "adaptation", body.key),
            "kind": "Adaptation",
            "profile": body.profile,
            "targetId": body.targetId,
            "title": body.title,
            "text": body.text,
            "visibility": body.visibility,
        }
        if body.mechanics is not None:
            if body.profile != "game":
                fail("BAD_PROFILE", "Mechanics belong to a game adaptation.")
            record["mechanics"] = body.mechanics
    target = store.lookup(branch, record["targetId"], revision)
    if not target or target["kind"] == "Adaptation":
        fail("BAD_TARGET", "Select a world record as the production source.")
    record.update(sourceRevision=revision, sourceVersion=target["version"])
    result = store.commit(
        branch,
        revision,
        [{"id": "production", "ops": [{"op": "put", "record": record}]}],
        "owner",
        body.key,
        "Pin " + record["profile"] + " adaptation",
    )
    return {
        **result,
        "id": record["id"],
        "sourceRevision": revision,
        "sourceVersion": target["version"],
    }


def listing(room, branch):
    head = room.store.head(branch)
    items = []
    offset = 0
    while True:
        page = room.store.catalog(branch, rev=head, kinds=["Adaptation"], limit=120, offset=offset)
        for r in page["records"]:
            target = room.store.lookup(branch, r.get("targetId", ""), head) or {}
            items.append(
                {
                    **r,
                    "needsReview": not r.get("sourceVersion")
                    or r["sourceVersion"] != target.get("version"),
                    "sourceTitle": target.get("title", "Missing target"),
                }
            )
        offset += len(page["records"])
        if offset >= page["total"] or not page["records"]:
            return {"revision": head, "records": items}


def materialize(room, branch, revision, view, reveal, profile, identity, reveal_track=None):
    head = revision or room.store.head(branch)
    descriptor = room.store.lookup(branch, identity, head)
    if not descriptor or descriptor["kind"] != "Adaptation" or descriptor.get("profile") != profile:
        fail("NOT_FOUND", "Production not found in this view.", 404)
    selected, _ = room.records(branch, head, view, reveal, reveal_track)
    key = identity if view == "author" else projections.object_handle(room.secret, view, identity)
    if key not in selected:
        fail("NOT_FOUND", "Production not found in this view.", 404)
    source = descriptor.get("sourceRevision")
    if not source:
        fail("PIN_REQUIRED", "Review this adaptation and pin its world source.", 409)
    records, _ = room.records(branch, source, view, reveal, reveal_track)
    if selected[key].get("targetId") not in records:
        fail("NOT_FOUND", "Production not found in this view.", 404)
    records = {rid: r for rid, r in records.items() if r["kind"] != "Adaptation"}
    records[key] = {**selected[key], "appliesToSource": True}
    return records, source
