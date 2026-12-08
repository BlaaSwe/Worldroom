import contextlib
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

from world.storage import DomainError, Store


def record(identity, **fields):
    return {"id": identity, "kind": "Entity", "title": identity, **fields}


def item(name, *records, reads=None, requires=None):
    return {
        "id": name,
        "ops": [{"op": "put", "record": r} for r in records],
        "reads": reads or {},
        "requires": requires or [],
    }


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "world"
        self.store = Store(self.path)

    def commit(self, key, *items, branch="main"):
        return self.store.commit(branch, self.store.head(branch), list(items), "Owner", key, key)[
            "revision"
        ]

    def test_revision_and_receipt_race(self):
        base = self.store.head("main")

        def write(i):
            try:
                args = ["main", base, [item("choice", record(str(i)))], "Owner", str(i)]
                return args, self.store.commit(*args)
            except DomainError as exc:
                return None, exc.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(write, (1, 2)))
        self.assertEqual(
            len([out for args, out in results if args is None and out == "STALE_HEAD"]), 1
        )
        args, win = next((args, out) for args, out in results if args)
        self.assertEqual(self.store.commit(*args), win)
        with self.assertRaises(DomainError) as err:
            self.store.commit(*args, message="different input")
        self.assertEqual(err.exception.code, "KEY_REUSED")
        self.assertEqual(self.store.state("main", base), {})
        self.assertEqual(self.store.head("main"), win["revision"])

    def test_partial_adoption_and_stale_agent(self):
        s = self.store
        r4 = self.commit("r4", item("site", record("Venue", text="Lower Hall"), record("Guild")))
        venue_v4 = s.state()["Venue"]["version"]
        s.fork("Open Kiln", r4)
        x1 = self.commit(
            "x1",
            item("A", record("License", refs=["Guild"])),
            item("B", record("Circle", refs=["License"]), requires=["A"]),
            item("C", record("Pin", refs=["Circle"]), reads={"Venue": venue_v4}, requires=["B"]),
            item("D", record("Dissolution", editorial="proposed")),
            branch="Open Kiln",
        )
        r5 = self.commit("r5", item("move", record("Venue", text="East Loft")))
        preview = s.preview("main", "Open Kiln", ["B"])
        self.assertEqual(preview["required"], ["A"])
        self.assertFalse(preview["ready"])
        self.assertIn(
            "READ_CHANGED",
            [c["code"] for c in s.preview("main", "Open Kiln", ["A", "B", "C"])["conflicts"]],
        )
        with self.assertRaises(DomainError):
            s.adopt("main", "Open Kiln", r5, x1, ["B"], "Owner", "bad")
        result = s.adopt("main", "Open Kiln", r5, x1, ["A", "B"], "Owner", "r6")
        self.assertEqual(result, s.adopt("main", "Open Kiln", r5, x1, ["A", "B"], "Owner", "r6"))
        self.assertEqual(s.state()["Venue"]["text"], "East Loft")
        self.assertEqual(set(s.state()), {"Venue", "Guild", "License", "Circle"})
        self.assertIsNone(s.history()[0]["merge_parent"])
        rest = s.preview("main", "Open Kiln")
        self.assertEqual({i["id"] for i in rest["items"]}, {"C", "D"})
        self.assertEqual(rest["alreadyAdopted"], ["A", "B"])
        recovered = Store.import_archive(Path(self.tmp.name) / "roundtrip", s.archive())
        self.assertEqual(recovered.preview("main", "Open Kiln"), rest)
        with self.assertRaises(DomainError) as exc:
            self.commit("late", item("sign", record("Sign"), reads={"Venue": venue_v4}))
        self.assertEqual(exc.exception.code, "READ_CHANGED")

    def test_three_way_fields_and_delete_edit_conflict(self):
        s = self.store
        base = self.commit("base", item("origin", record("Q", text="alpha", title="Quay")))
        s.fork("copy", base)
        a = self.commit("our", item("rename", record("Q", text="alpha", title="Cairn Quay")))
        b = self.commit(
            "their", item("amend", record("Q", text="beta", title="Quay")), branch="copy"
        )
        self.assertTrue(s.preview("main", "copy")["ready"])
        s.adopt("main", "copy", a, b, ["amend"], "Owner", "both")
        q = s.state()["Q"]
        self.assertEqual((q["title"], q["text"]), ("Cairn Quay", "beta"))
        self.assertEqual(s.history()[0]["merge_parent"], b)
        s.fork("remove", s.head())
        self.commit(
            "delete", {"id": "remove-q", "ops": [{"op": "delete", "id": "Q"}]}, branch="remove"
        )
        self.commit("our2", item("update", record("Q", text="gamma")))
        self.assertIn(
            "OBJECT_CONFLICT", [c["code"] for c in s.preview("main", "remove")["conflicts"]]
        )

    def test_anchors_and_restore_preserve_history(self):
        r1 = self.commit("r1", item("source", record("S", text="Å. steam?")))
        v1 = self.store.state()["S"]["version"]
        a = {"sourceId": "S", "version": v1, "start": 3, "end": 8, "quote": "steam"}
        self.commit(
            "r2", item("analogy", record("I", anchors=[a]), record("S", text="replacement"))
        )
        before = self.store.head()
        with self.assertRaises(DomainError):
            self.commit("bad", item("misquote", record("I2", anchors=[{**a, "start": 2}])))
        self.assertEqual(self.store.head(), before)
        self.store.restore("main", before, r1, "Owner", "undo")
        self.assertEqual(self.store.state(), self.store.state("main", r1))
        self.assertGreater(len(self.store.history()), 3)
        self.assertIn("I", self.store.state("main", before))

    def test_archive_recovery_blobs_and_portable_work(self):
        data = b"original concept bytes"
        digest = self.store.stage_blob(data)
        self.commit("sketch", item("image", record("Sketch", kind="Asset", blob=digest)))
        with contextlib.closing(self.store.connect()) as db, db:
            db.execute(
                "INSERT INTO work_records VALUES('draft','draft1',?)", ('{"text":"incomplete"}',)
            )
            db.execute("CREATE TABLE private_credentials(secret TEXT)")
            db.execute("INSERT INTO private_credentials VALUES('fake_machine_key')")
        archive = self.store.archive()
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            self.assertFalse(any(b"fake_machine_key" in z.read(n) for n in z.namelist()))
        restored = Store.import_archive(Path(self.tmp.name) / "import", archive)
        self.assertEqual(self.store.project_id, restored.project_id)
        self.assertEqual(self.store.history(), restored.history())
        self.assertEqual(self.store.state(), restored.state())
        self.assertEqual(restored.blob(digest), data)
        with contextlib.closing(restored.connect()) as db:
            self.assertEqual(
                json.loads(db.execute("SELECT data FROM work_records").fetchone()[0])["text"],
                "incomplete",
            )
        bad_dest = Path(self.tmp.name) / "failed-restore"
        for bad in ("extra", "modified", "dangling"):
            out = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(archive)) as original:
                members = {n: original.read(n) for n in original.namelist()}
            if bad == "extra":
                members["../bogus"] = b"!"
            elif bad == "modified":
                members["objects.ndjson"] += b" "
            else:
                members["refs.json"] = b'{"main":"unavailable"}'
                m = json.loads(members["manifest.json"])
                m["files"]["refs.json"] = {
                    "bytes": len(members["refs.json"]),
                    "sha256": hashlib.sha256(members["refs.json"]).hexdigest(),
                }
                members["manifest.json"] = json.dumps(m).encode()
            with zipfile.ZipFile(out, "w") as z:
                for n, data in members.items():
                    z.writestr(n, data)
            with self.assertRaises(DomainError):
                Store.import_archive(bad_dest, out.getvalue())
            self.assertFalse(bad_dest.exists())
        with self.assertRaises(DomainError):
            Store.import_archive(self.path, archive)

    def test_owner_archive_preserves_publication_namespace(self):
        from world.application import Workroom
        from world.fixture import courier_sketch
        from world.projections import publication

        room = Workroom(self.store)
        digest = self.store.stage_blob(courier_sketch())
        base = self.store.head()
        self.commit(
            "published",
            item(
                "site",
                record("quay", visibility="public"),
                record("unpublished-secret"),
                record(
                    "art", kind="Asset", visibility="public", approvedRendition=True, blob=digest
                ),
            ),
        )

        def audience(room):
            records, rev = room.records("main", None, "player", 1)
            self.assertEqual(len(records), 2)
            self.assertTrue(any(r.get("assetHandle") for r in records.values()))
            payload = publication(records, "campaign", "json")[0]
            self.assertNotIn("unpublished-secret", payload)
            return rev, payload

        before = audience(room)
        owner = self.store.archive()
        restored = Store.import_archive(Path(self.tmp.name) / "restored", owner)
        self.assertEqual(before, audience(Workroom(restored)))
        with zipfile.ZipFile(io.BytesIO(self.store.export_bundle("main", base))) as exchange:
            self.assertNotIn("projectionNamespace", json.loads(exchange.read("manifest.json")))
            self.assertFalse(
                any(room.secret.hex().encode() in exchange.read(n) for n in exchange.namelist())
            )

        with zipfile.ZipFile(io.BytesIO(owner)) as archive:
            members = {n: archive.read(n) for n in archive.namelist()}
        meta = json.loads(members.pop("manifest.json"))
        self.assertEqual(meta.pop("projectionNamespace"), room.secret.hex())

        def variant(manifest):
            out = io.BytesIO()
            with zipfile.ZipFile(out, "w") as archive:
                for name, value in members.items():
                    archive.writestr(name, value)
                archive.writestr("manifest.json", json.dumps(manifest))
            return out.getvalue()

        legacy = Workroom(Store.import_archive(Path(self.tmp.name) / "old", variant(meta)))
        self.assertEqual(len(legacy.secret), 32)
        self.assertNotEqual(room.secret, legacy.secret)
        for invalid in (None, "z" * 64, "ab", [room.secret.hex()]):
            with self.assertRaises(DomainError) as error:
                Store.import_archive(
                    Path(self.tmp.name) / "corrupt",
                    variant({**meta, "projectionNamespace": invalid}),
                )
            self.assertEqual(error.exception.code, "BAD_ARCHIVE")

    def test_crash_before_commit_and_after_unacknowledged_commit(self):
        base = self.store.head()
        script = """
import os,sys
from world.storage import Store
s=Store(sys.argv[1])
if sys.argv[3] == 'before':
    db=s.connect()
    db.execute('BEGIN IMMEDIATE')
    db.execute("UPDATE branches SET name='uncommitted' WHERE name='main'")
else:
    s.commit('main',sys.argv[2],[{'id':'one','ops':[{'op':'put','record':{'id':'R','kind':'Entity'}}]}],'Owner','lost')
os._exit(37)
"""
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
        for point in ("before", "after"):
            result = subprocess.run(
                [sys.executable, "-c", script, str(self.path), base, point], env=env
            )
            self.assertEqual(result.returncode, 37)
            reopened = Store(self.path)
            if point == "before":
                self.assertEqual(reopened.head(), base)
            else:
                receipt = reopened.commit(
                    "main",
                    base,
                    [
                        {
                            "id": "one",
                            "ops": [{"op": "put", "record": {"id": "R", "kind": "Entity"}}],
                        }
                    ],
                    "Owner",
                    "lost",
                )
                self.assertEqual(receipt["revision"], reopened.head())
                self.assertEqual(len(reopened.history()), 2)

    def test_physical_backup_lexical_search_and_history_lookup(self):
        digest = self.store.stage_blob(b"A rough sketch")
        base = self.commit(
            "library",
            item(
                "passage",
                record("N", aliases=["Burning Mirror"], text="Across Cairn Quay"),
                record("art", kind="Asset", blob=digest),
            ),
        )
        self.store.fork("experiment", base)
        self.commit(
            "private-cap",
            item("secret", record("secret", text="Burning Mirror")),
            branch="experiment",
        )
        self.commit("rewritten", item("edit-n", record("N", text="East Loft")))
        self.assertEqual(self.store.search("main", "burning mirror", rev=base)[0]["id"], "N")
        self.assertEqual(self.store.search("main", "burning mirror"), [])
        self.assertEqual(len(self.store.search("experiment", "burning mirror")), 2)
        self.assertEqual(self.store.lookup("main", "N", base)["text"], "Across Cairn Quay")
        dest = self.store.backup(Path(self.tmp.name) / "physical")
        copied = Store(dest)
        self.assertEqual(self.store.branches(), copied.branches())
        self.assertEqual(copied.blob(digest), b"A rough sketch")
        self.assertEqual(copied.lookup("main", "N", base), self.store.lookup("main", "N", base))

    def test_review_branch_exchange_in_both_directions(self):
        base = self.commit("common", item("core", record("Venue")))
        remote = Store.import_archive(Path(self.tmp.name) / "remote", self.store.archive())
        remote.fork("Open Kiln", base)
        remote.fork("Do not exchange", base)
        remote.commit(
            "Do not exchange",
            base,
            [item("secret", record("secret", text="other branch"))],
            "Other",
            "secret",
        )
        tip = remote.commit(
            "Open Kiln", base, [item("circle", record("Circle", refs=["Venue"]))], "Other", "new"
        )["revision"]

        self.commit("independent", item("caption", record("Caption")))
        old_main = self.store.head()
        data = remote.export_bundle("Open Kiln", base)
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            self.assertNotIn(b"other branch", archive.read("objects.ndjson"))
        result = self.store.import_bundle(data, "Review")
        self.assertEqual(result["head"], tip)
        self.assertEqual(self.store.head(), old_main)
        self.assertEqual(self.store.lookup("Review", "Circle")["refs"], ["Venue"])
        self.assertTrue(self.store.import_bundle(data)["alreadyImported"])
        self.assertEqual(self.store.preview("main", "Review")["base"], base)
        unknown = Store(Path(self.tmp.name) / "other")
        with self.assertRaises(DomainError) as err:
            unknown.import_bundle(data)
        self.assertEqual(err.exception.code, "WRONG_PROJECT")

    def test_sqlite_full_leaves_no_head_or_receipt(self):
        baseline = self.store.head()
        connect = self.store.connect

        def limited():
            db = connect()
            pages = db.execute("PRAGMA page_count").fetchone()[0]
            db.execute(f"PRAGMA max_page_count={pages+1}")
            return db

        self.store.connect = limited
        with self.assertRaises(DomainError) as err:
            self.commit("must-fit", item("block", record("large", text="x" * 500000)))
        self.assertEqual(err.exception.code, "STORAGE_FULL")
        self.store.connect = connect
        self.assertEqual(self.store.head(), baseline)
        with contextlib.closing(connect()) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM receipts").fetchone()[0], 0)
        self.commit("must-fit", item("block", record("large", text="x" * 500000)))
        self.assertIsNotNone(self.store.lookup("main", "large"))

    def test_corrupt_blob_and_atomic_dependencies(self):
        digest = self.store.stage_blob(b"original")
        (self.store.blobs / digest[:2] / digest).write_bytes(b"damaged")
        head = self.store.head()
        with self.assertRaises(DomainError) as err:
            self.commit("badasset", item("asset", record("Sketch", kind="Asset", blob=digest)))
        self.assertEqual(err.exception.code, "CORRUPT_BLOB")
        self.assertEqual(self.store.head(), head)
        self.store.fork("cycle", head)
        self.commit(
            "cycle",
            item("A", record("a", refs=["b"]), requires=["B"]),
            item("B", record("b", refs=["a"]), requires=["A"]),
            branch="cycle",
        )
        self.assertEqual(self.store.preview("main", "cycle", ["A"])["required"], ["B"])
        self.assertTrue(self.store.preview("main", "cycle", ["A", "B"])["ready"])

    def test_multiple_common_bases_and_version_provenance(self):
        s = self.store
        base = s.head()
        s.fork("B", base)
        a = self.commit("make-a", item("make-a", record("A")))
        b = self.commit("make-b", item("make-b", record("B")), branch="B")
        s.fork("A-pinned", a)
        s.adopt("main", "B", a, b, ["make-b"], "Owner", "merge-ab")
        s.adopt("B", "A-pinned", b, a, ["make-a"], "Owner", "merge-ba")
        with self.assertRaises(DomainError) as err:
            s.preview("main", "B")
        self.assertEqual(err.exception.code, "MERGE_BASE_REVIEW")
        self.assertEqual(set(err.exception.details["bases"]), {a, b})
        basis = s.provenance("main", "B")
        self.assertEqual((basis["actor"], basis["revision"], basis["item"]), ("Owner", b, "make-b"))
        with self.assertRaises(DomainError) as err:
            s.preview("main", "B", baseline=base)
        self.assertEqual(err.exception.code, "BAD_BASE")
        reviewed = s.preview("main", "B", baseline=a)
        self.assertEqual(reviewed["base"], a)
        self.assertTrue(reviewed["ready"])
        s.adopt(
            "main",
            "B",
            reviewed["targetHead"],
            reviewed["sourceHead"],
            reviewed["selected"],
            "Owner",
            "resolved-base",
            baseline=a,
        )
        self.assertEqual(set(s.state()), {"A", "B"})

    def test_paged_snapshots_and_reverse_links_follow_edits(self):
        s = self.store
        root = s.head()
        r1 = self.commit(
            "library",
            item(
                "nodes",
                record("Quay"),
                record("School", refs=["Quay"]),
                record("People", refs=["School"]),
            ),
        )
        self.assertEqual(s.catalog("main", limit=2)["total"], 3)
        self.assertEqual(s.catalog("main", kinds=["Missing"])["total"], 0)
        self.assertEqual(s.history_page("main", 1)["records"][0]["revision"], r1)
        graph = s.neighborhood("main", "Quay")
        self.assertEqual({r["id"] for r in graph["records"]}, {"Quay", "School", "People"})
        self.assertTrue(s.neighborhood("main", "Quay", limit=1)["truncated"])
        self.commit("unlink", item("unlink", record("School")))
        self.assertEqual(s.neighborhood("main", "Quay")["links"], [])
        self.assertEqual(s.neighborhood("main", "Quay", r1)["links"], graph["links"])
        self.assertEqual(s.catalog("main", rev=root)["records"], [])
        self.assertEqual(s.history_page("main", 1, 1)["records"][0]["revision"], r1)

    def test_archive_progress_and_atomic_cancellation(self):
        blob = self.store.stage_blob(b"x" * (4 * 1024 * 1024))
        self.commit("asset", item("image", record("Art", kind="Asset", blob=blob)))
        events = []
        dest = Path(self.tmp.name) / "cancelled.zip"

        def stop_export():
            return any(e["phase"] == "assets" and e["completed"] >= 1024 * 1024 for e in events)

        with self.assertRaises(DomainError) as err:
            self.store.archive_to(dest, events.append, stop_export)
        self.assertEqual(err.exception.code, "CANCELLED")
        self.assertFalse(dest.exists())
        self.store.archive_to(dest)
        target = Path(self.tmp.name) / "cancelled-restore"
        events.clear()
        with self.assertRaises(DomainError) as err:
            Store.import_archive(
                target,
                dest,
                events.append,
                lambda: any(e["completed"] >= 1024 * 1024 for e in events),
            )
        self.assertEqual(err.exception.code, "CANCELLED")
        self.assertFalse(target.exists())


if __name__ == "__main__":
    unittest.main()
