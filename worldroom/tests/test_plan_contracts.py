import json
from io import BytesIO
from zipfile import ZipFile
from PIL import Image, PngImagePlugin

from world.domain import stripped
from pathlib import Path


def save(c, room, key, *records):
    return c.post(
        "/v1/commits",
        json={
            "expectedHead": room.store.head(),
            "key": key,
            "items": [{"id": "change", "ops": [{"op": "put", "record": r} for r in records]}],
        },
    )


def test_schema_migration_lists_every_use_and_preserves_old_values(empty):
    c, room = empty
    type_def = {
        "id": "reach:charge",
        "kind": "TypeDef",
        "fields": {"supply": {"type": "quantity", "unit": "cups"}},
    }
    old = [
        {
            "id": rid,
            "kind": "Entity",
            "types": [type_def["id"]],
            "supply": {"amount": "2.00", "unit": "cups"},
        }
        for rid in ("A", "B")
    ]
    assert save(c, room, "old", type_def, *old).status_code == 200
    original = room.store.head()
    body = {
        "expectedHead": original,
        "definition": {**type_def, "fields": {"supply": {"type": "quantity", "unit": "litres"}}},
    }
    p = c.post("/v1/schema/preview", json=body).json()
    assert not p["ready"] and {x["id"] for x in p["issues"]} == {"A", "B"}
    assert c.post("/v1/schema/apply", json={**body, "key": "wrong"}).status_code == 422
    body["migrations"] = [
        {"id": r["id"], "patch": {"supply": {"amount": "0.5", "unit": "litres"}}} for r in old
    ]
    assert c.post("/v1/schema/preview", json=body).json()["ready"]
    assert c.post("/v1/schema/apply", json={**body, "key": "mapped"}).status_code == 200
    assert room.store.lookup("main", "A", original)["supply"]["unit"] == "cups"
    assert room.store.lookup("main", "A")["supply"]["unit"] == "litres"
    assert any(r["kind"] == "SchemaMigration" for r in room.store.state().values())


def test_separate_types_identity_and_pinned_option(tern):
    c, room, revs = tern
    roles = ["physiology", "culture", "citizenship", "profession", "faith", "faction"]
    defs = [{"id": x, "kind": "TypeDef", "title": x} for x in roles]
    person = {
        "id": "person",
        "kind": "Entity",
        "title": "A visitor",
        "types": roles,
        "localizedAliases": [{"language": "xx", "text": "Irel"}],
    }
    second = {"id": "also-visitor", "kind": "Entity", "title": "Visitor in a second account"}
    claim = {
        "id": "heard",
        "kind": "Claim",
        "subject": second["id"],
        "predicate": "heardSignal",
        "value": True,
    }
    assert save(c, room, "people", *defs, person, second, claim).status_code == 200
    before = room.store.head()
    body = {"expectedHead": before, "source": second["id"], "target": person["id"]}
    assert c.post("/v1/identities/preview", json=body).json()["affected"][0]["id"] == "heard"
    assert c.post("/v1/identities/merge", json={**body, "key": "merge"}).status_code == 200
    assert room.store.lookup("main", "heard")["subject"] == person["id"]
    assert room.store.lookup("main", second["id"])["redirectTo"] == person["id"]
    assert room.store.lookup("main", "heard", before)["subject"] == second["id"]
    aliases = {r["fixtureAlias"]: r for r in room.store.state().values() if "fixtureAlias" in r}
    assert (
        save(
            c,
            room,
            "new-option",
            {**stripped(aliases["O2"]), "text": "A different interpretation."},
        ).status_code
        == 200
    )
    packet = c.post(
        "/v1/context", json={"focus": [aliases["T2"]["id"]], "task": "What did 2 mean?"}
    ).json()
    selected = packet["choiceEvidence"][aliases["T2"]["id"]]
    assert [(p["kind"], p["text"]) for p in selected] == [
        ("Turn", "What is settled?"),
        ("Option", "Spaceships exist"),
    ]
    found = c.get(
        "/v1/assertions",
        params={"subject": aliases["Silence"]["id"], "predicate": "cause", "mode": "testimony"},
    ).json()
    assert len({r["holder"] for r in found["records"]}) == 2


