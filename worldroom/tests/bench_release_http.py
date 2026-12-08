"""Verify acknowledged writes, a high-degree settlement and local archive feedback."""

import argparse
import contextlib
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
        prefix="reach-release-", dir=args.scratch
    ) as root, socket.socket() as sock:
        root = Path(root)
        os.environ["WORLDROOM_CONFIG_DIR"] = str(root / "config")
        source = Store(args.project)
        store = Store(source.backup(root / "disposable-hub"))
        with contextlib.closing(store.connect()) as db:
            assert db.execute("SELECT COUNT(*) FROM branches").fetchone()[0] == 20
        hub = {
            "id": "harbour-hub",
            "kind": "Entity",
            "title": "Cairn Quay Customs Basin",
            "visibility": "public",
        }
        edges = [
            {
                "id": f"customs-{i}",
                "kind": "Relationship",
                "title": f"Route {i}",
                "subject": "harbour-hub",
                "predicate": "serves",
                "value": {"ref": f"p-{i}"},
                "visibility": "public" if i % 5 else "author",
            }
            for i in range(1200)
        ]
        store.commit(
            "main",
            store.head(),
            [{"id": "hub", "ops": [{"op": "put", "record": r} for r in [hub, *edges]]}],
            "benchmark",
            "hub",
        )
        sock.bind(("127.0.0.1", 0))
        origin = "http://127.0.0.1:" + str(sock.getsockname()[1])
        token = secrets.token_urlsafe(32)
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
            report = {
                "fixture": "Original M3 workload in a separate physical backup plus one settlement with 1200 incident relationships; 240 incoming relationships author-only.",
                "measurement": "Authenticated loopback Uvicorn GET/POST including HTTP round trip and JSON decoding; warm OS cache.",
            }
            with httpx.Client(
                base_url=origin, headers={"Origin": origin}, trust_env=False, timeout=120
            ) as client:
                session = client.post("/v1/session", json={"token": token})
                session.raise_for_status()
                client.headers["X-CSRF-Token"] = session.json()["csrf"]

                def get(path, params=None):
                    response = client.get(path, params=params)
                    response.raise_for_status()
                    return response.json()

                head = store.head()

                def edit(i):
                    nonlocal head
                    body = {
                        "branch": "main",
                        "expectedHead": head,
                        "key": f"timed-{i}",
                        "items": [
                            {
                                "id": "edit",
                                "ops": [
                                    {
                                        "op": "put",
                                        "record": {
                                            "id": "journal",
                                            "kind": "Block",
                                            "title": "journal",
                                            "text": f"Entry {i}",
                                            "visibility": "public",
                                        },
                                    }
                                ],
                            }
                        ],
                    }
                    response = client.post("/v1/commits", json=body)
                    response.raise_for_status()
                    receipt = response.json()
                    assert receipt["parent"] == head and receipt["changed"] == ["journal"]
                    head = receipt["revision"]

                report["httpAcknowledgedBlockCommit"] = sample(edit)
                for view in ("author", "player"):
                    cold, lookup = timer(
                        lambda: get("/v1/search", {"q": hub["title"], "view": view, "limit": 10})
                    )
                    identity = next(
                        r["id"] for r in lookup["records"] if r["title"] == hub["title"]
                    )

                    def two_hops(i):
                        result = get(
                            "/v1/neighborhood/" + identity, {"view": view, "depth": 2, "limit": 100}
                        )
                        assert (
                            result["truncated"]
                            and len(result["records"]) == 100
                            and len(result["links"]) <= 100
                        )

                    def exact(i):
                        hits = get("/v1/search", {"q": hub["title"], "view": view, "limit": 10})
                        assert identity in {r["id"] for r in hits["records"]}

                    report[view] = {
                        "prepareProjectionAndExact_ms": round(cold, 2),
                        "twoHop100": sample(two_hops),
                        "exactTitle": sample(exact),
                    }
                    if view == "player":

                        def context(i):
                            body = {
                                "view": view,
                                "task": f"Inspect route {i} near the customs basin",
                                "focus": [identity],
                                "limit": 30,
                                "budget": 18000,
                            }
                            response = client.post("/v1/context", json=body)
                            response.raise_for_status()
                            packet = response.json()
                            assert len(packet["records"]) == 30 and identity in {
                                r["id"] for r in packet["records"]
                            }
                            assert (
                                packet["omittedForBudget"] == packet["eligibleRecords"] - 30
                                and packet["rankedCandidates"] < packet["eligibleRecords"]
                            )

                        report[view]["context30"] = sample(context)
                    print(view, report[view], flush=True)

                def observe(key, expected):
                    for _ in range(1200):
                        result = get("/v1/archives/" + key)
                        if result["status"] == expected:
                            return
                        time.sleep(0.005)
                    raise AssertionError("Archive operation failed to change state")

                jobs = []
                for _ in range(5):
                    start = time.perf_counter()
                    response = client.post("/v1/archives")
                    response.raise_for_status()
                    key = response.json()["id"]
                    observe(key, "running")
                    start_ms = 1000 * (time.perf_counter() - start)
                    start = time.perf_counter()
                    client.post("/v1/archives/" + key + "/cancel").raise_for_status()
                    observe(key, "cancelled")
                    jobs.append(
                        {
                            "startToObservedRunning_ms": round(start_ms, 2),
                            "cancelToObservedCancelled_ms": round(
                                1000 * (time.perf_counter() - start), 2
                            ),
                        }
                    )
                report["archiveJobFeedback"] = jobs
                report["limits"] = {
                    "commit250ms": report["httpAcknowledgedBlockCommit"]["p95_ms"] <= 250,
                    "twoHop400ms": all(
                        report[v]["twoHop100"]["p95_ms"] <= 400 for v in ("author", "player")
                    ),
                    "exact300ms": all(
                        report[v]["exactTitle"]["p95_ms"] <= 300 for v in ("author", "player")
                    ),
                    "playerContext1000ms": report["player"]["context30"]["p95_ms"] <= 1000,
                    "feedback1000ms": all(max(j.values()) <= 1000 for j in jobs),
                }
            args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(report["limits"], flush=True)
        finally:
            server.should_exit = True
            thread.join(10)


if __name__ == "__main__":
    main()
