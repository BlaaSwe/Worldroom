"""Score creator observations and prelabelled evidence on a disposable Tern Reach world."""

import argparse
import csv
import json
from pathlib import Path
import tempfile

from world.application import Workroom
from world.fixture import load_demo
from world.integrations.contracts import read_page
from world.projections import object_handle
from world.storage import DomainError, Store


FIRST = ("m1_unaided", "analogy_preserved", "acceptance_understood", "map_to_source")
THIRD = ("m3_unaided", "adopted_A_B", "kept_venue", "both_holders", "player_packet")


def _yes(value, name):
    if not isinstance(value, str) or value.strip().lower() not in {"yes", "no"}:
        raise ValueError(f"Record yes or no for {name}.")
    return value.strip().lower() == "yes"


def study(path):
    required = {
        "participant",
        "world_first",
        "gm",
        "m1_seconds",
        *FIRST,
        *THIRD,
        "misunderstanding",
        "collaboration_observation",
    }
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if (
            not reader.fieldnames
            or len(set(reader.fieldnames)) != len(reader.fieldnames)
            or not required <= set(reader.fieldnames)
        ):
            raise ValueError("Use the columns in the supplied CSV template.")
        rows = list(reader)
    if len(rows) != 5 or any(
        None in r or any(not isinstance(r[k], str) for k in required) for r in rows
    ):
        raise ValueError("Supply five complete participant rows.")
    ids = [r["participant"].strip().casefold() for r in rows]
    if not all(ids) or len(set(ids)) != 5:
        raise ValueError("Use five distinct participant codes.")
    first = []
    third = []
    issues = []
    world_first = []
    gms = []
    for r in rows:
        identity = r["participant"].strip()
        if not r["misunderstanding"].strip() or not r["collaboration_observation"].strip():
            raise ValueError(
                "Record an outcome and collaboration observation, including 'none observed' when appropriate."
            )
        duration = float(r["m1_seconds"])
        if not 0 < duration < 86400:
            raise ValueError("Enter the observed M1 duration in seconds.")
        yes = {k: _yes(r[k], k) for k in (*FIRST, *THIRD, "world_first", "gm")}
        first.append(all(yes[k] for k in FIRST) and duration <= 600)
        third.append(all(yes[k] for k in THIRD))
        world_first.append(yes["world_first"])
        gms.append(yes["gm"])
        if r["misunderstanding"].strip().lower() != "none observed":
            issues.append(identity)
    coverage = any(world_first) and any(gms)
    return {
        "participants": 5,
        "worldFirstAndGmRepresented": coverage,
        "M1": sum(first),
        "M3": sum(third),
        "requiresQualitativeReview": issues,
        "passed": coverage and sum(first) >= 4 and sum(third) >= 4 and not issues,
    }