def test_named_tracks_and_visible_rendition_hash(empty):
    c, room = empty

    def png(color, note):
        data = BytesIO()
        meta = PngImagePlugin.PngInfo()
        meta.add_text("secret", note)
        Image.new("RGB", (2, 2), color).save(data, "PNG", pnginfo=meta)
        return room.store.stage_blob(data.getvalue())

    one = png("red", "hidden-a")
    meta = png("red", "hidden-b")
    pixels = png("blue", "hidden-b")
    asset = {
        "id": "plate",
        "kind": "Asset",
        "title": "Plate",
        "visibility": "public",
        "blob": one,
        "approvedRendition": True,
        "reveal": {"tracks": {"players": 2, "readers": 3, "second-session": 5}},
    }
    assert save(c, room, "wrong-approval", {**asset, "approvedBlob": pixels}).status_code == 422
    assert save(c, room, "start", asset).status_code == 200
    url = "/v1/state?view=player&reveal=2"
    initial = c.get(url).json()
    handle = initial["records"][0]["assetHandle"]
    assert not c.get(url + "&revealTrack=second-session").json()["records"]
    assert (
        c.get(
            "/v1/assets/" + handle + "?view=player&reveal=2&revealTrack=second-session"
        ).status_code
        == 404
    )
    assert c.get("/v1/state?view=reader&reveal=3").json()["records"][0]["id"] != handle
    assert save(c, room, "unreviewed", {**asset, "blob": pixels}).status_code == 422
    assert (
        save(c, room, "metadata", {**asset, "blob": meta, "approvedBlob": meta}).status_code == 200
    )
    assert c.get(url).json() == initial
    assert (
        save(c, room, "redraw", {**asset, "blob": pixels, "approvedBlob": pixels}).status_code
        == 200
    )
    changed = c.get(url).json()
    assert changed["revision"] != initial["revision"] and changed["records"][0]["id"] == handle
    bundle = c.get("/v1/export?format=bundle&view=player&reveal=2")
    with ZipFile(BytesIO(bundle.content)) as archive:
        image = Image.open(
            BytesIO(archive.read(next(n for n in archive.namelist() if n.endswith(".png"))))
        )
        assert not image.info and image.getpixel((0, 0))[:3] == (0, 0, 255)


def test_declared_aggregate_and_conditional_license(tern):
    c, room, _ = tern
    aggregate = {
        "id": "sum",
        "kind": "Rule",
        "check": {
            "op": "sum",
            "select": {"kind": "Bench", "complete": True},
            "field": "rate",
            "unit": "batches",
            "value": "3.5",
            "comparison": "atMost",
        },
    }
    bench = {"id": "bench", "kind": "Bench", "rate": {"amount": "3.00", "unit": "batches"}}
    assert save(c, room, "aggregate", aggregate, bench).status_code == 200
    result = c.post("/v1/checks", json={"focus": ["bench"]}).json()["results"]
    assert len(result) == 1 and result[0]["status"] == "pass" and result[0]["amount"] == "3.00"
    assert (
        save(
            c, room, "other-unit", {**bench, "rate": {"amount": "3", "unit": "unknown-unit"}}
        ).status_code
        == 200
    )
    assert c.post("/v1/checks", json={"focus": ["sum"]}).json()["results"][0]["status"] == "unknown"
    snap = room.store.state("Open Kiln")
    reg = next(r for r in snap.values() if r.get("fixtureAlias") == "License")
    updated = {
        **stripped(reg),
        "valid": {"kind": "interval", "calendar": "local", "start": 2, "end": 5},
    }
    room.store.commit(
        "Open Kiln",
        room.store.head("Open Kiln"),
        [{"id": "dated", "ops": [{"op": "put", "record": updated}]}],
        "owner",
        "dated",
    )
    got = c.post(
        "/v1/checks",
        json={"branch": "Open Kiln", "at": {"kind": "point", "calendar": "other", "ordinal": 3}},
    ).json()
    assert any(
        x["status"] == "unknown" and "temporally applicable authorization" in x["missing"]
        for x in got["results"]
    )


def test_invalid_interpretation_cannot_block_valid_sibling(empty):
    c, room = empty
    item = lambda k, r: {"id": k, "ops": [{"op": "put", "record": r}]}
    p = c.post(
        "/v1/proposals",
        json={
            "baseRev": room.store.head(),
            "key": "both",
            "items": [
                item("good", {"id": "good", "kind": "Claim", "text": "A gate exists."}),
                item("bad", {"id": "bad", "kind": "Claim", "refs": ["absent"]}),
            ],
        },
    )
    assert p.status_code == 200, p.text
    assert [i["validation"]["ready"] for i in p.json()["items"]] == [True, False]
    assert (
        c.post(
            "/v1/review",
            json={
                "expectedHead": room.store.head(),
                "key": "decide",
                "proposal": p.json()["id"],
                "accept": ["good"],
                "reject": ["bad"],
            },
        ).status_code
        == 200
    )
    assert room.store.lookup("main", "good") and room.store.lookup("main", "bad") is None


