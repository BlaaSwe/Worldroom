import json
import os
import uuid
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import pytest

from world.domain import stripped
from world.timeviews import timeline
from test_workroom import aliases


def put(client, room, *records):
    return client.post(
        "/v1/commits",
        json={
            "branch": "main",
            "expectedHead": room.store.head(),
            "key": str(uuid.uuid4()),
            "items": [{"id": "save", "ops": [{"op": "put", "record": r} for r in records]}],
        },
    )


def test_pinned_productions_and_world_titles(tern):
    c, room, revs = tern
    state = c.get("/v1/state").json()
    assert state["projectTitle"] == "Tern Reach"
    result = c.post(
        "/v1/project/title",
        json={"expectedHead": state["revision"], "key": "rename", "title": "The Quay"},
    )
    assert result.status_code == 200 and c.get("/v1/state").json()["projectTitle"] == "The Quay"
    a = aliases(room.store.state().values())
    quay = a["Quay"]
    for profile in ("game", "campaign", "book"):
        body = {
            "expectedHead": room.store.head(),
            "key": "pin-" + profile,
            "profile": profile,
            "id": profile,
            "title": profile + " entry",
            "text": "Production variant for " + profile,
            "targetId": quay["id"],
            "visibility": "public",
        }
        if profile == "game":
            body["mechanics"] = {"travelCost": 3}
        response = c.post("/v1/adaptations", json=body)
        assert response.status_code == 200, response.text
    assert put(c, room, {**stripped(quay), "text": "Revised in the world."}).status_code == 200
    assert all(r["needsReview"] for r in c.get("/v1/adaptations").json()["records"])
    for profile, view in [("book", "reader"), ("campaign", "player"), ("game", "developer")]:
        params = {"format": "json", "profile": profile, "view": view}
        ordinary = c.get("/v1/export", params=params).json()
        assert (
            next(r for r in ordinary["records"] if r["title"] == "Cairn Quay")["text"]
            == "Revised in the world."
        )
        out = c.get("/v1/export", params={**params, "adaptation": profile})
        assert out.status_code == 200, out.text
        out = out.json()
        record = next(r for r in out["records"] if r["title"] == "Cairn Quay")
        assert record["text"] == "Production variant for " + profile
        assert {k["id"] for k in out["manifest"]["items"]} == {k["id"] for k in out["records"]}
        assert quay["id"] not in json.dumps(out)
        if profile == "game":
            assert record["mechanics"]["travelCost"] == 3
    assert (
        c.post(
            "/v1/adaptations/game/repin", json={"expectedHead": room.store.head(), "key": "fresh"}
        ).status_code
        == 200
    )
    assert not next(r for r in c.get("/v1/adaptations").json()["records"] if r["id"] == "game")[
        "needsReview"
    ]
    assert c.post("/v1/withdraw", json={"id": quay["id"]}).status_code == 200
    assert (
        c.get("/v1/export?profile=game&format=json&view=developer&adaptation=game").status_code
        == 404
    )


def test_scoped_audiences_historical_overlay_and_time(tern):
    c, room, revs = tern
    note = {
        "id": "gm-handout",
        "kind": "Note",
        "title": "GM briefing",
        "text": "Route for the guide",
        "audiences": ["gm"],
        "visibility": "public",
    }
    assert put(c, room, note).status_code == 200
    published = room.store.head()
    assert "GM briefing" in c.get("/v1/export?view=gm").text
    assert "GM briefing" not in c.get("/v1/export?view=player").text
    assert put(c, room, {**note, "audiences": []}).status_code == 200
    assert (
        "GM briefing" not in c.get("/v1/export", params={"view": "gm", "revision": published}).text
    )
    t = c.get("/v1/timeline?view=player").json()
    assert t["relations"] and not t["cycles"]
    assert aliases(room.store.state().values())["Silence"]["id"] not in json.dumps(t)

    def event(key, target):
        return {
            "id": key,
            "title": key,
            "kind": "Event",
            "when": {"kind": "relative", "event": target, "relation": "after"},
        }

    cyclic = timeline(
        {k: event(k, t) for k, t in [("a", "b"), ("b", "a"), ("c", "b"), ("d", "none")]}, "r"
    )
    assert (
        cyclic["cycles"] == ["a", "b"]
        and cyclic["blockedByCycles"] == ["c"]
        and cyclic["unorderedLayers"] == [["d"]]
    )


