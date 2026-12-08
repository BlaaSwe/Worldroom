import json
import uuid


from world.application import Workroom
from world.domain import stripped
from world.storage import Store


ORIGIN = "http://127.0.0.1:8413"


def aliases(records):
    return {r["fixtureAlias"]: r for r in records if "fixtureAlias" in r}


def test_local_owner_boundary(empty):
    c, room = empty
    assert c.post("/v1/session", json={"token": "once"}).status_code == 403
    assert c.get("/v1/state", headers={"Host": "wrong.test"}).status_code == 403
    assert c.post("/v1/demo", json={}, headers={"Origin": "http://wrong.test"}).status_code == 403
    assert (
        c.post(
            "/v1/demo", json={"expectedHead": room.store.head()}, headers={"X-CSRF-Token": "wrong"}
        ).status_code
        == 403
    )
    c.cookies.clear()
    assert c.get("/v1/archive").status_code == 401


def test_original_evidence_and_scoped_context(tern):
    c, room, revs = tern
    first = aliases(room.store.state("main", revs["r1"]).values())
    assert first["T2"]["text"] == "2." and first["T2"]["selectedOption"] == first["O2"]["id"]
    assert "F1" not in first
    prior = aliases(room.store.state("main", revs["r1a"]).values())
    assert prior["F1"]["value"] is True and "T3" not in prior
    packet = c.post(
        "/v1/context", json={"task": "spaceships steam power", "focus": [prior["F1"]["id"]]}
    ).json()
    a = aliases(packet["records"])
    assert a["I1"]["mode"] == "analogy" and a["Q2"]["answerState"] == "undecided"
    assert a["I1"]["id"] in packet["sections"]["authorIntent"] and "P-cap" not in a
    evidence = a["F1"]["anchors"][0]
    original = c.get(f"/v1/evidence/{evidence['sourceId']}/{evidence['version']}").json()
    assert original["text"][evidence["start"] : evidence["end"]] == evidence["quote"]
    assert not any(r["kind"] == "Decision" for r in packet["records"])


def test_rejected_repetition_and_selective_review(tern):
    c, room, revs = tern
    old = next(p for p in room.entries("proposal") if p["title"].startswith("A possible"))
    duplicate = c.post(
        "/v1/proposals",
        json={
            "baseRev": room.store.head(),
            "key": "repeat",
            "items": old["items"],
            "title": "Try again",
        },
    ).json()
    assert duplicate["items"][0]["status"] == "duplicate-rejection"
    items = [
        {
            "id": s,
            "ops": [{"op": "put", "record": {"id": s, "kind": "Claim", "title": s, "text": s}}],
        }
        for s in ["one", "two"]
    ]
    proposed = c.post(
        "/v1/proposals", json={"baseRev": room.store.head(), "key": "dual", "items": items}
    ).json()
    assert "one" not in room.store.state()
    decision = {
        "expectedHead": room.store.head(),
        "key": "choose",
        "proposal": proposed["id"],
        "accept": ["one"],
        "reject": ["two"],
    }
    accepted = c.post("/v1/review", json=decision)
    assert accepted.status_code == 200, accepted.text
    assert c.post("/v1/review", json=decision).json() == accepted.json()
    assert "one" in room.store.state() and "two" not in room.store.state()
    assert room.store.state()["one"]["decision"] in room.store.state()


def test_player_hidden_only_edit_is_indistinguishable(tern):
    c, room, revs = tern
    target = "/v1/state?view=player&reveal=1"
    before = c.get(target).json()
    rendered = json.dumps(before)
    assert (
        "deliberately shut down" in rendered
        and "coil failed" not in rendered
        and "reserve coil" not in rendered
    )
    assert before["history"] == [] and before["branches"] == {} and before["proposals"] == []
    a = aliases(room.store.state().values())
    secret = stripped(a["S-coil"])
    secret["text"] = "classified-canary-123"
    room.store.commit(
        "main",
        room.store.head(),
        [{"id": "private", "ops": [{"op": "put", "record": secret}]}],
        "owner",
        "private",
    )
    assert c.get(target).json() == before
    assert c.get("/v1/objects/" + secret["id"] + "?view=player").status_code == 404
    assert c.get("/v1/search?q=classified-canary-123&view=player").json()["records"] == []
    assert (
        "classified-canary" not in c.get("/v1/export?view=player&profile=campaign&format=html").text
    )


