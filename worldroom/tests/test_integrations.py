import asyncio
import base64
import io
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socket
import sys
import threading
import time

from fastapi.testclient import TestClient
import pytest
import uvicorn

from world.api import create_app
from world.integrations import providers
from world.storage import Store


@pytest.fixture
def integrated(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDROOM_CONFIG_DIR", str(tmp_path / "credentials"))
    store = Store(tmp_path / "world")
    origin = "http://127.0.0.1:19841"
    app = create_app(store, origin, "fixture-ticket")
    client = TestClient(app, base_url=origin, headers={"Origin": origin})
    client.headers["X-CSRF-Token"] = client.post("/v1/session", json={"token": "fixture-ticket"}).json()[
        "csrf"
    ]
    ops = [
        {
            "op": "put",
            "record": {
                "id": "fixture-ships",
                "kind": "Claim",
                "title": "Spaceships exist",
                "visibility": "public",
            },
        },
        {
            "op": "put",
            "record": {
                "id": "secret-coil",
                "kind": "Claim",
                "title": "Author-only reserve coil",
                "visibility": "author",
            },
        },
    ]
    r = client.post(
        "/v1/commits",
        json={
            "branch": "main",
            "expectedHead": store.head(),
            "key": "capture",
            "items": [{"id": "ships", "ops": ops, "reads": {}, "requires": []}],
            "message": "capture",
        },
    )
    assert r.status_code == 200, r.text
    with client:
        yield store, client


def grant(c, **fields):
    res = c.post(
        "/v1/agent/grants",
        json={"branch": "main", "actions": ["context", "read"], "view": "author", **fields},
    )
    assert res.status_code == 200, res.text
    p = res.json()
    return p, {"Authorization": "Bearer " + p["token"]}


def test_scoped_bridge_and_revocation(integrated):
    store, c = integrated
    p, h = grant(c, view="player", maxCalls=3)
    res = c.post("/v1/agent/context", json={"task": "spaceships"}, headers=h).json()
    assert "secret-coil" not in json.dumps(res)
    assert res["revision"] != store.head() and res["records"][0]["id"] != "fixture-ships"
    assert c.post("/v1/agent/read", json={"id": "secret-coil"}, headers=h).status_code == 404
    assert c.post("/v1/agent/proposals", json={}, headers=h).status_code == 403
    assert c.post("/v1/agent/read", json={"id": res["records"][0]["id"]}, headers=h).status_code == 200
    traces = c.get("/v1/agent/grants/" + p["id"] + "/calls").json()["calls"]
    assert any(
        step.get("outcome") == "returned" and step["references"].get("contextReceipt") for step in traces
    )
    assert p["token"] not in json.dumps(traces)
    assert c.post("/v1/agent/context", json={"task": "ships"}, headers=h).status_code == 429
    assert c.delete("/v1/agent/grants/" + p["id"]).status_code == 200
    assert c.get("/v1/agent/tools", headers=h).status_code == 401
    assert all("token" not in q for q in c.get("/v1/agent/grants").json()["grants"])
    assert p["token"].encode() not in store.archive()


@pytest.mark.parametrize("view", ["reader", "gm", "developer", "collaborator", "player"])
def test_non_author_grants_are_projected_and_queue_private_suggestions(integrated, view):
    store, client = integrated
    _, credential = grant(client, view=view, actions=["context", "read", "propose"])
    for action in ("apply", "research"):
        denied = client.post("/v1/agent/grants", json={"view": view, "actions": ["context", action]})
        assert denied.status_code == 422
    packet = client.post("/v1/agent/context", json={"task": "spaceships"}, headers=credential).json()
    assert packet["revision"] != store.head()
    assert packet["records"] and "secret-coil" not in json.dumps(packet)
    assert client.post("/v1/agent/read", json={"id": "secret-coil"}, headers=credential).status_code == 404
    before = store.head()

    def submit(target, key):
        body = {
            "baseRev": packet["revision"],
            "context": packet["contextReceipt"],
            "key": key,
            "items": [{"id": "note", "ops": [{"op": "delete", "id": target}]}],
        }
        return client.post("/v1/agent/proposals", headers=credential, json=body)

    for target in ("secret-coil", "a-missing-object"):
        reply = submit(target, target)
        assert reply.status_code == 200 and reply.json() == {"state": "queued_for_review"}
    assert store.head() == before and "secret-coil" in store.state()
    pending = client.get("/v1/state").json()["proposals"]
    assert len(pending) == 2
    for proposal in pending:
        rec = proposal["items"][0]["ops"][0]["record"]
        assert (rec["kind"], rec["visibility"], rec["editorial"]) == ("Document", "author", "proposed")
        assert rec["refs"] == ["fixture-ships"]


def test_agent_stale_reads_and_experiment(integrated):
    store, c = integrated
    _, h = grant(c, actions=["context", "propose"])
    pack = c.post("/v1/agent/context", json={"task": "spaceships"}, headers=h).json()
    base = store.head()
    r = store.state()["fixture-ships"]
    change = {
        "id": "ship-edit",
        "ops": [{"op": "put", "record": {**r, "title": "Spaceships exist on the coast"}}],
        "requires": [],
        "reads": {},
    }
    store.commit("main", base, [change], "owner", "edit")
    write = {
        "id": "option",
        "ops": [
            {
                "op": "put",
                "record": {"id": "candidate", "kind": "Question", "title": "What does steam suggest?"},
            }
        ],
        "reads": {},
        "requires": [],
    }
    proposal = {
        "baseRev": base,
        "key": "suggest",
        "title": "Clarify the analogy",
        "contextReceipt": pack["contextReceipt"],
        "items": [write],
    }
    res = c.post("/v1/agent/proposals", headers=h, json=proposal)
    assert res.status_code == 200, res.text
    assert res.json()["freshness"] == "stale"
    assert "fixture-ships" in res.json()["items"][0]["changed"]
    assert c.post("/v1/agent/proposals", headers=h, json=proposal).json()["id"] == res.json()["id"]
    assert c.post("/v1/agent/apply", headers=h, json={}).status_code == 403
    store.fork("experiment", store.head())
    _, hx = grant(c, actions=["context", "apply"], branch="experiment")
    packet = c.post("/v1/agent/context", headers=hx, json={"task": "Explore a venue"}).json()
    draft = {
        "id": "exp-draft",
        "kind": "Document",
        "title": "Open Kiln",
        "editorial": "proposed",
        "visibility": "author",
    }
    call = {
        "expectedHead": packet["revision"],
        "contextReceipt": packet["contextReceipt"],
        "title": "Try a workshop",
        "key": "try-a-workshop",
        "ops": [{"op": "put", "record": draft}],
    }
    invalid = {**call, "ops": [{"op": "put", "record": {**draft, "editorial": "accepted"}}]}
    assert c.post("/v1/agent/apply", headers=hx, json=invalid).status_code == 403
    assert c.post("/v1/agent/apply", headers=hx, json={**call, "branch": "main"}).status_code == 403
    assert c.post("/v1/agent/apply", headers=hx, json=call).status_code == 200
    assert "exp-draft" in store.state("experiment") and "exp-draft" not in store.state("main")


def test_v1_envelope_cursor_reveal_track_and_named_action(integrated):
    store, client = integrated
    edits = [
        {
            "op": "put",
            "record": {
                "id": "note-" + str(i),
                "kind": "Document",
                "title": "Ship notebook",
                "refs": ["fixture-ships"],
                "visibility": "public",
                "reveal": {"tracks": {"players": 1, "afterword": 4}},
            },
        }
        for i in range(3)
    ]
    store.commit("main", store.head(), [{"id": "notes", "ops": edits}], "owner", "notebooks")
    _, author = grant(client, actions=["read", "context", "propose"])
    base = store.head()
    initial = client.post(
        "/v1/agent/read", headers=author, json={"id": "fixture-ships", "limit": 1, "revision": base}
    ).json()
    assert initial["cursor"] and initial["backlinks"] == ["note-0"]
    query = {"id": "fixture-ships", "limit": 1, "revision": base, "cursor": initial["cursor"]}
    assert client.post("/v1/agent/read", json=query, headers=author).json()["backlinks"] == ["note-1"]
    assert client.post("/v1/agent/read", json={**query, "id": "note-0"}, headers=author).status_code == 409
    assert (
        client.post(
            "/v1/agent/context",
            json={"task": "previously rejected proposals", "history": True},
            headers=author,
        ).status_code
        == 403
    )
    scope = {
        "method": "context.build",
        "version": 1,
        "project": store.project_id,
        "branch": "main",
        "focus": ["fixture-ships"],
        "limit": 4,
        "budget": 4000,
        "task": "ships",
    }
    packet = client.post("/v1/agent/context", headers=author, json=scope).json()
    assert packet["project"] == store.project_id and packet["revision"] == base
    item = {
        "id": "prose",
        "action": "assertion.propose",
        "args": {"record": {"id": "draft-analogy", "kind": "Question", "title": "Which aspect of steam?"}},
        "requires": [],
        "reads": ["fixture-ships@" + store.state()["fixture-ships"]["version"]],
    }
    payload = {
        "method": "changes.propose",
        "version": 1,
        "project": store.project_id,
        "branch": "main",
        "baseRev": base,
        "key": "v1-proposal",
        "context": packet["contextReceipt"],
        "items": [item],
    }
    reply = client.post("/v1/agent/proposals", headers=author, json=payload)
    assert reply.status_code == 200, reply.text
    assert (
        reply.json()["headAdvanced"] is False
        and reply.json()["basis"] == base
        and reply.json()["proposalVersion"]
    )
    assert (
        client.post(
            "/v1/agent/proposals", headers=author, json={**payload, "project": "other-project"}
        ).status_code
        == 403
    )
    assert client.post("/v1/agent/context", headers=author, json={**scope, "version": 2}).status_code == 400
    _, restricted = grant(client, view="player", revealTrack="afterword")
    public = client.post("/v1/agent/context", headers=restricted, json={"task": "Ship notebook"}).json()
    assert "Ship notebook" not in json.dumps(public["records"])
    assert (
        client.post(
            "/v1/agent/context", headers=restricted, json={"task": "Ship notebook", "revealTrack": "players"}
        ).status_code
        == 403
    )


@pytest.mark.parametrize("provider", ["anthropic", "ollama"])
def test_native_tool_wire_cannot_resolve_unseen_ids(provider, monkeypatch):
    seen = []
    events = []

    def endpoint(spec, path, body, cancelled):
        seen.append((path, body))
        if len(seen) == 1:
            if provider == "anthropic":
                return {
                    "content": [
                        {"type": "tool_use", "id": "c1", "name": "read_evidence", "input": {"id": "absent"}}
                    ],
                    "usage": {"input_tokens": 8},
                }
            return {
                "done": True,
                "message": {
                    "tool_calls": [{"function": {"name": "read_evidence", "arguments": {"id": "absent"}}}]
                },
            }
        assert "unavailable" in json.dumps(body["messages"]) and "secret value" not in json.dumps(body)
        if provider == "anthropic":
            return {"content": [{"type": "text", "text": "Uncertain."}], "usage": {"output_tokens": 5}}
        return {"done": True, "message": {"content": "Uncertain."}, "eval_count": 4}

    monkeypatch.setattr(providers, "_json_post", endpoint)
    spec = {"provider": provider, "model": "synthetic", "task": "Check an item", "maxOutputTokens": 96}
    result = providers.lookup_run(
        spec,
        {"records": [{"id": "visible", "kind": "Claim", "title": "Ship", "text": "Spaceships exist"}]},
        lambda: False,
        events.append,
    )
    assert result["text"] == "Uncertain." and len(seen) == 2 and len(result["usage"]["calls"]) == 2
    assert events == ["read_evidence · unavailable"] and "tools" not in seen[1][1]


def test_recipient_binding_and_negotiated_fallback(integrated, monkeypatch):
    store, c = integrated
    feature = {name: "unknown" for name in providers.FEATURES}
    feature["structured"] = "unsupported"
    monkeypatch.setattr(
        providers,
        "probe",
        lambda provider, model, origin: {
            "declared": feature,
            "observed": {},
            "checkedAt": int(time.time()),
            "modelRevision": "fixture-model-version",
        },
    )
    target = {"provider": "ollama", "model": "small-model", "endpoint": "http://127.0.0.1:19833"}
    response = c.post("/v1/ai/probe", json=target)
    assert response.status_code == 200
    spec = {
        "operation": "investigate",
        "task": "Question the guild's influence",
        "view": "author",
        "rev": store.head(),
    }
    preview = c.post("/v1/ai/preview", json={**spec, **target}).json()
    assert preview["recipient"] == target
    call = {**spec, **target, "expectedDigest": preview["digest"], "allowEgress": True}
    assert c.post("/v1/ai/jobs", json={**call, "model": "other"}).status_code == 409
    assert c.post("/v1/ai/jobs", json={**call, "endpoint": "http://127.0.0.1:19834"}).status_code == 409
    assert c.post("/v1/ai/jobs", json=call).status_code == 422


def test_unknown_provider_completion_requires_fresh_authorization(integrated, monkeypatch):
    store, c = integrated
    dispatches = []

    def interrupted(spec, packet, observe, cancelled):
        dispatches.append(spec["model"])
        if len(dispatches) == 1:
            raise providers.ProviderFailure("connection lost after submission", uncertain=True)
        return {"text": "A surviving alternative", "usage": {"input": 10, "output": 3}}

    monkeypatch.setattr(providers, "generate", interrupted)
    target = {"provider": "ollama", "model": "fixture"}
    scope = {"branch": "main", "rev": store.head(), "view": "author", "task": "Describe ships."}

    def new():
        return {
            **scope,
            **target,
            "expectedDigest": c.post("/v1/ai/preview", json={**scope, **target}).json()["digest"],
            "allowEgress": True,
        }

    def done(jid):
        for _ in range(80):
            entry = c.get("/v1/ai/jobs/" + jid).json()
            if entry["state"] not in ("queued", "running"):
                return entry
            time.sleep(0.025)
        pytest.fail("fixture job failed to stop")

    first = new()
    entry = done(c.post("/v1/ai/jobs", json=first).json()["id"])
    assert entry["state"] == "paused" and entry["usageUnknown"]
    assert c.post("/v1/ai/jobs", json=first).json()["id"] == entry["id"] and dispatches == ["fixture"]
    resume = {**new(), "resumeFrom": entry["id"]}
    assert c.post("/v1/ai/jobs", json=resume).status_code == 409
    rerun = c.post("/v1/ai/jobs", json={**resume, "acceptPossibleDuplicateCharge": True}).json()
    result = done(rerun["id"])
    assert result["state"] == "awaiting_review" and len(dispatches) == 2
    assert c.get("/v1/ai/jobs/" + rerun["id"], params={"after": result["nextSequence"]}).json()["steps"] == []
    assert store.head() == scope["rev"]


def test_empty_provider_output_cannot_be_proposed(integrated, monkeypatch):
    store, client = integrated
    revision = store.head()
    scope = {
        "provider": "ollama",
        "model": "fixture",
        "branch": "main",
        "view": "author",
        "rev": revision,
        "task": "Describe ships.",
    }
    monkeypatch.setattr(providers, "generate", lambda *args: {"text": "", "usage": {"output": 1}})
    preview = client.post("/v1/ai/preview", json=scope).json()
    job = client.post(
        "/v1/ai/jobs", json={**scope, "allowEgress": True, "expectedDigest": preview["digest"]}
    ).json()
    path = "/v1/ai/jobs/" + job["id"]
    for _ in range(80):
        state = client.get(path).json()
        if state["state"] not in {"queued", "running"}:
            break
        time.sleep(0.025)
    assert state["state"] == "failed" and state["result"]["usage"] == {"output": 1}
    assert client.post(path + "/propose", json={}).status_code == 409 and store.head() == revision


def test_delegation_preserves_decisions_and_disclosure(integrated):
    store, client = integrated
    store.fork("trial", store.head())
    _, credential = grant(client, branch="trial", actions=["context", "apply"])
    context = client.post("/v1/agent/context", headers=credential, json={"task": "Explore ships"}).json()
    ship = store.state("trial")["fixture-ships"]

    def apply(target, key, cred=credential, packet=context):
        return client.post(
            "/v1/agent/apply",
            headers=cred,
            json={
                "expectedHead": packet["revision"],
                "contextReceipt": packet["contextReceipt"],
                "title": "Explore ship design",
                "key": key,
                "ops": [{"op": "put", "record": target}],
            },
        )

    assert apply({**ship, "title": "Assigned by agent"}, "overwrite").status_code == 403
    tentative = {**ship, "title": "A trial option", "visibility": "author", "editorial": "proposed"}
    assert apply({**tentative, "approvedExtract": True}, "approve").status_code == 403
    assert apply({**tentative, "kind": "Question"}, "reclassify").status_code == 403
    assert apply(tentative, "draft").status_code == 200
    assert store.state()["fixture-ships"]["visibility"] == "public"
    assert store.state("trial")["fixture-ships"]["editorial"] == "proposed"

    _, bounded = grant(client, actions=["context", "apply"], allowedIds=["fixture-ships"])

    def current():
        return client.post("/v1/agent/context", headers=bounded, json={"task": "Link evidence"}).json()

    assert apply({**ship, "refs": ["secret-coil"]}, "add-link", bounded, current()).status_code == 200
    updated = store.state()["fixture-ships"]
    assert apply({**updated, "refs": []}, "strip-reference", bounded, current()).status_code == 403
    assert store.state()["fixture-ships"]["refs"] == ["secret-coil"]


def test_discovery_follows_installation_and_refuses_impostor(integrated):
    from world.integrations.policy import Grants, paired_profile
    from world.integrations.bridge import Broker

    store, client = integrated
    g, _ = grant(client)
    instance = Grants(store).instance
    paired_profile("test-project", (instance, g["id"]))
    Grants(store, "http://127.0.0.1:19852")
    assert paired_profile("test-project") == (instance, g["id"], "http://127.0.0.1:19852")
    got_headers = []

    class OtherService(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def do_GET(self):
            got_headers.append(self.headers.get("Authorization"))
            raw = json.dumps({"instance": instance, "proof": "0" * 64}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), OtherService)
    listener = threading.Thread(target=server.serve_forever, daemon=True)
    listener.start()
    try:
        with pytest.raises(ValueError, match="proof"):
            Broker(f"http://127.0.0.1:{server.server_port}", g["token"], instance).call("/v1/agent/tools")
        assert got_headers == [None]
    finally:
        server.shutdown()
        server.server_close()
        listener.join(2)


def test_options_require_allowed_evidence_and_independent_choices():
    packet = {"records": [{"id": "ships"}]}
    good = {
        "options": [
            {"label": "Access", "interpretation": "Some ships may be scarce.", "evidence": ["ships"]},
            {"label": "Materials", "interpretation": "Steam may suggest a visual motif.", "evidence": []},
        ]
    }
    assert providers.validated_options(good, packet) == good
    good["options"][0]["evidence"] = ["private-from-another-view"]
    with pytest.raises(ValueError, match="evidence"):
        providers.validated_options(good, packet)


def test_scoped_research_becomes_unaccepted_source_proposal(integrated, monkeypatch):
    import world.integrations as integration

    store, c = integrated
    _, h = grant(
        c, actions=["context", "propose", "research"], allowHosts=["example.org"], maxResearchBytes=512
    )
    pack = c.post("/v1/agent/context", headers=h, json={"task": "Look up a folklore source."}).json()
    before = store.head()
    body = {
        "url": "https://other.invalid/page",
        "title": "Collection history",
        "key": "wrong-source",
        "baseRev": before,
        "contextReceipt": pack["contextReceipt"],
    }
    assert c.post("/v1/agent/research", headers=h, json=body).status_code == 403
    calls = []

    def fake_fetch(s, url, hosts, title, limit):
        assert hosts == ["example.org"] and limit == 512
        calls.append(url)
        return {
            "id": "source-translation",
            "kind": "Source",
            "title": title,
            "text": "A fictional note.",
            "blob": s.stage_blob(b"A fictional note."),
            "locator": url,
            "originalBytes": 17,
            "rights": "unknown",
            "visibility": "author",
        }

    monkeypatch.setattr(integration, "fetch_source", fake_fetch)
    body.update(key="capture-page", url="https://example.org/page")
    one = c.post("/v1/agent/research", headers=h, json=body)
    assert one.status_code == 200, one.text
    assert c.post("/v1/agent/research", headers=h, json=body).json() == one.json()
    assert len(calls) == 1 and store.head() == before and "source-translation" not in store.state()
    assert c.post("/v1/agent/research", headers=h, json={**body, "title": "Changed title"}).status_code == 409


def test_consent_job_idempotency_cancellation(integrated, monkeypatch):
    store, c = integrated
    entered, finished = threading.Event(), threading.Event()

    def stub(spec, packet, observe, is_cancelled):
        assert spec["provider"] == "ollama" and "secret-coil" not in json.dumps(packet)
        entered.set()
        for _ in range(80):
            if is_cancelled():
                break
            time.sleep(0.025)
        finished.set()
        return {"text": "unreviewed late result", "usage": {}}

    monkeypatch.setattr(providers, "generate", stub)
    spec = {"view": "player", "reveal": 1, "branch": "main", "rev": store.head(), "task": "Ask about ships"}
    preview = c.post("/v1/ai/preview", json=spec).json()
    body = {**spec, "model": "test", "provider": "ollama", "expectedDigest": preview["digest"]}
    assert c.post("/v1/ai/jobs", json=body).status_code == 403
    body["allowEgress"] = True
    assert c.post("/v1/ai/jobs", json={**body, "task": "mismatched"}).status_code == 409
    started = c.post("/v1/ai/jobs", json=body)
    assert started.status_code == 200, started.text
    jid = started.json()["id"]
    assert entered.wait(1)
    assert c.post("/v1/ai/jobs", json=body).json()["id"] == jid
    assert c.post("/v1/ai/jobs", json={**body, "model": "another"}).status_code == 409
    assert c.post("/v1/ai/jobs/" + jid + "/cancel").json()["state"] == "cancelled"
    assert finished.wait(2)
    j = c.get("/v1/ai/jobs/" + jid).json()
    assert j["state"] == "cancelled" and "result" not in j
    assert store.head() == spec["rev"]
    assert (
        c.post(
            "/v1/ai/probe", json={"provider": "openai", "model": "test", "endpoint": "https://other.invalid"}
        ).status_code
        == 422
    )


def test_investigation_binds_evidence_without_promoting_hypothesis(integrated, monkeypatch):
    store, client = integrated
    revision = store.head()
    finding = {
        "hypothesis": "Ferry traffic could change.",
        "uncertainty": "Fleet use is unresolved.",
        "assumptions": ["Pilots have routes."],
        "unchecked": ["No route survey."],
        "evidence": ["fixture-ships"],
    }
    packet = {"records": [{"id": "fixture-ships", "version": "evidence-version"}]}
    assert providers.validated_finding(finding, packet)["evidenceVersions"] == {
        "fixture-ships": "evidence-version"
    }
    assert providers.validated_finding({**finding, "evidence": []}, packet)["support"] == "unsupported"
    with pytest.raises(ValueError):
        providers.validated_finding({**finding, "evidence": ["unknown-id"]}, packet)

    def fake_response(spec, packet, observe, is_cancelled):
        assert spec["operation"] == "investigate"
        return {"text": json.dumps(finding), "usage": {"input": 10, "output": 20}}

    monkeypatch.setattr(providers, "generate", fake_response)
    spec = {
        "branch": "main",
        "view": "author",
        "rev": revision,
        "task": "Explore the effect of spaceships.",
        "operation": "investigate",
        "focus": ["fixture-ships"],
        "maxRecords": 1,
    }
    preview = client.post("/v1/ai/preview", json=spec).json()
    run = client.post(
        "/v1/ai/jobs",
        json={
            **spec,
            "expectedDigest": preview["digest"],
            "provider": "ollama",
            "model": "test",
            "allowEgress": True,
        },
    )
    assert run.status_code == 200, run.text
    route = "/v1/ai/jobs/" + run.json()["id"]
    for _ in range(100):
        result = client.get(route).json()
        if result["state"] not in {"queued", "running"}:
            break
        time.sleep(0.025)
    assert result["state"] == "awaiting_review"
    proposal = client.post(route + "/propose", json={"title": "Ferry traffic"})
    assert proposal.status_code == 200, proposal.text
    draft = proposal.json()["items"][0]["ops"][0]["record"]
    assert (draft["kind"], draft["mode"], draft["inputRevision"]) == ("Finding", "hypothesis", revision)
    assert draft["evidenceVersions"] == {"fixture-ships": store.state()["fixture-ships"]["version"]}
    assert store.head() == revision


def test_multimodal_and_tools_use_only_consented_material(integrated, monkeypatch):
    """Local fixture HTTP endpoint exercises provider wire formats, never a cloud account."""
    from PIL import Image, PngImagePlugin

    store, c = integrated
    metadata = PngImagePlugin.PngInfo()
    metadata.add_text("secret", "fixture-private-metadata")
    buf = io.BytesIO()
    Image.new("RGB", (4, 3), "blue").save(buf, "PNG", pnginfo=metadata)
    original = buf.getvalue()
    asset = {
        "id": "approved-art",
        "kind": "Asset",
        "title": "A concept",
        "blob": store.stage_blob(original),
        "visibility": "public",
        "approvedRendition": True,
    }
    store.commit(
        "main",
        store.head(),
        [{"id": "art", "ops": [{"op": "put", "record": asset}], "requires": [], "reads": {}}],
        "owner",
        "add-art",
    )
    state = c.get("/v1/state?view=player").json()
    visible_art = next(r for r in state["records"] if r["kind"] == "Asset")
    seen = []

    class FixtureEndpoint(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append((self.path, body))
            if self.path == "/v1/images/generations":
                data = {
                    "data": [{"b64_json": base64.b64encode(original).decode()}],
                    "usage": {"total_tokens": 12},
                }
            elif self.path == "/v1/embeddings":
                data = {
                    "data": [
                        {"index": i, "embedding": [float(i + 1), 1.0]} for i in range(len(body["input"]))
                    ]
                }
            elif "tools" in body:
                data = {
                    "status": "completed",
                    "output": [
                        {
                            "type": "function_call",
                            "name": "read_evidence",
                            "call_id": "c1",
                            "arguments": json.dumps({"id": "secret-coil"}),
                        }
                    ],
                }
            elif body.get("stream"):
                pic = body["input"][0]["content"][1]["image_url"]
                assert b"fixture-private-metadata" not in base64.b64decode(pic.split(",")[1])
                parts = [
                    {"type": "response.output_text.delta", "delta": "The sketch has an incidental feature."},
                    {
                        "type": "response.completed",
                        "response": {"usage": {"input_tokens": 20, "output_tokens": 5}},
                    },
                ]
                stream = b"".join(b"data: " + json.dumps(p).encode() + b"\n\n" for p in parts)
                self.send_response(200)
                self.send_header("Content-Length", str(len(stream)))
                self.end_headers()
                self.wfile.write(stream)
                return
            else:
                assert json.loads(body["input"][-1]["output"]) == {"status": "unavailable"}
                data = {
                    "status": "completed",
                    "output": [
                        {"type": "message", "content": [{"type": "output_text", "text": "Undecided."}]}
                    ],
                }
            raw = json.dumps(data).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    local = ThreadingHTTPServer(("127.0.0.1", 0), FixtureEndpoint)
    listener = threading.Thread(target=local.serve_forever, daemon=True)
    listener.start()
    original_request = providers._request

    def redirect(origin, *args, **kw):
        assert origin == "https://api.openai.com"
        return original_request(f"http://127.0.0.1:{local.server_port}", *args, **kw)

    monkeypatch.setattr(providers, "_request", redirect)
    monkeypatch.setenv("OPENAI_API_KEY", "synthetic-test-only")

    def run(mode, **extra):
        scope = {
            "operation": mode,
            "branch": "main",
            "rev": store.head(),
            "view": "player",
            "reveal": 1,
            "task": "Consider public details.",
            **extra,
        }
        preview = c.post("/v1/ai/preview", json=scope)
        assert preview.status_code == 200, preview.text
        packet = preview.json()
        job = c.post(
            "/v1/ai/jobs",
            json={
                **scope,
                "provider": "openai",
                "model": "fixture",
                "expectedDigest": packet["digest"],
                "allowEgress": True,
            },
        )
        assert job.status_code == 200, job.text
        jid = job.json()["id"]
        end = time.time() + 10
        while time.time() < end:
            j = c.get("/v1/ai/jobs/" + jid).json()
            if j["state"] not in {"queued", "running"}:
                break
            time.sleep(0.025)
        assert j["state"] in {"completed", "awaiting_review"}, j
        return packet, j

    try:
        before = store.head()
        packet, j = run("vision", assetId=visible_art["id"], region=[0, 0, 0.5, 0.5], rev=state["revision"])
        assert packet["attachments"][0]["sha256"] == j["attachmentReceipt"]["sha256"]
        assert j["result"]["usage"]["output_tokens"] == 5
        prop = c.post("/v1/ai/jobs/" + j["id"] + "/propose", json={"title": "Swatch corner"})
        assert prop.status_code == 200, prop.text
        observed = prop.json()["items"][0]["ops"][0]["record"]
        assert observed["kind"] == "TraitObservation" and observed["refs"] == ["approved-art"]
        assert observed["basisVersion"] == store.state()["approved-art"]["version"] and observed[
            "region"
        ] == [0, 0, 0.5, 0.5]
        frozen = c.get("/v1/ai/jobs/" + j["id"]).json()
        assert frozen["assetId"] == visible_art["id"] and all(
            e["id"] != "approved-art" for e in frozen["evidence"]
        )
        assert (
            c.post(
                "/v1/ai/preview",
                json={"task": "look", "operation": "vision", "view": "player", "assetId": "secret-coil"},
            ).status_code
            == 404
        )
        _, j = run("tools")
        assert any("unavailable" in step["stage"] for step in j["steps"])
        _, j = run("embeddings")
        assert {hit["id"] for hit in j["result"]["matches"]} <= {r["id"] for r in state["records"]}
        assert (store.path / "cache/vectors.sqlite").is_file()
        ref = j["result"]["matches"][0]["id"]
        related = c.get("/v1/ai/jobs/" + j["id"] + "/related", params={"id": ref}).json()
        assert {r["id"] for r in related["matches"]} == {r["id"] for r in state["records"] if r["id"] != ref}
        assert c.get("/v1/ai/jobs/" + j["id"] + "/related", params={"id": "secret-coil"}).status_code == 404
        # A grant to read cannot silently approve artwork or amend a physical trait.
        _, j = run("image", view="author")
        data = c.get("/v1/ai/jobs/" + j["id"] + "/image").content
        assert data.startswith(b"\x89PNG") and b"fixture-private-metadata" not in data
        prop = c.post("/v1/ai/jobs/" + j["id"] + "/propose", json={"title": "Concept study"})
        assert prop.status_code == 200, prop.text
        records = [op["record"] for op in prop.json()["items"][0]["ops"]]
        assert {r["kind"] for r in records} == {"Asset", "DesignSpec"}
        assert next(r for r in records if r["kind"] == "Asset")["approvedRendition"] is False
        assert store.head() == before
    finally:
        local.shutdown()
        local.server_close()
        listener.join(2)


@pytest.mark.parametrize(
    "mode,revision", [("legacy", "2025-11-25"), ("2026-07-28", "2026-07-28")]
)
def test_real_stdio_eras(tmp_path, monkeypatch, mode, revision):
    """Genuine MCP SDK client/server over pipes; no external model is involved."""
    from mcp.client.client import Client
    from mcp.client.stdio import StdioServerParameters, stdio_client

    monkeypatch.setenv("WORLDROOM_CONFIG_DIR", str(tmp_path / "private"))
    store = Store(tmp_path / "p")
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
    app = create_app(store, origin, "wire-ticket")
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    runner = threading.Thread(
        target=server.run, kwargs={"sockets": [sock]}, daemon=True
    )
    runner.start()
    try:
        for _ in range(100):
            if server.started:
                break
            time.sleep(0.025)
        with TestClient(app, base_url=origin, headers={"Origin": origin}) as c:
            c.headers["X-CSRF-Token"] = c.post(
                "/v1/session", json={"token": "wire-ticket"}
            ).json()["csrf"]
            g, _ = grant(c)
        params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "world.integrations.bridge", "--url", origin],
            env={
                "WORLDROOM_GRANT": g["token"],
                "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src"),
            },
        )

        async def run():
            async with Client(stdio_client(params), mode=mode) as model_client:
                assert model_client.protocol_version == revision
                names = {tool.name for tool in (await model_client.list_tools()).tools}
                assert names == {
                    "context_build",
                    "world_read",
                    "world_capabilities",
                    "world_search",
                    "world_neighborhood",
                    "world_timeline",
                    "world_catalog",
                }
                empty = await model_client.call_tool("world_search", {"query": "ships"})
                assert not empty.is_error and empty.structured_content["records"] == []
                reply = await model_client.call_tool(
                    "context_build", {"task": "Show ships"}
                )
                assert not reply.is_error and reply.structured_content["records"] == []

        asyncio.run(asyncio.wait_for(run(), 30))
    finally:
        server.should_exit = True
        runner.join(5)


