import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import time
import unittest
import zipfile

from world.storage import DomainError, Store


def change(name, *records, reads=None, requires=None):
    return {
        "id": name,
        "ops": [{"op": "put", "record": r} for r in records],
        "reads": reads or {},
        "requires": requires or [],
    }


def transformed(data, member, transform):
    with zipfile.ZipFile(io.BytesIO(data)) as original:
        contents = {entry: original.read(entry) for entry in original.namelist()}
    records = [json.loads(line) for line in contents[member].splitlines()]
    transform(records)
    contents[member] = "".join(json.dumps(row) + "\n" for row in records).encode()
    manifest = json.loads(contents["manifest.json"])
    manifest["files"][member] = {
        "bytes": len(contents[member]),
        "sha256": hashlib.sha256(contents[member]).hexdigest(),
    }
    contents["manifest.json"] = json.dumps(manifest).encode()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as archive:
        for name, value in contents.items():
            archive.writestr(name, value)
    return buf.getvalue()


class IntegrityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.s = Store(self.root / "world")

    def edit(self, branch, key, *items):
        return self.s.commit(branch, self.s.head(branch), list(items), "owner", key)["revision"]

    def test_pinned_previous_example_reimports_and_reexports_original_history(self):
        fixture = Path(__file__).parent / "fixtures" / "tern-reach-owner-v1.zip"
        data = fixture.read_bytes()
        self.assertEqual(
            hashlib.sha256(data).hexdigest(),
            "8433e172da9590e768d9a2d1c30464898ffd028402695cf32d6251e227c5132a",
        )
        restored = Store.import_archive(self.root / "previous-release", data)
        self.assertEqual(
            restored.branches(),
            {
                "main": "d8110581-00b5-46b1-9dea-59f828b6eb4e",
                "Open Kiln": "01835d68-a65f-4726-8e19-3f2780ad40a3",
            },
        )
        reply = "5603adab-ca5e-5775-af47-8a68b5db8298"
        self.assertIn(
            {
                "id": "94f8986a-04c4-5b7f-9a1c-2ed2c20e933f",
                "version": "27b4f612-dd66-4881-bd3a-fb3233ee15fb",
            },
            restored.choice_evidence("main", reply),
        )
        with zipfile.ZipFile(io.BytesIO(data)) as original, zipfile.ZipFile(
            io.BytesIO(restored.archive())
        ) as current:
            self.assertEqual(set(original.namelist()), set(current.namelist()))
            for name in original.namelist():
                if name != "manifest.json":
                    self.assertEqual(original.read(name), current.read(name), name)
            before = json.loads(original.read("manifest.json"))
            after = json.loads(current.read("manifest.json"))
            self.assertEqual({k: after[k] for k in before}, before)

    def test_incoming_archive_revalidates_read_guard_and_item_prerequisites(self):
        r = self.edit("main", "start", change("one", {"id": "Quay", "kind": "Entity"}))
        version = self.s.lookup("main", "Quay")["version"]
        end = self.edit(
            "main",
            "follow",
            change("follow", {"id": "Tag", "kind": "Entity"}, reads={"Quay": version}),
        )
        original = self.s.archive()
        for field, value in (
            ("reads", {"Quay": "absent-version"}),
            ("requires", ["never-supplied"]),
        ):

            def damage(rows):
                next(row for row in rows if row["id"] == end)["items"][0][field] = value

            with self.assertRaises(DomainError) as exc:
                Store.import_archive(
                    self.root / "bad", transformed(original, "revisions.ndjson", damage)
                )
            self.assertEqual(exc.exception.code, "BAD_ARCHIVE")
            self.assertFalse((self.root / "bad").exists())

    def test_gc_preserves_all_history_and_work_and_observes_backup_lease(self):
        s = self.s
        retained, work, orphan, fresh = [
            s.stage_blob(i.encode()) for i in ("old asset", "draft", "orphan", "fresh")
        ]
        self.edit(
            "main", "asset", change("asset", {"id": "sketch", "kind": "Asset", "blob": retained})
        )
        self.edit("main", "delete", {"id": "retire", "ops": [{"op": "delete", "id": "sketch"}]})
        with contextlib.closing(s.connect()) as db, db:
            db.execute(
                "INSERT INTO work_records VALUES('draft','drawing',?)",
                (json.dumps({"media": {"blob": work}}),),
            )
        expired = time.time() - 8 * 86400
        for digest in (retained, work, orphan):
            os.utime(s._blob_path(digest), (expired, expired))

        def verify_lease(event):
            with self.assertRaises(DomainError) as err:
                s.collect_blobs(dry_run=False)
            self.assertEqual(err.exception.code, "RETENTION_LEASE")

        s.backup(self.root / "backup", progress=verify_lease)
        self.assertEqual(s.collect_blobs()["digests"], [orphan])
        self.assertEqual(s.collect_blobs(dry_run=False)["digests"], [orphan])
        self.assertFalse(s._blob_path(orphan).exists())
        self.assertTrue(all(s._blob_path(d).is_file() for d in (retained, work, fresh)))

    def test_choice_evidence_keeps_original_question_and_option_after_later_edits(self):
        question = {"id": "Q", "kind": "Turn", "text": "What is settled?"}
        option = {"id": "O", "kind": "Option", "text": "Spaceships exist", "refs": ["Q"]}
        reply = {"id": "T", "kind": "Turn", "text": "2.", "selectedOption": "O", "refs": ["Q", "O"]}
        original = self.edit("main", "capture", change("turns", reply, option, question))
        pins = [{"id": rid, "version": self.s.lookup("main", rid)["version"]} for rid in ("Q", "O")]
        self.edit(
            "main",
            "rephrase",
            change(
                "alternatives",
                {**option, "text": "Changed option"},
                {**question, "text": "A later question"},
            ),
        )
        self.edit(
            "main",
            "caption",
            change("caption", {**reply, "title": "Answer to the original question"}),
        )
        self.assertEqual(self.s.choice_evidence("main", "T"), pins)
        self.assertEqual(self.s.provenance("main", "T")["choiceEvidence"], pins)
        for store in (self.s, Store.import_archive(self.root / "recover", self.s.archive())):
            self.assertEqual(store.choice_evidence("main", "T"), pins)
            self.assertEqual(
                store.record_version("main", "O", pins[-1]["version"], evidence_for="T")["text"],
                "Spaceships exist",
            )
            self.assertEqual(store.choice_evidence("main", "T", original), pins)

    def test_archive_cannot_silently_exceed_its_own_restore_limits(self):
        from unittest.mock import patch

        self.edit("main", "text", change("text", {"id": "S", "kind": "Block", "text": "test"}))
        dest = self.root / "owner.zip"
        with patch("world.storage._ARCHIVE_BYTES", 100), self.assertRaises(DomainError) as err:
            self.s.archive_to(dest)
        self.assertEqual(err.exception.code, "ARCHIVE_LIMIT")
        self.assertFalse(dest.exists())

    def test_repeated_exchange_rechecks_identity_bytes_and_new_disclosure_withdrawals(self):
        source = self.s
        root = source.head()
        peer = Store.import_archive(self.root / "peer", source.archive())
        head = self.edit(
            "main", "fact", change("fact", {"id": "Quay", "kind": "Entity", "visibility": "public"})
        )
        first = source.export_bundle("main", root)
        peer.import_bundle(first, "Review")

        def altered(rows):
            next(r for r in rows if r["id"] == head)[
                "message"
            ] = "another history with the same revision"

        with self.assertRaises(DomainError) as err:
            peer.import_bundle(transformed(first, "revisions.ndjson", altered))
        self.assertEqual(err.exception.code, "IDENTITY_COLLISION")
        with contextlib.closing(source.connect()) as db, db:
            for identity in ("Quay", "unrelated"):
                db.execute(
                    "INSERT INTO work_records VALUES('withdrawal',?,?)",
                    (identity, json.dumps({"id": identity, "reason": "reclassify"})),
                )
        refreshed = source.export_bundle("main", root)
        self.assertTrue(peer.import_bundle(refreshed)["alreadyImported"])
        with contextlib.closing(peer.connect()) as db:
            self.assertEqual(
                [r[0] for r in db.execute("SELECT id FROM work_records WHERE kind='withdrawal'")],
                ["Quay"],
            )
        with self.assertRaises(DomainError) as err:
            peer.import_bundle(
                transformed(
                    refreshed,
                    "decisions-and-work.ndjson",
                    lambda rows: rows.append(
                        {
                            "type": "work",
                            "kind": "withdrawal",
                            "id": "other",
                            "data": {"id": "other"},
                        }
                    ),
                )
            )
        self.assertEqual(err.exception.code, "BUNDLE_SCOPE")

    def test_archive_branch_roundtrip_and_reserved_name(self):
        s = self.s
        root = s.head()
        s.fork("Alternative", root)
        head = self.edit(
            "Alternative", "other", change("hypothesis", {"id": "Quarry", "kind": "Entity"})
        )
        with self.assertRaises(DomainError):
            s.archive_branch("Alternative", root)
        self.assertTrue(s.archive_branch("Alternative", head)["archived"])
        self.assertNotIn("Alternative", s.branches())
        self.assertEqual(s.archived_branches(), {"Alternative": head})
        with self.assertRaises(DomainError):
            s.fork("Alternative", root)
        restored = Store.import_archive(self.root / "restored", s.archive())
        self.assertEqual(restored.archived_branches(), s.archived_branches())
        self.assertFalse(restored.restore_branch("Alternative")["archived"])
        self.assertEqual(restored.head("Alternative"), head)
        self.assertIsNotNone(restored.lookup("Alternative", "Quarry"))

    def test_future_or_unrelated_format_does_not_run_ddl(self):
        from unittest.mock import patch

        remote = self.root / "remote-simulation"
        with patch("world.storage._remote_project_volume", return_value=True), self.assertRaises(
            DomainError
        ) as err:
            Store(remote)
        self.assertEqual(err.exception.code, "REMOTE_VOLUME")
        self.assertFalse(remote.exists())
        for future in (True, False):
            path = self.root / str(future)
            path.mkdir()
            dbfile = path / "project.sqlite"
            with contextlib.closing(sqlite3.connect(dbfile)) as db, db:
                if future:
                    db.execute("CREATE TABLE world_meta(key TEXT PRIMARY KEY,value TEXT NOT NULL)")
                    db.execute("INSERT INTO world_meta VALUES('format','99')")
                else:
                    db.execute("CREATE TABLE unrelated(note TEXT)")
            before = dbfile.read_bytes()
            if future:
                status = Store.inspect_format(path)
                self.assertEqual(
                    (status["format"], status["supported"], status["readOnly"]), ("99", False, True)
                )
            with self.assertRaises(DomainError) as err:
                Store(path)
            self.assertEqual(err.exception.code, "FORMAT")
            self.assertEqual(dbfile.read_bytes(), before)
            self.assertEqual(list(path.iterdir()), [dbfile])

    def test_unknown_archive_feature_is_readable_as_metadata_and_cannot_be_applied(self):
        source = self.s.archive()
        with zipfile.ZipFile(io.BytesIO(source)) as z:
            members = {name: z.read(name) for name in z.namelist()}
        meta = json.loads(members["manifest.json"])
        meta["requires"] = ["unknown/9"]
        members["manifest.json"] = json.dumps(meta).encode()
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name, payload in members.items():
                z.writestr(name, payload)
        archive = buf.getvalue()
        inspection = Store.inspect_archive(archive)
        self.assertEqual(inspection["unsupported"], ["unknown/9"])
        self.assertFalse(inspection["supported"])
        with self.assertRaises(DomainError) as err:
            Store.import_archive(self.root / "unreadable", archive)
        self.assertEqual(err.exception.code, "FORMAT_REQUIRED")
        self.assertFalse((self.root / "unreadable").exists())

    def test_overlapping_text_and_incompatible_schema_report_three_way_evidence(self):
        for kind, field, earlier, current, proposed, category in (
            ("Block", "text", "raw note", "east quay", "west quay", "overlapping_text"),
            ("PredicateDef", "unit", "rod", "span", "step", "schema"),
            (
                "Asset",
                "blob",
                *[self.s.stage_blob(v) for v in (b"original", b"study A", b"study B")],
                "asset",
            ),
            ("SceneElement", "layout", {"x": 0}, {"x": 1}, {"x": 3}, "spatial_binding"),
        ):
            rid = "case-" + kind

            def row(value):
                return {"id": rid, "kind": kind, field: value}

            head = self.edit("main", "original" + kind, change("start", row(earlier)))
            self.s.fork(kind, head)
            self.edit("main", "left" + kind, change("left", row(current)))
            self.edit(kind, "right" + kind, change("right", row(proposed)))
            preview = self.s.preview("main", kind)
            evidence = preview["conflicts"][0]
            self.assertFalse(preview["ready"])
            self.assertEqual(
                [evidence[k] for k in ("category", "field", "base", "target", "source")],
                [category, field, earlier, current, proposed],
            )

    def test_schema_narrowing_conflicts_with_target_only_usage(self):
        p = {"id": "Capacity", "kind": "PredicateDef", "valueType": "quantity", "unit": "share"}
        start = self.edit(
            "main", "definitions", change("definition", p, {"id": "Guild", "kind": "Entity"})
        )
        self.s.fork("Measures", start)
        self.edit(
            "main",
            "fact",
            change(
                "fact",
                {
                    "id": "GuildQuota",
                    "kind": "Claim",
                    "subject": "Guild",
                    "predicate": "Capacity",
                    "value": {"amount": "2", "unit": "share"},
                },
            ),
        )
        self.edit("Measures", "change-units", change("new-unit", {**p, "unit": "basket"}))
        preview = self.s.preview("main", "Measures")
        issue = preview["conflicts"][0]
        self.assertEqual(issue["code"], "MIGRATION_REQUIRED")
        self.assertEqual(issue["category"], "schema")
        self.assertIn("GuildQuota", [i["id"] for i in issue["issues"]])
        self.assertEqual(self.s.lookup("main", "GuildQuota")["value"]["unit"], "share")

    def test_localized_alias_search_backlinks_and_catalog_checkpoint(self):
        s = self.s
        early = self.edit(
            "main",
            "data",
            change(
                "data",
                {
                    "id": "place",
                    "kind": "Entity",
                    "localizedAliases": [{"language": "sv", "text": "Glashamn"}],
                },
                {"id": "a", "kind": "Entity", "refs": ["place"]},
                {"id": "b", "kind": "Entity", "refs": ["place"]},
            ),
        )
        self.assertEqual([r["id"] for r in s.search("main", "Glashamn")], ["place"])
        self.assertEqual(s.backlinks("main", "place", early, limit=1), ["a"])
        self.assertEqual(s.backlinks("main", "place", early, after="a"), ["b"])
        for i in range(129):
            self.edit(
                "main",
                "edit" + str(i),
                change("edit", {"id": "notes", "kind": "Block", "text": str(i)}),
            )
        self.assertEqual(set(s.state()), {"a", "b", "place", "notes"})
        self.assertEqual([r["id"] for r in s.search("main", "Glashamn", rev=early)], ["place"])