def test_scope_after_restore_and_publication(tern, tmp_path):
    c, room, revs = tern
    place = aliases(room.store.state().values())["Quay"]
    assert c.post("/v1/withdraw", json={"id": place["id"]}).status_code == 200
    backup = c.get("/v1/archive")
    other = Workroom(Store.import_archive(tmp_path / "restored", backup.content))
    for r in (room, other):
        state, _ = r.records("main", revs["r4"], "player", 1)
        assert not any(x["title"] == "Cairn Quay" for x in state.values())
        assert r.store.branches() == room.store.branches()
    assert room.store.blob(aliases(room.store.state().values())["Art"]["blob"]).startswith(
        b"\x89PNG"
    )


def test_partial_merge_impact_and_stale_agents(tern):
    c, room, revs = tern
    state = c.get("/v1/state").json()
    props = {p["actor"]: p for p in state["proposals"]}
    assert props["Reed"]["freshness"] == "stale" and props["Moss"]["freshness"] == "current"
    b = {"source": "Open Kiln", "target": "main"}
    p = c.post("/v1/adoptions/preview", json={**b, "selected": ["B"]}).json()
    assert not p["ready"] and "A" in p["required"]
    ticket = c.post("/v1/adoptions/preview", json={**b, "selected": ["A", "B"]}).json()
    result = c.post(
        "/v1/adoptions",
        json={
            **b,
            "selected": ["A", "B"],
            "expectedHead": revs["r5"],
            "sourceHead": revs["x1"],
            "key": "choose-ab",
            "preview": ticket["preview"],
            "digest": ticket["digest"],
        },
    )
    assert result.status_code == 200, result.text
    assert room.store.history()[0]["merge_parent"] is None
    a = aliases(room.store.state().values())
    assert "Circle" in a and "Sign" not in a and a["Venue"]["value"]["ref"] == a["EastLoft"]["id"]
    rebased = c.post(
        "/v1/proposals/" + props["Moss"]["id"] + "/rebase",
        json={"expectedHead": room.store.head(), "key": "new-caption"},
    )
    assert rebased.status_code == 200, rebased.text
    art = a["Art"]
    spec = stripped(a["T-ridge"])
    spec["text"] = "Three ear ridges."
    room.store.commit(
        "main",
        room.store.head(),
        [{"id": "spec", "ops": [{"op": "put", "record": spec}]}],
        "owner",
        "change",
    )
    assert any(r["changed"] for r in c.get("/v1/impacts/" + art["id"]).json()["inputs"])
    assert a["Antennae"]["editorial"] == "proposed"


def test_rules_and_scenarios(tern):
    c, room, revs = tern
    a = aliases(room.store.state().values())
    params = {
        "register": a["License"]["id"],
        "benches": {a["Guild"]["id"]: 1, a["NightSchool"]["id"]: 1},
        "rate": 2,
    }
    for branch, expected in [("main", "2"), ("Open Kiln", "4")]:
        h = room.store.head(branch)
        r = c.post("/v1/scenarios", json={"branch": branch, "parameters": params}).json()
        assert r["output"]["amount"] == expected and "political response" in r["unchecked"]
        assert room.store.head(branch) == h
    assert c.post("/v1/scenarios", json={"parameters": {}}).json()["status"] == "unknown"
    report = c.post("/v1/checks", json={"branch": "Open Kiln"}).json()
    assert any(r["status"] == "pass" and a["Rule"]["id"] == r["rule"] for r in report["results"])
    assert all(r["status"] != "fail" for r in report["results"])


def test_custom_schema_model_and_extension(empty):
    c, room = empty
    records = [
        {"id": "type", "kind": "TypeDef", "fields": {"temp": {"type": "number"}}},
        {"id": "place", "kind": "Entity", "types": ["type"], "title": "Warm floor", "temp": 3},
        {
            "id": "renderer",
            "kind": "Extension",
            "contract": "worldroom.view/1",
            "select": {"kind": "Entity", "fields": ["title", "temp"]},
        },
        {
            "id": "model",
            "kind": "ScenarioModel",
            "parameters": {"staff": {"unit": "people"}, "capacity": {"unit": "cycles"}},
            "outputs": {
                "load": {"op": "multiply", "args": [{"param": "staff"}, {"param": "capacity"}]}
            },
        },
    ]

    def commit(rows):
        return c.post(
            "/v1/commits",
            json={
                "expectedHead": room.store.head(),
                "key": str(uuid.uuid4()),
                "items": [{"id": "change", "ops": [{"op": "put", "record": r} for r in rows]}],
            },
        )

    assert commit(records).status_code == 200
    assert c.get("/v1/extensions/renderer/view").json()["rows"] == [
        {"title": "Warm floor", "temp": 3}
    ]
    assert commit([{**records[0], "fields": {"temp": {"type": "text"}}}]).status_code == 422
    scenario = c.post(
        "/v1/scenarios",
        json={"parameters": {"model": "model", "values": {"staff": 2, "capacity": 3}}},
    ).json()
    assert scenario["output"]["load"]["amount"] == "6"
