"""Merge native drawing elements by stable identity, retaining z-order."""

from .storage import DomainError


def merge_elements(field, base, target, source):
    def conflict(message, identity=None):
        raise DomainError(
            "FIELD_CONFLICT",
            message,
            409,
            {
                "category": "scene",
                "field": field,
                "element": identity,
                "base": base,
                "target": target,
                "source": source,
            },
        )

    indexed = []
    for sequence in (base, target, source):
        if not isinstance(sequence, list) or any(
            not isinstance(mark, dict) or not isinstance(mark.get("id"), str) for mark in sequence
        ):
            conflict("Review the drawing format before combining changes.")
        values = {mark["id"]: mark for mark in sequence}
        if len(values) != len(sequence):
            conflict("The drawing has overlapping element identities.")
        indexed.append(values)
    original, left, right = indexed
    result = {}
    for identity in original.keys() | left.keys() | right.keys():
        old, ours, theirs = (v.get(identity) for v in indexed)
        if ours == theirs or old == theirs:
            chosen = ours
        elif old == ours:
            chosen = theirs
        else:
            conflict("Both branches changed the same drawing element.", identity)
        if chosen is not None:
            result[identity] = chosen
    # Keep one-sided reordering. Concurrent insertions in the same gap have
    # potentially meaningful stacking order and require a creator decision.
    spine = [id for id in original if id in result]
    orders = [[id for id in side if id in original and id in result] for side in (left, right)]
    if orders[0] != spine and orders[1] != spine and orders[0] != orders[1]:
        conflict("Choose the intended layer or mark order.")
    order = orders[0] if orders[0] != spine else orders[1]
    slots = []
    for side in (left, right):
        additions = {}
        anchor = None
        for id in side:
            if id not in result:
                continue
            if id in original:
                anchor = id
            else:
                additions.setdefault(anchor, []).append(id)
        slots.append(additions)
    merged = []
    for anchor in [None, *order]:
        if anchor is not None:
            merged.append(result[anchor])
        a, b = (side.get(anchor, []) for side in slots)
        if a and b and a != b:
            conflict("Choose the stacking order of the inserted elements.")
        merged.extend(result[id] for id in (a or b))
    if len(merged) != len(result) or len({m["id"] for m in merged}) != len(merged):
        conflict("Reconcile element insertion and reordering.")
    return merged