def retrieval(room, path):
    labels = json.loads(path.read_text(encoding="utf-8-sig"))
    if (
        not isinstance(labels, list)
        or len(labels) != 30
        or any(
            not isinstance(q, dict) or not isinstance(q.get("task"), str) or not q["task"].strip()
            for q in labels
        )
    ):
        raise ValueError("Supply 30 labelled, nonempty questions.")
    if len({q["task"].strip().casefold() for q in labels}) != 30:
        raise ValueError("Use 30 distinct questions labelled before retrieving results.")
    results = []
    exact = set()
    citations = set()
    revisions = room.work("fixture", "tern")["revisions"]
    for q in labels:
        branch = q.get("branch", "main")
        view = q.get("view", "author")
        reveal = q.get("reveal", 1)
        track = q.get("revealTrack")
        if (
            not isinstance(branch, str)
            or not isinstance(view, str)
            or type(reveal) is not int
            or reveal < 0
            or (track is not None and not isinstance(track, str))
            or (q.get("revision") is not None and not isinstance(q["revision"], str))
            or type(q.get("history", False)) is not bool
        ):
            raise ValueError(
                "Check branch, revision, audience, reveal and history fields in each label."
            )
        rev = revisions.get(q.get("revision"), q.get("revision")) or room.store.head(branch)
        state = room.store.state(branch, rev)
        aliases = {r["fixtureAlias"]: r for r in state.values() if r.get("fixtureAlias")}
        allowed, _ = room.records(branch, rev, view, reveal, track)
        expected = q.get("expected")
        forbidden = q.get("forbidden", [])
        if (
            not isinstance(expected, list)
            or not expected
            or not isinstance(forbidden, list)
            or any(not isinstance(k, str) or k not in aliases for k in [*expected, *forbidden])
        ):
            raise ValueError(
                "Supply a nonempty expected alias list and a valid optional forbidden alias list."
            )
        if (
            set(expected) & set(forbidden)
            or len(expected) != len(set(expected))
            or len(forbidden) != len(set(forbidden))
        ):
            raise ValueError("Remove repeated or contradictory labels.")
        mapped = {
            r["id"] if view == "author" else object_handle(room.secret, view, r["id"]): k
            for k, r in aliases.items()
        }
        handles = {k: rid for rid, k in mapped.items()}
        if any(handles[k] not in allowed for k in expected):
            raise ValueError("Expected evidence is outside the labelled revision and audience.")
        for k in expected:
            rid = handles[k]
            result = read_page(room, branch, rev, view, reveal, rid, limit=1, reveal_track=track)
            if (
                result["record"]["id"] != rid
                or result["record"]["version"] != allowed[rid]["version"]
            ):
                raise ValueError("Exact ID or version lookup differed from its scoped record.")
            exact.add((rev, view, reveal, track, rid))
            if view == "author":
                for anchor in result["evidence"]:
                    if "quote" not in anchor:
                        continue
                    source = room.store.record_version(
                        branch, anchor["sourceId"], anchor["version"], rev
                    )
                    if source.get("text", "")[anchor["start"] : anchor["end"]] != anchor["quote"]:
                        raise ValueError(
                            "The cited passage differed from its exact source version."
                        )
                    citations.add((source["version"], anchor["start"], anchor["end"]))
        result = room.context(
            branch,
            rev,
            view,
            reveal,
            q["task"],
            limit=10,
            history=q.get("history", False),
            reveal_track=track,
        )
        ids = [r["id"] for r in result["records"]]
        found = [mapped.get(rid, rid) for rid in ids]
        leaks = set(forbidden) & set(found)
        invalid_scope = any(rid not in allowed for rid in ids)
        results.append(
            {
                "task": q["task"],
                "branch": branch,
                "revision": rev,
                "view": view,
                "reveal": reveal,
                "expected": expected,
                "returned": found[:10],
                "forbiddenReturned": sorted(leaks),
                "outsideScope": invalid_scope,
                "matched": set(expected) <= set(found[:10]),
            }
        )
    successes = sum(r["matched"] for r in results)
    safe = not any(r["forbiddenReturned"] or r["outsideScope"] for r in results)
    return {
        "queries": 30,
        "matched": successes,
        "exactIdChecks": len(exact),
        "citationChecks": len(citations),
        "scopeClean": safe,
        "passed": successes >= 27 and safe and bool(citations),
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for cmd in ("study", "retrieval"):
        sub.add_parser(cmd).add_argument("input", type=Path)
    sub.add_parser("catalog")
    args = parser.parse_args()
    try:
        if args.command == "study":
            result = study(args.input)
        else:
            with tempfile.TemporaryDirectory() as folder:
                room = Workroom(Store(Path(folder) / "tern"))
                load_demo(room, "main", room.store.head())
                if args.command == "catalog":
                    result = {
                        b: [
                            {
                                "alias": r["fixtureAlias"],
                                "title": r.get("title", ""),
                                "text": r.get("text", ""),
                            }
                            for r in room.store.state(b).values()
                            if "fixtureAlias" in r
                        ]
                        for b in room.store.branches()
                    }
                else:
                    result = retrieval(room, args.input)
    except (ValueError, OSError, DomainError) as exc:
        parser.exit(2, str(exc) + "\n")
    print(json.dumps(result, ensure_ascii=True, indent=2))
    return 0 if result.get("passed", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())
