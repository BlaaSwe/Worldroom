"""Rebuildable navigation over a single already-disclosed record map."""

from collections import defaultdict
from heapq import nsmallest
import re
from .domain import refs
from .projections import section


class AudienceNavigation:
    def __init__(self, records):
        self.records = records
        self.text = {}
        self.outgoing = {}
        self.incoming = defaultdict(list)
        self.mandatory = set()
        self.historical = set()
        for rid, r in records.items():
            self.text[rid] = " ".join([r["title"], r["text"], *r.get("aliases", [])]).casefold()
            if r.get("mandatory"):
                self.mandatory.add(rid)
            if section(r) == "decisionHistory":
                self.historical.add(rid)
            targets = sorted(x for x in refs(r) if x in records)
            if targets:
                self.outgoing[rid] = targets
            for other in targets:
                self.incoming[other].append(rid)
        for sources in self.incoming.values():
            sources.sort()

    def search(self, query, limit):
        words = query.casefold().split()
        if not words:
            return []
        hits = []
        for rid, corpus in self.text.items():
            if words[0] in corpus and all(w in corpus for w in words[1:]):
                hits.append((-sum(corpus.count(w) for w in words), self.records[rid]["title"], rid))
        hits.sort()
        return [self.records[rid] for _, _, rid in hits[:limit]]

    def context_candidates(self, query, focus, limit, history):
        words = list(dict.fromkeys(re.findall(r"\w{3,}", query.casefold())))[:24]
        excluded = set() if history else self.historical
        focuses = [focus] if isinstance(focus, str) else (focus or [])
        direct = list(
            dict.fromkeys(rid for rid in focuses if rid in self.records and rid not in excluded)
        )

        def ranks():
            for rid, corpus in self.text.items():
                if rid not in excluded:
                    hits = sum(word in corpus for word in words)
                    yield -hits, self.records[rid]["title"], rid

        hits = nsmallest(max(100, limit), ranks())
        chosen = {rid for _, _, rid in hits} | set(direct) | (self.mandatory - excluded)
        for rid in list(
            dict.fromkeys([*direct, *(rid for score, _, rid in hits[:5] if score < 0)])
        )[:15]:
            related = self.neighborhood(rid, 2, 100)
            chosen.update(r["id"] for r in related["records"] if r["id"] not in excluded)
        return {rid: self.records[rid] for rid in sorted(chosen)}, len(self.records) - len(excluded)

    def neighborhood(self, rid, depth, limit):
        seen = {rid}
        front = [rid]
        links = set()
        truncated = False
        for _ in range(depth):
            following = []
            for focus in front:
                directions = (
                    (self.outgoing.get(focus, ()), True),
                    (self.incoming.get(focus, ()), False),
                )
                for neighbours, outgoing in directions:
                    for other in neighbours:
                        edge = (focus, other) if outgoing else (other, focus)
                        if edge in links:
                            continue
                        if len(links) == limit or (other not in seen and len(seen) == limit):
                            truncated = True
                            break
                        links.add(edge)
                        if other not in seen:
                            seen.add(other)
                            following.append(other)
                    if truncated:
                        break
                if truncated:
                    break
            if truncated or not following:
                break
            front = following
        return {
            "records": [self.records[k] for k in [rid, *sorted(seen - {rid})]],
            "links": [{"from": a, "to": b} for a, b in sorted(links)],
            "truncated": truncated,
        }