def test_partial_review_rebase_and_command_contract(empty):
    c, room = empty
    envelope = {
        "version": 1,
        "method": "changes.propose",
        "project": room.store.project_id,
        "branch": "main",
        "baseRev": room.store.head(),
        "key": "two",
    }
    raw = {"id": "guild", "title": "Guild", "kind": "Entity"}
    first = {"id": "a", "action": "assertion.propose", "args": {"record": raw}}
    second = {
        "id": "b",
        "requires": ["a"],
        "action": "assertion.propose",
        "args": {"record": {"id": "charter", "kind": "Claim", "refs": ["guild"]}},
    }
    proposal = c.post("/v1/commands", json={**envelope, "items": [first, second]}).json()
    assert not proposal["headAdvanced"]
    receipt = {
        "version": 1,
        "method": "changes.commit",
        "project": room.store.project_id,
        "branch": "main",
        "expectedHead": room.store.head(),
        "key": "choose-a",
        "review": {
            "proposal": proposal["id"],
            "proposalVersion": proposal["proposalVersion"],
            "dispositions": [{"item": "a", "decision": "accept"}],
        },
    }
    result = c.post("/v1/commands", json=receipt)
    assert result.status_code == 200, result.text
    assert c.post("/v1/commands", json=receipt).json() == result.json()
    rebased = c.post(
        "/v1/proposals/" + proposal["id"] + "/rebase",
        json={"expectedHead": room.store.head(), "key": "b-after-a"},
    )
    assert rebased.status_code == 200, rebased.text
    assert rebased.json()["rebasedFrom"] == proposal["id"]
    body = {
        "proposal": rebased.json()["id"],
        "accept": ["b"],
        "reject": [],
        "key": "choose-b",
        "expectedHead": room.store.head(),
    }
    assert c.post("/v1/review", json=body).status_code == 200
    assert room.store.state()["charter"]["refs"] == ["guild"]


def test_review_source_selects_new_span_and_preserves_original(tern):
    c, room, _ = tern
    a = aliases(room.store.state().values())
    source = a["S1"]
    claim = a["E1"]
    url = f"/v1/anchors/{claim['id']}/0"
    initial = c.get(url).json()
    assert initial["status"] == "current"
    assert (
        put(
            c,
            room,
            {
                **stripped(source),
                "text": "Revised: bell-shaped ears, or bell-shaped ears, in a later copy.",
            },
        ).status_code
        == 200
    )
    compare = c.get(url).json()
    assert compare["status"] == "ambiguous" and len(compare["matches"]) == 2
    m = compare["matches"][1]
    choice = {
        "expectedHead": room.store.head(),
        "key": "repin",
        "sourceVersion": compare["currentVersion"],
        "start": m["start"],
        "end": m["end"],
        "quote": compare["quote"],
    }
    assert c.post(url, json=choice).status_code == 200
    pinned = room.store.state()[claim["id"]]["anchors"][0]
    assert pinned["version"] == compare["currentVersion"] and pinned["start"] == m["start"]
    old = c.get(f"/v1/evidence/{source['id']}/{initial['original']['version']}").json()
    assert old["text"] == source["text"]


def test_scenario_proposal_and_selected_undo(tern):
    c, room, _ = tern
    a = aliases(room.store.state().values())
    body = {
        "parameters": {"register": a["License"]["id"], "benches": {a["Guild"]["id"]: 1}, "rate": 2}
    }
    run = c.post("/v1/scenarios", json=body).json()
    h = room.store.head()
    proposed = c.post(
        "/v1/scenarios/" + run["id"] + "/propose",
        json={
            "expectedHead": h,
            "key": "interpret",
            "selection": "amount",
            "text": "This shift might renew two batches.",
        },
    )
    assert proposed.status_code == 200, proposed.text
    record = proposed.json()["items"][0]["ops"][0]["record"]
    assert (
        record["mode"] == "hypothesis"
        and record["scenarioEvidence"]["run"] == run["id"]
        and room.store.head() == h
    )
    assert not c.get("/v1/reports?branch=Open%20Kiln").json()["scenarios"]
    first, second = a["Quay"], a["EastLoft"]
    assert (
        put(
            c,
            room,
            {**stripped(first), "text": "new quay"},
            {**stripped(second), "text": "new loft"},
        ).status_code
        == 200
    )
    r = c.post(
        "/v1/restore/record",
        json={
            "expectedHead": room.store.head(),
            "revision": h,
            "id": first["id"],
            "key": "restore-one",
        },
    )
    assert r.status_code == 200, r.text
    snap = room.store.state()
    assert snap[first["id"]]["text"] == first["text"] and snap[second["id"]]["text"] == "new loft"


def test_preview_is_bound_to_selection_policy_and_digest(tern):
    c, room, _ = tern
    preview = {"target": "main", "source": "Open Kiln", "selected": ["A", "B"]}
    ticket = c.post("/v1/adoptions/preview", json=preview).json()
    payload = {
        **preview,
        "expectedHead": ticket["targetHead"],
        "sourceHead": ticket["sourceHead"],
        "key": "bind",
        "preview": ticket["preview"],
        "digest": ticket["digest"],
    }
    assert c.post("/v1/adoptions", json={**payload, "selected": ["A"]}).status_code == 409
    assert c.post("/v1/adoptions", json={**payload, "digest": "bad"}).status_code == 409
    a = aliases(room.store.state().values())
    assert c.post("/v1/withdraw", json={"id": a["Art"]["id"]}).status_code == 200
    assert c.post("/v1/adoptions", json=payload).json()["code"] == "EXPIRED_PREVIEW"
    assert room.store.head() == ticket["targetHead"]