def test_reference_sequence_and_disclosure_from_independent_manifest(tern):
    from world.projections import object_handle

    c, room, revisions = tern
    expected = json.loads(
        (Path(__file__).parents[1] / "examples/tern-reach-expectations.json").read_text()
    )
    plan = c.post(
        "/v1/adoptions/preview",
        json={"target": "main", "source": "Open Kiln", "selected": ["A", "B"]},
    ).json()
    result = c.post(
        "/v1/adoptions",
        json={
            "target": "main",
            "source": "Open Kiln",
            "selected": ["A", "B"],
            "key": "fixture-manifest",
            "expectedHead": plan["targetHead"],
            "sourceHead": plan["sourceHead"],
            "preview": plan["preview"],
            "digest": plan["digest"],
        },
    )
    assert result.status_code == 200, result.text
    revisions["r6"] = result.json()["revision"]

    def aliases(branch, rev):
        return {r.get("fixtureAlias"): r for r in room.store.state(branch, rev).values()}

    for rev in ("r1", "r1a", "r2", "r3", "r4", "x1", "r5", "r6"):
        snapshot = expected[rev]
        records = aliases(snapshot.get("branch", "main"), revisions[rev])
        assert set(snapshot["present"]) <= records.keys() and set(snapshot["absent"]).isdisjoint(
            records
        )
        if "venue" in snapshot:
            assert records["Venue"]["value"]["ref"] == records[snapshot["venue"]]["id"]
    final = aliases("main", revisions["r6"])
    for alias, wording in expected["originals"].items():
        assert room.store.blob(final[alias]["blob"]) == wording.encode("utf-8")
    assert final["I1"]["anchors"][0]["version"] == final["T3"]["version"]
    for reveal, check in expected["player"].items():
        published = c.get(
            "/v1/export", params={"view": "player", "format": "json", "reveal": reveal}
        ).json()
        handles = {r["id"] for r in published["records"]}
        visible = {
            k for k, r in final.items() if object_handle(room.secret, "player", r["id"]) in handles
        }
        assert set(check["present"]) <= visible and set(check["absent"]).isdisjoint(visible)


def test_release_filters_malformed_art_and_preserves_scoped_meaning(empty):
    c, room = empty
    blob = room.store.stage_blob(b"creator attachment")
    records = [
        {"kind": "Asset", "id": "broken", "blob": blob, "approvedRendition": True},
        {"kind": "Entity", "id": "depends", "refs": ["broken"]},
        {"kind": "Calendar", "id": "cal"},
        {
            "kind": "Claim",
            "id": "statement",
            "polarity": "negative",
            "predicate": "needsFuel",
            "value": {"amount": "2.00", "unit": "cups"},
            "valid": {
                "kind": "interval",
                "start": 1,
                "end": 2,
                "includeEnd": True,
                "calendar": "cal",
            },
        },
    ]
    assert (
        save(
            c, room, "records", *[{**r, "visibility": "public", "title": r["id"]} for r in records]
        ).status_code
        == 200
    )
    view = {r["title"]: r for r in c.get("/v1/state?view=player").json()["records"]}
    assert set(view) == {"cal", "statement"} and view["statement"]["polarity"] == "negative"
    assert (
        view["statement"]["valid"]["calendar"] == view["cal"]["id"]
        and view["statement"]["valid"]["includeEnd"] is True
    )
    assert view["statement"]["value"] == {"amount": "2.00", "unit": "cups"}
    at = json.dumps({"kind": "point", "ordinal": 2, "calendar": view["cal"]["id"]})
    valid = c.get(
        "/v1/assertions", params={"view": "player", "polarity": "negative", "at": at}
    ).json()
    assert [r["title"] for r in valid["records"]] == ["statement"]
    publication = c.get("/v1/export?view=player&format=bundle").content
    save(c, room, "private", {"id": "private", "kind": "Question", "text": "unknown"})
    assert c.get("/v1/export?view=player&format=bundle").content == publication


