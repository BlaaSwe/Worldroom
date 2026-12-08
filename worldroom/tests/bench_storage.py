"""Reproducible, generated storage workload. Uses a scratch directory, no provider calls."""

import argparse
import gc
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import random
import sqlite3
import statistics
import sys
import tempfile
import time

from world.storage import Store


def timer(call):
    start = time.perf_counter()
    value = call()
    return (time.perf_counter() - start) * 1000, value


def sample(call, n=100):
    times = [timer(lambda i=i: call(i))[0] for i in range(n)]
    return {
        "n": n,
        "median_ms": round(statistics.median(times), 2),
        "p95_ms": round(sorted(times)[math.ceil(0.95 * n) - 1], 2),
        "max_ms": round(max(times), 2),
    }


def put(identity, kind, **fields):
    return {
        "op": "put",
        "record": {
            "id": identity,
            "kind": kind,
            "title": identity,
            "visibility": "public",
            **fields,
        },
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("level", choices=["M1", "M3"])
    parser.add_argument("output", type=Path)
    parser.add_argument("--scratch", type=Path)
    parser.add_argument(
        "--keep-project",
        type=Path,
        help="Create the generated project at this new path for follow-up benchmarks.",
    )
    args = parser.parse_args()
    if args.keep_project and args.keep_project.exists():
        parser.error("--keep-project must identify a new directory")
    large = args.level == "M3"
    entities, claims, blocks, commits, branches, mib = (
        (20000, 100000, 50000, 10000, 20, 2048) if large else (2000, 10000, 5000, 1000, 4, 250)
    )
    report = {
        "fixture": "Tern Reach synthetic storage expansion/v1",
        "level": args.level,
        "seed": 73191,
        "counts": {
            "entities": entities,
            "claims": claims,
            "blocks": blocks,
            "commitsBeforeLoad": commits,
            "branches": branches,
            "assetMiB": mib,
        },
        "python": sys.version,
        "sqlite": sqlite3.sqlite_version,
        "platform": platform.platform(),
        "logicalCpus": os.cpu_count(),
        "measured": "Local storage calls in warm OS cache, no browser or inference",
    }
    with tempfile.TemporaryDirectory(prefix="reach-bench-", dir=args.scratch) as root:
        store = Store(args.keep_project or (Path(root) / "project"))
        db = store.connect()
        report["sqliteSourceId"] = db.execute("SELECT sqlite_source_id()").fetchone()[0]
        db.close()
        head = store.head()
        for i in range(commits):
            change = [{"id": "edit", "ops": [put("journal", "Block", text=str(i))]}]
            head = store.commit("main", head, change, "bench", f"h-{i}")["revision"]
        print("History built", args.level, flush=True)
        ops = [
            put(f"p-{i}", "Entity", aliases=[f"quayalias{i}"], text="Reach settlement")
            for i in range(entities)
        ]
        ops += [
            put(
                f"c-{i}",
                "Claim",
                subject=f"p-{i%entities}",
                predicate="connectedTo",
                value={"ref": f"p-{(i+1)%entities}"},
                text="Reach route",
                visibility="author" if i % 7 == 0 else "public",
            )
            for i in range(claims)
        ]
        ops += [put(f"b-{i}", "Block", text=f"Account of quay {i%entities}") for i in range(blocks)]
        rng = random.Random(report["seed"])
        # Bounded deterministic incompressible samples measure actual asset copying and hashing.
        left = mib
        while left:
            size = min(8, left)
            blob = store.stage_blob(rng.randbytes(size * 1024 * 1024))
            ops.append(put("asset-" + str(left), "Asset", blob=blob))
            left -= size
        load_ms, result = timer(
            lambda pending=ops: store.commit("main", head, [{"id": "settle", "ops": pending}], "bench", "bulk")
        )
        report["bulkLoad_ms"] = round(load_ms, 2)
        del ops
        gc.collect()
        head = result["revision"]
        for i in range(1, branches):
            store.fork("variant-" + str(i), head)
        print("World authored", args.level, flush=True)
        report["warmStoreOpen"] = sample(lambda _: Store(store.path), 5)
        report["exactLookup"] = sample(lambda i: store.lookup("main", f"p-{(i*7919)%entities}"))
        first_ms, result = timer(lambda: store.search("main", "quayalias731", limit=10))
        assert result and result[0]["id"] == "p-731"
        report["coldIndex_ms"] = round(first_ms, 2)
        report["warmFts"] = sample(
            lambda i: store.search("main", f"quayalias{(i*7919)%entities}", limit=10)
        )

        def edit(i):
            nonlocal head
            head = store.commit(
                "main",
                head,
                [{"id": "edit", "ops": [put("journal", "Block", text=f"update-{i}")]}],
                "bench",
                f"e-{i}",
            )["revision"]

        report["singleBlockCommit"] = sample(edit)
        print("Interactive timings measured", args.level, flush=True)
        change_count = min(500, entities)
        changes = [
            {
                "id": f"change-{i}",
                "ops": [put(f"p-{i}", "Entity", text="New caption", aliases=[f"quayalias{i}"])],
            }
            for i in range(change_count)
        ]
        store.commit("variant-1", store.head("variant-1"), changes, "bench", "variation")
        report["diff500"] = sample(lambda _: store.preview("main", "variant-1"), 5)
        backup_ms, dest = timer(lambda: store.backup(Path(root) / "backup"))
        copied = Store(dest)
        assert copied.branches() == store.branches() and copied.lookup(
            "main", "journal"
        ) == store.lookup("main", "journal")
        report["physicalBackup_ms"] = round(backup_ms, 2)
        report["verifiedPhysicalBackup"] = True
        report["limitations"] = [
            "Measured direct storage entry points on this host.",
            "Each snapshot uses 128 first-parent commits.",
            "Historical revisions precede the bulk import.",
            "No portable multi-GB archive, browser rendering, remote inference, or power-loss claim follows from these timings.",
        ]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    main()
