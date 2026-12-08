"""Verify a populated project against a fresh logical restore and time warm comparison."""

import argparse
import contextlib
import hashlib
import json
from pathlib import Path
import tempfile

from bench_storage import sample, timer
from world.storage import Store


def logical_digest(store):
    digest = hashlib.sha256()
    with contextlib.closing(store.connect()) as db:
        for table, order in (
            ("versions", "id"),
            ("revisions", "id"),
            ("deltas", "revision,object_id"),
            ("branches", "name"),
            ("work_records", "kind,id"),
            ("receipts", "actor,key"),
        ):
            for row in db.execute(f"SELECT * FROM {table} ORDER BY {order}"):
                digest.update(
                    json.dumps(tuple(row), ensure_ascii=False, separators=(",", ":")).encode()
                )
                digest.update(b"\n")
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--scratch", type=Path)
    parser.add_argument("--samples", type=int, default=100)
    args = parser.parse_args()
    store = Store(args.project)
    preview = store.preview("main", "variant-1")
    assert len(preview["items"]) == 500 and preview["ready"]
    report = {
        "fixture": "Tern Reach synthetic storage expansion/v1",
        "branches": len(store.branches()),
        "head": store.head(),
        "diff500": sample(lambda _: store.preview("main", "variant-1"), args.samples),
    }
    print("Diff measured", report["diff500"], flush=True)
    with tempfile.TemporaryDirectory(prefix="reach-restore-", dir=args.scratch) as root:
        path = Path(root) / "owner.zip"
        report["portableExport_ms"] = round(timer(lambda: store.archive_to(path))[0], 2)
        report["compressedBytes"] = path.stat().st_size
        print("Portable archive written", report["compressedBytes"], flush=True)
        ms, restored = timer(lambda: Store.import_archive(Path(root) / "restored", path))
        report["portableImport_ms"] = round(ms, 2)
        before, after = logical_digest(store), logical_digest(restored)
        assert before == after and store.branches() == restored.branches()
        report["logicalDigestVerified"] = before
        files = list(restored.blobs.glob("*/*"))
        for f in files:
            restored.blob(f.name)
        report["verifiedBlobCount"] = len(files)
        report["verifiedBlobBytes"] = sum(f.stat().st_size for f in files)
        report["coverage"] = (
            "Underlying revisions, deltas, all version payloads, heads, receipts, operational records and every restored blob. Search cache is rebuildable."
        )
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    main()