@pytest.mark.parametrize("provider", ["openai", "anthropic"])
def test_opt_in_live_cloud_provider(integrated, provider):
    """Release gate against an actual provider. Enables one synthetic, potentially billed call.

    Set WORLDROOM_TEST_LIVE_CLOUD to the single provider name, supply its normal API key
    and WORLDROOM_TEST_OPENAI_MODEL or WORLDROOM_TEST_ANTHROPIC_MODEL. No vault discovery
    or external-agent subscription is sufficient to enable this test.
    """
    if os.environ.get("WORLDROOM_TEST_LIVE_CLOUD") != provider:
        pytest.skip("explicit per-provider billing opt-in required")
    key_setting = provider.upper() + "_API_KEY"
    model_setting = "WORLDROOM_TEST_" + provider.upper() + "_MODEL"
    assert os.environ.get(key_setting) and os.environ.get(
        model_setting
    ), "supply the provider key and selected model"
    store, client = integrated
    revision = store.head()
    scope = {
        "branch": "main",
        "view": "reader",
        "reveal": 1,
        "task": "Suggest one short open question about spaceships.",
    }
    preview = client.post("/v1/ai/preview", json=scope)
    assert preview.status_code == 200, preview.text
    packet = preview.json()
    assert "secret-coil" not in json.dumps(packet["packet"])
    job = client.post(
        "/v1/ai/jobs",
        json={
            **scope,
            "provider": provider,
            "model": os.environ[model_setting],
            "expectedDigest": packet["digest"],
            "allowEgress": True,
            "maxOutputTokens": 512,
            "maxInputBytes": 16_000,
            "maxSeconds": 90,
            "retryLimit": 0,
        },
    )
    assert job.status_code == 200, job.text
    route = "/v1/ai/jobs/" + job.json()["id"]
    until = time.monotonic() + 92
    while time.monotonic() < until:
        entry = client.get(route).json()
        if entry["state"] not in {"queued", "running"}:
            break
        time.sleep(0.25)
    else:
        client.post(route + "/cancel")
        pytest.fail("live provider exceeded the test deadline; see the provider usage ledger")
    assert entry["state"] == "awaiting_review", entry.get("error")
    assert entry["result"]["text"].strip() and entry["result"]["usage"]
    assert entry["maxProviderCalls"] == 1 and store.head() == revision


