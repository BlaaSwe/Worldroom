import concurrent.futures
from pathlib import Path
import tempfile
import unittest

from world.application import Workroom
from world.projections import object_handle
from world.storage import Store


class AudienceNavigationTests(unittest.TestCase):
    def test_large_context_filtering_and_counts_follow_current_disclosure(self):
        with tempfile.TemporaryDirectory() as root:
            s = Store(Path(root) / "project")
            room = Workroom(s)
            rows = [
                {
                    "id": f"place-{i}",
                    "kind": "Entity",
                    "title": f"Place {i}",
                    "text": "disclosed quay",
                    "visibility": "public",
                }
                for i in range(1100)
            ]
            rows.extend(
                [
                    {
                        "id": "echo",
                        "kind": "Entity",
                        "title": "Echo Institute",
                        "text": "Echo studies",
                        "refs": ["place-0"],
                        "visibility": "public",
                    },
                    {
                        "id": "closed",
                        "kind": "Entity",
                        "title": "Unreleased secret",
                        "visibility": "author",
                    },
                ]
            )
            rev = s.commit(
                "main",
                s.head(),
                [{"id": "world", "ops": [{"op": "put", "record": r} for r in rows]}],
                "owner",
                "create",
            )["revision"]
            focus = object_handle(room.secret, "player", "echo")

            def packet():
                return room.context(
                    "main", rev, "player", 1, "Inspect the Echo Institute", [focus], limit=20
                )

            before = packet()
            self.assertIn(focus, [r["id"] for r in before["records"]])
            self.assertEqual(before["eligibleRecords"], 1101)
            self.assertEqual(before["omittedForBudget"], 1081)
            room.save("withdrawal", "echo", {"id": "echo"})
            after = packet()
            self.assertEqual(after["eligibleRecords"], 1100)
            self.assertNotIn(focus, [r["id"] for r in after["records"]])
            self.assertFalse(any("unreleased" in r["title"].lower() for r in after["records"]))

    def test_scoped_navigation_refreshes_on_withdrawal_branch_view_reveal_and_eviction(self):
        with tempfile.TemporaryDirectory() as root:
            s = Store(Path(root) / "project")
            room = Workroom(s)

            def commit(branch, key, rows):
                return s.commit(
                    branch,
                    s.head(branch),
                    [{"id": "create", "ops": [{"op": "put", "record": r} for r in rows]}],
                    "owner",
                    key,
                )["revision"]

            def entity(rid, **fields):
                return {"id": rid, "kind": "Entity", "title": rid, "visibility": "public", **fields}

            before = commit(
                "main",
                "start",
                [
                    entity("Quay"),
                    entity("Gate", refs=["Quay"], reveal=2),
                    entity("Vault", visibility="author"),
                    *[entity(f"Berth{i}", refs=["Quay"]) for i in range(12)],
                ],
            )
            s.fork("trial", before)
            commit("trial", "annex", [entity("Annex", refs=["Quay"])])

            def lookup(branch, view, reveal, rev=None):
                data, v = room.records(branch, rev, view, reveal)
                index = room.audience_navigation(data)
                rid = object_handle(room.secret, view, "Quay")
                graph = index.neighborhood(rid, 2, 5)
                allowed = {r["id"] for r in graph["records"]}
                self.assertEqual(len(allowed), 5)
                self.assertTrue(graph["truncated"])
                self.assertTrue(all({e["from"], e["to"]} <= allowed for e in graph["links"]))
                self.assertFalse(index.search("Vault", 10))
                return index

            early = lookup("main", "player", 1)
            self.assertFalse(early.search("Gate", 10))
            self.assertTrue(lookup("main", "player", 2).search("Gate", 10))
            self.assertTrue(lookup("trial", "reader", 1).search("Annex", 10))
            self.assertFalse(lookup("main", "reader", 1).search("Annex", 10))
            with concurrent.futures.ThreadPoolExecutor(4) as pool:
                concurrent_results = list(
                    pool.map(
                        lambda i: bool(
                            lookup("main", "player" if i % 2 else "reader", i % 3).search("Gate", 1)
                        ),
                        range(12),
                    )
                )
            self.assertEqual(concurrent_results, [i % 3 == 2 for i in range(12)])
            room.save("withdrawal", "Gate", {"id": "Gate", "reason": "owner reclassified"})
            refreshed = lookup("main", "player", 2, rev=before)
            self.assertFalse(refreshed.search("Gate", 10))
            self.assertFalse(
                any(
                    r["title"] == "Gate"
                    for r in refreshed.neighborhood(
                        object_handle(room.secret, "player", "Quay"), 2, 100
                    )["records"]
                )
            )
