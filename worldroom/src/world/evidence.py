"""Compare immutable quotations with a newer version without silently moving them."""

from .domain import fail, stripped


def compare(store, branch, revision, identity, number, quote=None):
    record = store.lookup(branch, identity, revision)
    if not record or not 0 <= number < len(record.get("anchors", [])):
        fail("NOT_FOUND", "Passage link not found.", 404)
    anchor = record["anchors"][number]
    source = store.lookup(branch, anchor["sourceId"], revision)
    passage = quote if quote is not None else anchor.get("quote", "")
    if not isinstance(passage, str) or len(passage) > 40000:
        fail("BAD_QUOTE", "Choose a shorter passage.")
    text = source.get("text", "") if source else ""
    matches = []
    end_of_results = True
    if passage:
        start = text.find(passage)
        while start >= 0:
            if len(matches) == 25:
                end_of_results = False
                break
            end = start + len(passage)
            matches.append(
                {
                    "start": start,
                    "end": end,
                    "context": text[max(0, start - 42) : min(len(text), end + 42)],
                }
            )
            start = text.find(passage, start + 1)
    if source and source["version"] == anchor["version"] and quote is None:
        status = "current"
    else:
        status = "missing" if not matches else ("moved" if len(matches) == 1 else "ambiguous")
    return {
        "record": record["id"],
        "recordVersion": record["version"],
        "original": anchor,
        "currentVersion": source["version"] if source else None,
        "sourceTitle": source.get("title", "") if source else "",
        "quote": passage,
        "status": status,
        "matches": matches,
        "truncated": not end_of_results,
    }


def repin(store, identity, number, body):
    result = compare(store, body.branch, body.expectedHead, identity, number, body.quote)
    if not result["currentVersion"] or result["currentVersion"] != body.sourceVersion:
        fail("STALE_SOURCE", "The source changed. Review the current passage again.", 409)
    record = stripped(store.lookup(body.branch, identity, body.expectedHead))
    source = store.lookup(body.branch, result["original"]["sourceId"], body.expectedHead)
    if (
        not body.quote
        or not 0 <= body.start < body.end <= len(source["text"])
        or source["text"][body.start : body.end] != body.quote
    ):
        fail("BAD_ANCHOR", "The selected span does not match the source.")
    record["anchors"][number] = {
        "sourceId": source["id"],
        "version": source["version"],
        "start": body.start,
        "end": body.end,
        "quote": body.quote,
    }
    return store.commit(
        body.branch,
        body.expectedHead,
        [
            {
                "id": "repin-passage",
                "ops": [{"op": "put", "record": record}],
                "reads": {source["id"]: source["version"]},
            }
        ],
        "owner",
        body.key,
        "Review and pin updated source passage",
    )
