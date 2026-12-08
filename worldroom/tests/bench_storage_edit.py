"""Time writes and branch comparison on an existing disposable M3 workload."""

import argparse
import json
import uuid
from pathlib import Path
from bench_storage import sample
from world.storage import Store


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("project", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    store = Store(args.project)
    assert store.catalog("main", kinds=["Asset"], limit=1)["total"] == 256
    prefix = str(uuid.uuid4())
    head = store.head()

    def edit(i):
        nonlocal head
        receipt = store.commit(
            "main",
            head,
            [
                {
                    "id": "edit",
                    "ops": [
                        {
                            "op": "put",
                            "record": {
                                "id": "journal",
                                "kind": "Block",
                                "title": "journal",
                                "visibility": "public",
                                "text": f"Timed edit {prefix}-{i}",
                            },
                        }
                    ],
                }
            ],
            "benchmark",
            f"{prefix}-{i}",
        )
        head = receipt["revision"]

    def compare(i):
        preview = store.preview("main", "variant-1")
        assert preview["ready"] and len(preview["items"]) == 500

    report = {"singleBlockCommit": sample(edit), "diff500": sample(compare), "finalHead": head}
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
