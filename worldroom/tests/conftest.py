import pytest
from fastapi.testclient import TestClient
from world.api import create_app
from world.storage import Store

ORIGIN = "http://127.0.0.1:8413"


@pytest.fixture
def empty(tmp_path, monkeypatch):
    monkeypatch.setenv("WORLDROOM_CONFIG_DIR", str(tmp_path / "private"))
    store = Store(tmp_path / "project")
    app = create_app(store, ORIGIN, "once")
    with TestClient(app, base_url=ORIGIN, headers={"Origin": ORIGIN}) as client:
        login = client.post("/v1/session", json={"token": "once"})
        assert login.status_code == 200, login.text
        client.headers["X-CSRF-Token"] = login.json()["csrf"]
        yield client, app.state.workroom


@pytest.fixture
def tern(empty):
    client, room = empty
    result = client.post("/v1/demo", json={"expectedHead": room.store.head()})
    assert result.status_code == 200, result.text
    yield client, room, result.json()["revisions"]