def test_standalone_publication_files_and_art_rights(tern):
    from PIL import Image

    c, room, _ = tern
    art = aliases(room.store.state().values())["Art"]
    approved = {
        **stripped(art),
        "approvedRendition": True,
        "approvedExtract": True,
        "publicTitle": "Courier study",
        "publicText": "Approved study.",
        "visibility": "public",
    }
    assert put(c, room, approved).status_code == 200
    without = c.get("/v1/export?format=bundle&profile=game&view=developer")
    assert without.status_code == 200 and b"Courier study" not in ZipFile(
        BytesIO(without.content)
    ).read("world.json")
    assert put(c, room, {**approved, "redistributable": True}).status_code == 200
    response = c.get("/v1/export?format=bundle&profile=game&view=developer")
    assert response.status_code == 200, response.text[:100]
    with ZipFile(BytesIO(response.content)) as bundle:
        manifest = json.loads(bundle.read("manifest.json"))
        for file in manifest["files"]:
            raw = bundle.read(file["path"])
            assert sha256(raw).hexdigest() == file["sha256"] and len(raw) == file["bytes"]
        path = next(iter(manifest["assetPaths"].values()))
        assert path in bundle.read("index.html").decode()
        assert Image.open(BytesIO(bundle.read(path))).info == {}
        assert all(
            b"reserve coil" not in bundle.read(n) and art["id"].encode() not in bundle.read(n)
            for n in bundle.namelist()
        )
    with_current_rights = room.store.head()
    assert put(c, room, {**approved, "redistributable": False}).status_code == 200
    historical = c.get(
        "/v1/export",
        params={
            "revision": with_current_rights,
            "view": "developer",
            "profile": "game",
            "format": "json",
        },
    ).json()
    assert not historical["manifest"]["assets"]


def test_scoped_exception_and_explicit_reopen(tern):
    c, room, _ = tern
    a = aliases(room.store.state().values())
    rule = {
        "id": "quota",
        "kind": "Rule",
        "check": {"kind": "Entity", "op": "atMost", "field": "quota", "value": 2},
    }
    target = {**stripped(a["Quay"]), "quota": 3}
    exception = {
        "id": "quota-exception",
        "kind": "Exception",
        "ruleId": "quota",
        "targetId": target["id"],
        "valid": {"kind": "interval", "calendar": "quay", "start": 4, "end": 7},
    }
    assert put(c, room, rule, target, exception).status_code == 200
    for when, status in [(None, "unknown"), (5, "exempt"), (7, "fail")]:
        r = c.post(
            "/v1/checks",
            json={
                "at": None
                if when is None
                else {"kind": "point", "calendar": "quay", "ordinal": when}
            },
        ).json()
        check = next(
            x for x in r["results"] if x["rule"] == "quota" and x["witnesses"][0] == target["id"]
        )
        assert check["status"] == status and target["id"] in check["versions"]
    proposal = next(p for p in room.entries("proposal") if p["title"].startswith("A possible"))
    h = room.store.head()
    decision = c.post(
        "/v1/review",
        json={
            "expectedHead": h,
            "key": "reopen-reading",
            "proposal": proposal["id"],
            "accept": ["cap"],
            "reject": [],
            "reopen": True,
        },
    )
    assert decision.status_code == 200, decision.text
    decisions = [r for r in room.store.state().values() if r.get("proposal") == proposal["id"]]
    assert len(decisions) == 2 and sum(d.get("editorial") == "superseded" for d in decisions) == 1


@pytest.mark.skipif(
    not os.environ.get("WORLDROOM_TEST_IMAGE_ID"),
    reason="requires a locally built isolated OCI extension",
)
def test_external_readonly_image(tern):
    c, room, _ = tern
    image = os.environ["WORLDROOM_TEST_IMAGE_ID"]
    rule = {
        "id": "private-plugin",
        "kind": "Extension",
        "contract": "worldroom.oci-view/1",
        "imageId": image,
        "select": {"kind": "Claim"},
    }
    assert put(c, room, rule).status_code == 200
    head = room.store.head()
    base = "/v1/extensions/private-plugin"
    assert c.post(base + "/run", json={}).status_code == 403
    grant = c.post(
        base + "/authorize",
        json={"confirm": True, "imageId": image, "view": "player", "fields": ["title", "text"]},
    )
    assert grant.status_code == 200, grant.text
    result = c.post(base + "/run", json={})
    assert result.status_code == 200, result.text
    assert (
        "Spaceships exist" in result.text
        and "reserve coil" not in result.text
        and "coil failed" not in result.text
    )
    assert room.store.head() == head
    assert c.delete(base + "/authorize").status_code == 200
    assert c.post(base + "/run", json={}).status_code == 403
