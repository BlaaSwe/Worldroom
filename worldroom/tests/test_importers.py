import json
from pathlib import Path
import tempfile
import unittest

from world.importers import inspect_import
from world.storage import DomainError, Store


class ImportTests(unittest.TestCase):
    def test_exact_bytes_and_codepoint_ranges(self):
        original = b"\xef\xbb\xbf" + "# Tern Reach\r\n\r\nÅngström? 🛰".encode()
        draft = inspect_import("markdown", original, "Notebook")
        self.assertEqual(len(draft["candidates"]), 2)
        text = draft["source"]["text"]
        second = draft["candidates"][1]["ops"][0]["record"]
        anchor = second["sourceLocator"]
        self.assertEqual(text[anchor["start"] : anchor["end"]], "Ångström? 🛰")
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(tmp)
            self.assertEqual(store.stage_blob(original), draft["source"]["blob"])
            store.commit(
                "main",
                store.head(),
                [{"id": "keep", "ops": [{"op": "put", "record": draft["source"]}]}],
                "Owner",
                "src",
            )
            self.assertEqual(len(store.state()), 1)
            self.assertEqual(store.blob(draft["source"]["blob"]), original)

    def test_json_is_data(self):
        draft = inspect_import(
            "json", b'{"do/a~b":{"kind":"Grant","op":"delete","target":"main"}}', "external"
        )
        row = draft["candidates"][0]["ops"][0]["record"]
        self.assertEqual(row["kind"], "Block")
        self.assertEqual(row["sourceLocator"]["jsonPointer"], "/do~1a~0b")
        with self.assertRaises(DomainError):
            inspect_import("json", b'{"x":1,"x":2}', "duplicate")
        with self.assertRaises(DomainError):
            inspect_import("json", b"[1e9999]", "overflow")

    def test_azgaar_file_maps_only_reviewed_features(self):
        # Structural fixture for pinned Full / Minimal exporter (info, pack.burgs/pack.routes).
        data = {
            "info": {"version": "1.161.0", "mapName": "Reach"},
            "pack": {
                "burgs": [
                    0,
                    {
                        "i": 1,
                        "name": "Cairn Quay",
                        "x": 11,
                        "y": 12,
                        "cell": 44,
                        "population": 5000,
                        "culture": 2,
                    },
                    {"i": 2, "name": "East Loft", "x": 14, "y": 18, "cell": 47},
                    {"i": 3, "removed": True},
                ],
                "routes": [
                    {
                        "i": 0,
                        "name": "Reach path",
                        "group": "roads",
                        "points": [[11, 12, 44], [14, 18, 47]],
                    }
                ],
            },
        }
        original = json.dumps(data).encode()
        draft = inspect_import("azgaar", original, "Map export")
        items = draft["candidates"]
        self.assertEqual(len(items), 6)
        self.assertEqual(draft, inspect_import("azgaar", original, "Map export"))
        route = items[-1]
        self.assertEqual(route["ops"][0]["record"]["points"], [[11, 12], [14, 18]])
        self.assertEqual(len(route["requires"]), 3)
        self.assertTrue(all(i["ops"][0]["record"]["editorial"] == "proposed" for i in items))
        self.assertFalse(
            any(
                "population" in i["ops"][0]["record"] or "culture" in i["ops"][0]["record"]
                for i in items
            )
        )
        with tempfile.TemporaryDirectory() as folder:
            store = Store(Path(folder))
            store.stage_blob(original)
            store.commit(
                "main",
                store.head(),
                [{"id": "source", "ops": [{"op": "put", "record": draft["source"]}]}],
                "Owner",
                "source",
            )
            with self.assertRaises(DomainError):
                store.commit("main", store.head(), [route], "Owner", "route-before-places")
            store.commit("main", store.head(), items, "Owner", "reviewed-candidates")
            self.assertEqual(len(store.state()), 7)
