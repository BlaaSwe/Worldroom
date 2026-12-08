"""Time authenticated HTTP entry points on a generated local project with a real Uvicorn listener."""

import argparse
import json
import os
from pathlib import Path
import secrets
import socket
import tempfile
import threading
import time

import httpx
import uvicorn

from bench_storage import sample, timer
from world.api import create_app
from world.storage import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--scratch", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(
        prefix="reach-http-", dir=args.scratch
    ) as root, socket.socket() as sock:
        os.environ["WORLDROOM_CONFIG_DIR"] = root
        sock.bind(("127.0.0.1", 0))
        origin = "http://127.0.0.1:" + str(sock.getsockname()[1])
        token = secrets.token_urlsafe(32)
        store = Store(args.project)
        server = uvicorn.Server(
            uvicorn.Config(create_app(store, origin, token), log_level="error", access_log=False)
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            for _ in range(300):
                if server.started:
                    break
                time.sleep(0.025)
            with httpx.Client(
                base_url=origin, headers={"Origin": origin}, timeout=120, trust_env=False
            ) as client:
                session = client.post("/v1/session", json={"token": token})
                session.raise_for_status()
                client.headers["X-CSRF-Token"] = session.json()["csrf"]

                def get(path):
                    response = client.get(path)
                    response.raise_for_status()
                    return response.json()

                ms, state = timer(lambda: get("/v1/state?compact=true&surface=index"))
                assert 0 < len(state["records"]) <= 120
                report = {
                    "transport": "Uvicorn on loopback, real one-time launch exchange and session cookie, JSON decoded; warm OS cache; no browser rendering",
                    "firstIndexPage_ms": round(ms, 2),
                    "head": store.head(),
                }
                report["indexPage"] = sample(
                    lambda i: get(f"/v1/state?compact=true&surface=index&page={i%5}")
                )
                report["twoHop100"] = sample(
                    lambda i: get(f"/v1/neighborhood/p-{i*11}?depth=2&limit=100")
                )
                get("/v1/search?q=quayalias731")
                report["aliasSearch"] = sample(
                    lambda i: get(f"/v1/search?q=quayalias{i*11}&limit=10")
                )
                report["historyPage"] = sample(
                    lambda i: get(f"/v1/state?compact=true&surface=experiments&page={i%5}")
                )
                asset_count = store.catalog("main", kinds=["Asset"], limit=1)["total"]
                report["assetCount"] = asset_count
                report["assetBytes"] = sum(f.stat().st_size for f in store.blobs.glob("*/*"))
                earlier = store.history_page("main", limit=100, offset=1)["records"]

                def inspect_past(i):
                    ids = [f"p-{(i*53+j*137)%2000}" for j in range(100)]
                    selected = store.lookup_many("main", ids, earlier[i % len(earlier)]["revision"])
                    assert len(selected) == 100

                report["historical100"] = sample(inspect_past)

                def context(i):
                    focus = f"p-{i*11}"
                    result = client.post(
                        "/v1/context",
                        json={
                            "task": "Inspect the Reach route records near " + focus,
                            "branch": "main",
                            "view": "author",
                            "focus": [focus],
                            "limit": 30,
                            "budget": 18000,
                        },
                    )
                    result.raise_for_status()
                    packet = result.json()
                    assert (
                        focus in {r["id"] for r in packet["records"]}
                        and len(packet["records"]) == 30
                        and packet["manifest"]
                    )

                report["context30"] = sample(context)
                args.output.parent.mkdir(exist_ok=True, parents=True)
                args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
                print(json.dumps(report, indent=2))
        finally:
            server.should_exit = True
            thread.join(10)


if __name__ == "__main__":
    main()
