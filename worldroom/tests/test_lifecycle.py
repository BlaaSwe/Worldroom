import http.client
import json
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from world import __main__, lifecycle


def exchange(url):
    address = urlsplit(url)
    connection = http.client.HTTPConnection(address.hostname, address.port, timeout=3)
    try:
        connection.request(
            "POST",
            "/v1/session",
            json.dumps({"token": address.fragment.removeprefix("token=")}),
            {
                "Content-Type": "application/json",
                "Origin": f"{address.scheme}://{address.netloc}",
            },
        )
        result = connection.getresponse()
        return result.status, result.getheader("Set-Cookie")
    finally:
        connection.close()


def test_browser_tickets_are_short_lived_secret_bound_and_strict(monkeypatch):
    monkeypatch.setattr(time, "time", lambda: 10_000)
    token = lifecycle.issue_browser_ticket("secret")
    assert lifecycle.verify_browser_ticket("secret", token)
    assert not lifecycle.verify_browser_ticket("different-secret", token)
    assert not lifecycle.verify_browser_ticket("secret", token + "a")
    assert not lifecycle.verify_browser_ticket(
        "secret", "NaN." + token.partition(".")[2]
    )
    monkeypatch.setattr(time, "time", lambda: 10_121)
    assert not lifecycle.verify_browser_ticket("secret", token)
    with pytest.raises(ValueError):
        lifecycle.launcher_proof("secret", "!invalid nonce!")


def test_stale_registration_does_not_trust_a_reused_loopback_port(
    monkeypatch, tmp_path
):
    class UnrelatedService(BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.end_headers()
            self.wfile.write(json.dumps({"proof": "0" * 64}).encode())

    monkeypatch.setenv("WORLDROOM_RUNTIME_DIR", str(tmp_path / "registry"))
    project = tmp_path / "Different World"
    project.mkdir()
    (project / "project.sqlite").touch()
    with HTTPServer(("127.0.0.1", 0), UnrelatedService) as unrelated:
        listener = threading.Thread(target=unrelated.serve_forever, daemon=True)
        listener.start()
        try:
            lifecycle.record_world(
                project, f"http://127.0.0.1:{unrelated.server_port}", "a" * 48
            )
            result = lifecycle.registered_worlds()
            assert len(result) == 1
            assert result[0]["origin"] is None and not result[0]["running"]
        finally:
            unrelated.shutdown()
            listener.join(timeout=3)


def test_open_detaches_and_second_open_reuses_existing_instance(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("WORLDROOM_RUNTIME_DIR", str(tmp_path / "registry"))
    monkeypatch.setenv("PYTHONPATH", str(Path(lifecycle.__file__).parents[1]))
    paths = [tmp_path / "A World", tmp_path / "B World"]
    opened = []
    processes = []
    popen = subprocess.Popen

    def track_process(*args, **kwargs):
        proc = popen(*args, **kwargs)
        processes.append(proc)
        return proc

    monkeypatch.setattr(lifecycle.subprocess, "Popen", track_process)
    monkeypatch.setattr(
        __main__.webbrowser, "open", lambda url: opened.append(url) or True
    )

    def cli_open(path):
        monkeypatch.setattr(sys, "argv", ["worldroom", "open", str(path)])
        __main__.main()
        return opened[-1]

    try:
        first = cli_open(paths[0])
        assert processes[0].poll() is None
        status, cookie_a = exchange(first)
        assert status == 200 and cookie_a
        assert exchange(first)[0] == 403
        second = cli_open(paths[0])
        assert len(processes) == 1
        assert first != second and first.split("#")[0] == second.split("#")[0]
        assert exchange(second)[0] == 200
        other = cli_open(paths[1])
        status, cookie_b = exchange(other)
        assert status == 200 and cookie_b
        assert cookie_a.split("=")[0] != cookie_b.split("=")[0]
        assert len(processes) == 2

        lifecycle.rename_registered_world(paths[0], "Renamed on the shelf")
        worlds = lifecycle.registered_worlds()
        assert {w["name"] for w in worlds} == {"Renamed on the shelf", "B World"}
        assert all(
            w["running"] and set(w) == {"id", "name", "path", "origin", "running"}
            for w in worlds
        )
        handle = next(w["id"] for w in worlds if w["name"] == "Renamed on the shelf")
        assert exchange(lifecycle.world_open_link(handle))[0] == 200
        assert len(processes) == 2
        processes[0].terminate()
        processes[0].wait(timeout=8)
        row = next(w for w in lifecycle.registered_worlds() if w["id"] == handle)
        assert not row["running"] and row["origin"] is None
        assert exchange(lifecycle.world_open_link(handle))[0] == 200
        assert len(processes) == 3
        assert all(
            "#token" not in p.read_text(encoding="utf-8")
            for p in (tmp_path / "registry").glob("*.log")
        )
        assert "#token" not in capsys.readouterr().out
    finally:
        for proc in processes:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=8)


def test_switcher_rejects_unscoped_requests(empty, tmp_path, monkeypatch):
    client, _ = empty
    monkeypatch.setenv("WORLDROOM_RUNTIME_DIR", str(tmp_path / "registry"))
    assert client.get("/v1/worlds").json() == {"worlds": []}
    assert client.get("/v1/launcher/identity?nonce=invalid").status_code == 404
    assert client.post("/v1/worlds/open", json={"id": str(tmp_path)}).status_code == 422
    assert client.post("/v1/worlds/open", json={"id": "1" * 64}).status_code == 404
    assert client.post("/v1/worlds/open", json={"id": "missing", "path": str(tmp_path)}).status_code == 422
    assert client.post("/v1/worlds/open", json={"id": "missing"},
                       headers={"Origin": "http://127.0.0.1:8414"}).status_code == 403
    client.headers.pop("X-CSRF-Token")
    assert client.post("/v1/worlds/open", json={"id": "missing"}).status_code == 403
    client.cookies.clear()
    assert client.get("/v1/worlds").status_code == 401
    assert client.post("/v1/worlds/open", json={"id": "missing"}).status_code == 401
