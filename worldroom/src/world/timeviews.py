"""Calendar-local chronology, preserving unknown and incomparable times."""

from collections import defaultdict


def temporal_bounds(expr):
    kind = expr.get("kind")
    if kind == "point" and type(expr.get("ordinal")) in {int, float}:
        return (expr["ordinal"], expr["ordinal"], True)
    if (
        kind == "interval"
        and all(type(expr.get(k)) in {int, float} for k in ("start", "end"))
        and expr["start"] < expr["end"]
    ):
        return (expr["start"], expr["end"], False)
    return None


def overlap(a, b):
    if a.get("kind") == "all" or b.get("kind") == "all":
        other = b if a.get("kind") == "all" else a
        return True if other.get("kind") == "all" or temporal_bounds(other) else None
    bounds = [temporal_bounds(e) for e in (a, b)]
    if (
        any(v is None for v in bounds)
        or not a.get("calendar")
        or a.get("calendar") != b.get("calendar")
    ):
        return None
    if any(e.get("precision", "exact") != "exact" for e in (a, b)):
        return None
    (start, end, point), (other_start, other_end, other_point) = bounds
    if point and other_point:
        return start == other_start

    def contains(expr, lo, hi, value):
        return (lo < value or lo == value and expr.get("includeStart", True)) and (
            value < hi or value == hi and expr.get("includeEnd", False)
        )

    if point:
        return contains(b, other_start, other_end, start)
    if other_point:
        return contains(a, start, end, other_start)
    if end == other_start:
        return a.get("includeEnd", False) and b.get("includeStart", True)
    if other_end == start:
        return b.get("includeEnd", False) and a.get("includeStart", True)
    return start < other_end and other_start < end


def timeline(records, revision):
    events = {rid: r for rid, r in records.items() if r["kind"] == "Event"}
    groups = defaultdict(list)
    uncertain = []
    dependencies = {rid: set() for rid in events}
    for rid, event in events.items():
        expr = event.get("when", {})
        bounds = temporal_bounds(expr)
        if bounds:
            groups[expr.get("calendar", "Unspecified calendar")].append((bounds[0], event))
        else:
            uncertain.append(event)
        target = expr.get("event")
        if expr.get("kind") == "relative" and target in events:
            if expr.get("relation") == "after":
                dependencies[rid].add(target)
            if expr.get("relation") == "before":
                dependencies[target].add(rid)
    relations = [
        {"before": before, "after": after}
        for after, parents in dependencies.items()
        for before in sorted(parents)
    ]
    children = defaultdict(set)
    for entry in relations:
        children[entry["before"]].add(entry["after"])
    ready = sorted(rid for rid, deps in dependencies.items() if not deps)
    order = []
    layers = []
    while ready:
        layers.append(ready)
        order.extend(ready)
        following = []
        for rid in ready:
            for child in children[rid]:
                dependencies[child].discard(rid)
                if not dependencies[child]:
                    following.append(child)
        ready = sorted(following)
    remaining = {rid for rid, parents in dependencies.items() if parents}
    # Each relative event declares one neighbor. Iterative SCC traversal also
    # handles larger imported graphs without depending on Python's recursion limit.
    seen = set()
    finish = []
    for root in sorted(remaining):
        stack = [(root, False)]
        while stack:
            rid, exiting = stack.pop()
            if exiting:
                finish.append(rid)
                continue
            if rid in seen:
                continue
            seen.add(rid)
            stack.append((rid, True))
            stack.extend((child, False) for child in children[rid] & remaining if child not in seen)
    visited = set()
    cyclic = set()
    for root in reversed(finish):
        if root in visited:
            continue
        component = set()
        stack = [root]
        while stack:
            rid = stack.pop()
            if rid in visited:
                continue
            visited.add(rid)
            component.add(rid)
            stack.extend(dependencies[rid] - visited)
        if len(component) > 1 or root in dependencies[root]:
            cyclic.update(component)
    return {
        "revision": revision,
        "tracks": [
            {
                "calendar": calendar,
                "events": [r for _, r in sorted(values, key=lambda v: (v[0], v[1]["title"]))],
            }
            for calendar, values in sorted(groups.items())
        ],
        "relations": relations,
        "uncertain": uncertain,
        "partialOrder": order,
        "unorderedLayers": layers,
        "cycles": sorted(cyclic),
        "blockedByCycles": sorted(remaining - cyclic),
        "coverage": "Dates are comparable within a declared calendar. Unresolved order remains visible.",
    }
