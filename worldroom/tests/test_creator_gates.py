"""Synthetic scorer boundary cases; no human participation or product usability claims."""

import csv
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from world.application import Workroom
from world.fixture import load_demo
from world.storage import Store


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("creator_gates", ROOT / "tools" / "creator_gates.py")
gates = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gates)


class StudyScorerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "synthetic.csv"
        self.rows = [
            {
                "participant": f"synthetic-{i}",
                "world_first": "yes" if i == 0 else "no",
                "gm": "yes" if i == 1 else "no",
                "m1_seconds": "600",
                **{k: "yes" for k in (*gates.FIRST, *gates.THIRD)},
                "misunderstanding": "none observed",
                "collaboration_observation": "none observed",
            }
            for i in range(5)
        ]

    def score(self):
        with self.path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=self.rows[0].keys())
            writer.writeheader()
            writer.writerows(self.rows)
        return gates.study(self.path)

    def test_exact_passing_boundaries_and_separate_counts(self):
        self.rows[0]["m1_seconds"] = "600.001"
        self.rows[1]["m3_unaided"] = "no"
        result = self.score()
        self.assertEqual((result["M1"], result["M3"], result["passed"]), (4, 4, True))
        self.rows[1]["map_to_source"] = "no"
        self.assertFalse(self.score()["passed"])

    def test_role_coverage_critical_misunderstanding_and_unaided_threshold(self):
        self.rows[1]["gm"] = "no"
        self.assertFalse(self.score()["worldFirstAndGmRepresented"])
        self.rows[1]["gm"] = "yes"
        self.rows[0]["misunderstanding"] = "Thought the fictional cap was accepted"
        result = self.score()
        self.assertEqual(result["M1"], 5)
        self.assertEqual(result["requiresQualitativeReview"], ["synthetic-0"])
        self.assertFalse(result["passed"])
        self.rows[0]["misunderstanding"] = "none observed"
        self.rows[0]["m3_unaided"] = "no"
        self.rows[1]["both_holders"] = "no"
        self.assertEqual(self.score()["M3"], 3)
        self.assertFalse(self.score()["passed"])

    def test_refuses_unfilled_template_duplicate_id_and_malformed_coverage(self):
        with self.assertRaises(ValueError):
            gates.study(ROOT / "examples" / "creator-results-template.csv")
        for field, value in (
            ("gm", "maybe"),
            ("participant", " Synthetic-0 "),
            ("m1_seconds", "nan"),
            ("collaboration_observation", ""),
        ):
            previous = self.rows[4][field]
            self.rows[4][field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.score()
            self.rows[4][field] = previous


class RetrievalScorerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "labels.json"
        self.room = Workroom(Store(Path(tmp.name) / "tern"))
        load_demo(self.room, "main", self.room.store.head())
        self.labels = [
            {"task": f"Synthetic scorer boundary case {i}", "expected": ["F1"]} for i in range(30)
        ]
        self.f1 = next(r for r in self.room.store.state().values() if r.get("fixtureAlias") == "F1")

    def run_score(self, hits):
        self.path.write_text(json.dumps(self.labels), encoding="utf-8")
        responses = [{"records": [self.f1] if i < hits else []} for i in range(30)]
        with patch.object(self.room, "context", side_effect=responses):
            return gates.retrieval(self.room, self.path)

    def test_twenty_seven_of_thirty_passes_twenty_six_fails(self):
        result = self.run_score(27)
        self.assertEqual((result["matched"], result["passed"]), (27, True))
        self.assertGreater(result["citationChecks"], 0)
        self.assertEqual(result["exactIdChecks"], 1)
        self.assertFalse(self.run_score(26)["passed"])

    def test_leak_fails_despite_high_recall_and_duplicates_and_inaccessible_labels_are_invalid(
        self,
    ):
        self.labels[-1] = {
            "task": "Synthetic player query",
            "view": "player",
            "expected": ["Quay"],
            "forbidden": ["S-coil"],
        }
        result = self.run_score(30)
        self.assertTrue(result["results"][-1]["outsideScope"])
        self.assertFalse(result["passed"])
        self.labels[-1]["expected"] = ["S-coil"]
        self.labels[-1]["forbidden"] = []
        with self.assertRaises(ValueError):
            self.run_score(30)
        self.labels[-1] = dict(self.labels[0])
        with self.assertRaises(ValueError):
            self.run_score(30)


if __name__ == "__main__":
    unittest.main()