def test_workspace_and_map_hierarchy(empty):
    c, room = empty
    frame = {"id": "upper", "hierarchical": True, "kind": "Frame"}
    lower = {"id": "lower", "parentFrame": "upper", "kind": "Frame"}
    assert save(c, room, "frames", frame, lower).status_code == 200
    assert save(c, room, "cycle", {**frame, "parentFrame": "lower"}).json()["code"] == "FRAME_CYCLE"
    info = {"lastBranch": "main", "bookmark": {"branch": "main", "revision": room.store.head()}}
    resp = c.post("/v1/workspace", json=info)
    assert resp.status_code == 200 and c.get("/v1/workspace").json()["bookmarks"] == {
        "main": info["bookmark"]["revision"]
    }
    assert (
        c.post(
            "/v1/workspace", json={"bookmark": {"branch": "main", "revision": "absent"}}
        ).status_code
        >= 400
    )


def test_alias_disclosure_applies_to_search_and_historical_exports(empty):
    c, room = empty
    r = {
        "id": "place",
        "kind": "Entity",
        "title": "Cairn Quay",
        "visibility": "public",
        "aliases": ["Buried chamber"],
        "publicAliases": ["East landing"],
    }
    assert save(c, room, "names", r).status_code == 200
    revision = room.store.head()

    def search(q):
        return c.get("/v1/search", params={"view": "reader", "q": q}).json()["records"]

    assert not search("Buried chamber") and [x["title"] for x in search("East landing")] == [
        "Cairn Quay"
    ]
    assert save(c, room, "remove-name", {**r, "publicAliases": []}).status_code == 200
    dossier = c.get(
        "/v1/export", params={"view": "reader", "revision": revision, "format": "json"}
    ).text
    assert "East landing" not in dossier and "Buried chamber" not in dossier


def test_context_separates_unreviewed_speaker_and_artist_choices(empty):
    c, room = empty
    records = [
        {"id": "faction", "kind": "Entity", "title": "Ferry Choir"},
        {"id": "reading", "kind": "Intent", "mode": "analogy", "editorial": "proposed"},
        {
            "id": "account",
            "kind": "Claim",
            "mode": "testimony",
            "holder": "faction",
            "editorial": "proposed",
        },
        {"id": "picture", "kind": "Asset", "title": "An illustration with extra antennae"},
    ]
    assert save(c, room, "ideas", *records).status_code == 200
    packet = c.post(
        "/v1/context",
        json={"task": "What did the creator establish?", "focus": [r["id"] for r in records]},
    ).json()
    assert set(packet["sections"]["possibilities"]) == {"reading", "account"}
    assert packet["sections"]["sources"] == ["picture"] and packet["sections"]["established"] == [
        "faction"
    ]


def test_independent_scene_element_adoption_with_ordered_marks(empty):
    c, room = empty
    scene = {
        "kind": "Scene",
        "id": "map",
        "layers": [{"id": "ink"}],
        "marks": [{"id": "quay", "layer": "ink", "x": 1}, {"id": "school", "layer": "ink", "x": 5}],
    }
    assert save(c, room, "seed", scene).status_code == 200
    initial = room.store.head()
    room.store.fork("trial", initial)
    room.store.fork("overlap", initial)

    def move(branch, idx, x):
        edited = stripped(room.store.lookup(branch, "map"))
        edited["marks"][idx]["x"] = x
        return c.post(
            "/v1/commits",
            json={
                "branch": branch,
                "expectedHead": room.store.head(branch),
                "key": "move-" + branch,
                "items": [{"id": "edit", "ops": [{"op": "put", "record": edited}]}],
            },
        )

    assert move("main", 0, 3).status_code == 200 and move("trial", 1, 7).status_code == 200
    assert move("overlap", 0, 9).status_code == 200
    proposal = {"target": "main", "source": "trial", "selected": ["edit"]}
    plan = c.post("/v1/adoptions/preview", json=proposal).json()
    assert plan["ready"], plan
    result = c.post(
        "/v1/adoptions",
        json={
            **proposal,
            "expectedHead": plan["targetHead"],
            "sourceHead": plan["sourceHead"],
            "preview": plan["preview"],
            "digest": plan["digest"],
            "key": "merge-drawing",
        },
    )
    assert result.status_code == 200 and [
        m["x"] for m in room.store.lookup("main", "map")["marks"]
    ] == [3, 7]
    overlap = c.post("/v1/adoptions/preview", json={**proposal, "source": "overlap"}).json()
    assert any(
        err.get("element") == "quay" and err["category"] == "scene" for err in overlap["conflicts"]
    )
