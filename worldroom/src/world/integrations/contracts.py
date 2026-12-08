"""Shared, revision- and audience-bound read pages for browser and MCP transports."""

import base64
from bisect import bisect_right
import hmac
import json

from ..domain import canonical, fail


def track_kwargs(track):
    return {"reveal_track": track} if track is not None else {}


def read_page(room, branch, revision, view, reveal, identity, cursor=None, limit=100, reveal_track=None):
    if type(limit) is not int or not 1 <= limit <= 100:
        fail("BAD_PAGE", "Choose one to 100 backlinks.", 400)
    requested = revision or room.store.head(branch)
    if view == "author":
        rev = requested
        record = room.store.lookup(branch, identity, rev)
        projected = None
    else:
        # A visible revision handle can identify the current projection, but cannot select
        # its internal commit. Historical owner queries may instead provide a branch commit.
        projected, rev = room.records(branch, None, view, reveal, **track_kwargs(reveal_track))
        if revision is not None and revision != rev and revision != room.store.head(branch):
            projected, rev = room.records(branch, requested, view, reveal, **track_kwargs(reveal_track))
        record = projected.get(identity)
    if not record:
        fail("NOT_FOUND", "Object not found.", 404)
    scope = canonical([branch, rev, view, reveal, reveal_track, identity, limit]).encode()

    def signature(after):
        return hmac.digest(room.secret, scope + b"\x00" + after.encode(), "sha256").hex()

    after = ""
    if cursor:
        try:
            if not isinstance(cursor, str) or len(cursor) > 2000:
                raise ValueError()
            after, signing = json.loads(base64.urlsafe_b64decode(cursor).decode())
            if (
                not isinstance(after, str)
                or not isinstance(signing, str)
                or not hmac.compare_digest(signing, signature(after))
            ):
                raise ValueError()
        except (ValueError, TypeError):
            fail("INVALID_CURSOR", "Request a fresh page for this revision and view.", 409)
    if projected is None:
        links = room.store.backlinks(branch, identity, rev, after, limit + 1)
    else:
        incoming = room.audience_navigation(projected).incoming.get(identity, ())
        offset = bisect_right(incoming, after)
        links = list(incoming[offset : offset + limit + 1])
    more = len(links) > limit
    page = links[:limit]
    cursor = None
    if more:
        cursor = base64.urlsafe_b64encode(canonical([page[-1], signature(page[-1])]).encode()).decode()
    # Anchors on the record have already undergone the same projection as its text.
    return {
        "record": record,
        "revision": rev,
        "backlinks": page,
        "evidence": record.get("anchors", []),
        "cursor": cursor,
        "truncated": more,
    }