def test_mcp_navigation_uses_the_granted_view_and_branch(integrated):
    store, client = integrated
    head = store.head()
    events = [
        {
            "id": "public-event",
            "kind": "Event",
            "title": "Spaceships arrive",
            "visibility": "public",
        },
        {
            "id": "private-event",
            "kind": "Event",
            "title": "The reserved coil",
            "visibility": "author",
        },
    ]
    store.commit(
        "main",
        head,
        [{"id": "events", "ops": [{"op": "put", "record": r} for r in events]}],
        "owner",
        "events",
    )
    _, reader = grant(client, view="reader")
    _, author = grant(client)
    caps = client.post("/v1/agent/capabilities", headers=reader, json={}).json()
    assert caps["branch"] == "published" and caps["project"] == "published"
    assert "world_search" in caps["tools"] and "audience_preview" not in caps["tools"]
    states = client.get("/v1/state?view=reader").json()["records"]
    public_event = next(r["id"] for r in states if r["title"] == "Spaceships arrive")
    for route, payload in (
        ("search", {"query": "Spaceships"}),
        ("catalog", {"kinds": ["Event"], "limit": 1}),
        ("timeline", {"limit": 1}),
        ("neighborhood", {"id": public_event}),
    ):
        res = client.post("/v1/agent/" + route, headers=reader, json=payload)
        assert res.status_code == 200 and public_event in res.text, res.text
        assert "private-event" not in res.text and "reserved coil" not in res.text
    for route in (
        "review-list",
        "audience-preview",
        "import-preview",
        "import",
        "experiment-compare",
    ):
        assert (
            client.post("/v1/agent/" + route, headers=reader, json={}).status_code
            == 403
        )
    assert (
        client.post(
            "/v1/agent/search",
            headers=reader,
            json={"query": "ships", "view": "author"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/v1/agent/catalog", headers=author, json={"branch": "ungranted"}
        ).status_code
        == 403
    )
    owner = client.post(
        "/v1/agent/neighborhood", headers=author, json={"id": "public-event"}
    )
    assert owner.status_code == 200 and "public-event" in owner.text, owner.text


def test_mcp_import_preserves_exact_bytes_and_anchors_native_candidates(integrated):
    store, c = integrated
    _, h = grant(c, actions=["context", "propose", "import", "review"])
    head = store.head()
    original = (
        b"\xef\xbb\xbf# The Crown\r\n\r\nThe harbor guild records a founding oath.\r\n"
    )
    raw = {
        "title": "Original notes",
        "format": "markdown",
        "contentBase64": base64.b64encode(original).decode(),
    }
    preview = c.post("/v1/agent/import-preview", headers=h, json={**raw, "limit": 1})
    assert preview.status_code == 200, preview.text
    first = preview.json()
    assert first["nextOffset"] == 1 and first["total"] == 2 and store.head() == head
    assert (
        c.post(
            "/v1/agent/import-preview", headers=h, json={**raw, "content": "conflict"}
        ).status_code
        == 422
    )
    chosen = first["candidates"][0]["id"]
    source = first["source"]["id"]

    def context():
        return c.post(
            "/v1/agent/context", headers=h, json={"task": "Import the chosen source."}
        ).json()

    def request(packet, key, **extra):
        return c.post(
            "/v1/agent/import",
            headers=h,
            json={
                **raw,
                "contextReceipt": packet["contextReceipt"],
                "baseRev": packet["revision"],
                "key": key,
                **extra,
            },
        )

    packet = context()
    assert request(packet, "too-soon", selected=[chosen]).status_code == 409
    draft = request(packet, "preserve")
    assert draft.status_code == 200 and not draft.json()["headAdvanced"], draft.text
    assert request(packet, "preserve").json()["proposal"] == draft.json()["proposal"]
    assert store.head() == head and not store.lookup("main", source)
    _, another = grant(c, actions=["review"])
    assert (
        c.post("/v1/agent/review-list", headers=another, json={}).json()["proposals"]
        == []
    )
    assert (
        c.post(
            "/v1/agent/review-read",
            headers=another,
            json={"id": draft.json()["proposal"]},
        ).status_code
        == 404
    )
    assert (
        c.post("/v1/agent/review-list", headers=h, json={}).json()["proposals"][0]["id"]
        == draft.json()["proposal"]
    )

    def accept(draft, key):
        p = draft.json()
        res = c.post(
            "/v1/review",
            json={
                "proposal": p["proposal"],
                "branch": "main",
                "expectedHead": store.head(),
                "key": key,
                "accept": p["items"],
                "reject": [],
            },
        )
        assert res.status_code == 200, res.text

    accept(draft, "owner-accept-source")
    record = store.lookup("main", source)
    assert record["visibility"] == "author" and store.blob(record["blob"]) == original
    excerpt = c.post(
        "/v1/agent/source-excerpt", headers=h, json={"id": source, "length": 11}
    ).json()
    assert (
        excerpt["text"] == "# The Crown"
        and excerpt["anchor"]["version"] == record["version"]
    )
    packet = context()
    interpretation = request(packet, "transcribe", selected=[chosen])
    assert interpretation.status_code == 200, interpretation.text
    test = c.post(
        "/v1/agent/review-read",
        headers=h,
        json={
            "id": interpretation.json()["proposal"],
            "selected": [chosen],
        },
    )
    assert test.status_code == 200 and test.json()["canAccept"], test.text
    guard = test.json()["items"][0]
    assert guard["reads"][guard["operations"][0]["id"]] is None
    accept(interpretation, "owner-accept-block")
    block = next(r for r in store.state().values() if r["kind"] == "Block")
    assert block["anchors"][0]["quote"] == "# The Crown"
    assert (
        block["anchors"][0]["sourceId"] == record["id"]
        and block["anchors"][0]["version"] == record["version"]
    )
    coverage = c.post("/v1/agent/source-coverage", headers=h, json={"id": source})
    assert (
        coverage.status_code == 200 and coverage.json()["transcribedCharacters"] == 11
    ), coverage.text
    assert coverage.json()["interpretedCharacters"] == 0
    store.commit(
        "main",
        store.head(),
        [
            {
                "id": "owner-edit",
                "ops": [
                    {"op": "put", "record": {**block, "text": "Author revision."}},
                ],
            }
        ],
        "owner",
        "edit-imported-block",
    )
    duplicate = request(context(), "repeat-after-edit", selected=[chosen])
    assert (
        duplicate.status_code == 409
        and store.lookup("main", block["id"])["text"] == "Author revision."
    )
    check = c.post("/v1/agent/check", headers=h, json={})
    assert check.status_code == 200 and check.json()["type"] == "deterministic"
    assert c.get("/v1/reports").json()["checks"] == []
    assert c.post("/v1/withdraw", json={"id": source}).status_code == 200
    assert (
        c.post("/v1/agent/source-excerpt", headers=h, json={"id": source}).status_code
        == 404
    )


def test_mcp_audience_and_comparison_require_explicit_scope_and_never_adopt(integrated):
    store, c = integrated
    base = store.head()
    store.fork("trial", base)
    store.fork("other", base)
    store.commit(
        "trial",
        base,
        [
            {
                "id": "trial-scene",
                "ops": [
                    {
                        "op": "put",
                        "record": {
                            "id": "trial-scene",
                            "kind": "Document",
                            "title": "Trial scene",
                            "visibility": "author",
                        },
                    }
                ],
            }
        ],
        "owner",
        "trial",
    )
    denied = c.post(
        "/v1/agent/grants", json={"view": "reader", "actions": ["audience"]}
    )
    assert denied.status_code == 422
    _, h = grant(c, actions=["audience", "compare"], compareBranches=["trial"])
    projected = c.post(
        "/v1/agent/audience-preview", headers=h, json={"audience": "reader"}
    )
    assert projected.status_code == 200 and "secret-coil" not in projected.text
    assert (
        c.post(
            "/v1/agent/audience-preview", headers=h, json={"audience": "author"}
        ).status_code
        == 422
    )
    cmp = c.post(
        "/v1/agent/experiment-compare", headers=h, json={"otherBranch": "trial"}
    )
    assert cmp.status_code == 200 and "Trial scene" in cmp.text, cmp.text
    pinned = c.post(
        "/v1/agent/experiment-compare", headers=h,
        json={"otherBranch": "trial", "baseline": cmp.json()["base"]},
    )
    assert pinned.status_code == 200 and pinned.json()["base"] == base
    assert (
        c.post(
            "/v1/agent/experiment-compare", headers=h, json={"otherBranch": "other"}
        ).status_code
        == 403
    )
    assert c.post("/v1/agent/apply", headers=h, json={}).status_code == 403
    assert store.head() == base and "trial-scene" not in store.state()
    assert c.post("/v1/withdraw", json={"id": "trial-scene"}).status_code == 200
    denied = c.post(
        "/v1/agent/experiment-compare", headers=h, json={"otherBranch": "trial"}
    )
    assert denied.status_code == 403 and "Trial scene" not in denied.text, denied.text
