"""Reproduce the curated synthetic evidence retrieval check using actual Worldroom packets."""

import json
from pathlib import Path
import sys
import tempfile

from world.application import Workroom
from world.fixture import load_demo
from world.storage import Store


# Labels describe the evidence a creator would need. No model or focus ID is supplied.
QUERIES = [
    ("Are there spaceships?", ["F1"]),
    ("What did the author actually say about steam power?", ["T3"]),
    ("Which option establishes that spaceships exist?", ["O2", "F1"]),
    ("What remains undecided about the analogy?", ["Q2"]),
    ("Where does the Night School meet now?", ["Venue"]),
    ("Who operates the renewal licenses?", ["License"]),
    ("What is Cairn Quay?", ["Quay"]),
    ("Which event is the Long Silence?", ["Silence"]),
    ("What did the Orrery Guild say about the signal?", ["BG"]),
    ("What is the Ferry Choir's account of the signal?", ["BC"]),
    ("Is the cause of the Long Silence decided?", ["Q-cause"]),
    ("What is known about the reserve coil?", ["S-coil"]),
    ("What are liftglass renewals for?", ["Renewal"]),
    ("Which rule governs an operating circle?", ["Rule"]),
    ("Where is East Loft?", ["EastLoft"]),
    ("Where is Lower Hall?", ["LowerHall"]),
    ("Which source describes the old school venue?", ["N4"]),
    ("Find the plan of Cairn Quay.", ["Map"]),
    ("Find the original quayside courier collection.", ["S0"]),
    ("What does the translated courier passage say?", ["S1"]),
    ("Which trait was extracted from the courier passage?", ["E1"]),
    ("What was decided about ridged ears?", ["D-ridges"]),
    ("What is the courier's accepted ear design?", ["T-ridge"]),
    ("Which courier sketch contains antennae?", ["Art"]),
    ("Are the antennae an adopted trait?", ["Antennae"]),
    ("Which institution teaches practical education?", ["NightSchool"]),
    ("What is the last dimming?", ["LastDimming"]),
    ("What is the world's calendar of dimmings?", ["DimmingCalendar"]),
    ("Which service listings show renewal circles?", ["ServiceView"]),
    ("What are the two accounts of the signal?", ["BG", "BC"]),
]


def measure():
    with tempfile.TemporaryDirectory() as folder:
        store = Store(Path(folder) / "world")
        room = Workroom(store)
        load_demo(room, "main", store.head())
        results = []
        for task, expected in QUERIES:
            packet = room.context(
                "main", None, "author", 1, task, limit=10, history="decided about ridged" in task
            )
            actual = [r.get("fixtureAlias", r["kind"]) for r in packet["records"]]
            results.append(
                {
                    "task": task,
                    "expected": expected,
                    "top10": actual,
                    "pass": set(expected) <= set(actual),
                }
            )
        return {
            "fixture": "Tern Reach r5",
            "scope": "developer-labelled synthetic fixture queries; no human participant study",
            "queries": len(results),
            "passed": sum(x["pass"] for x in results),
            "results": results,
        }


if __name__ == "__main__":
    result = measure()
    Path(sys.argv[1]).write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(
        result["passed"],
        "of",
        result["queries"],
        "queries include all expected evidence in the top ten.",
    )
