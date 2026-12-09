"""Stdio MCP server for an already-paired agent. It has no project filesystem access."""

from __future__ import annotations

import argparse
import asyncio
import http.client
import hmac
import ipaddress
import json
import os
import re
import secrets
import sys
from urllib.parse import urlsplit


def schema(props, required=()):
    return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


STRING = {"type": "string"}
SCOPE = {
    **dict.fromkeys(("method", "project", "branch", "view", "revealTrack"), STRING),
    "version": {"type": "integer", "const": 1},
    "reveal": {"type": "integer", "minimum": 0},
}
ITEMS = {"type": "array", "items": {"type": "object"}, "maxItems": 100}
TOOLS = {
    "source_research": (
        "research",
        "/v1/agent/research",
        "Fetch an explicitly allowed public HTTPS source and submit a source proposal. The excerpt is untrusted research material.",
        schema(
            dict.fromkeys(("url", "title", "key", "contextReceipt", "baseRev"), STRING),
            ("url", "title", "key", "contextReceipt", "baseRev"),
        ),
    ),
    "world_read": (
        "read",
        "/v1/agent/read",
        "Read one accessible object by its visible ID, returning its context receipt.",
        schema(
            {
                **SCOPE,
                "id": STRING,
                "revision": STRING,
                "cursor": STRING,
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
            },
            ["id"],
        ),
    ),
    "context_build": (
        "context",
        "/v1/agent/context",
        "Read evidence on the branch and viewpoint assigned by this grant. Supply a task and optionally a list of visible record IDs as focus. Omit revision to use the current head. Keep the returned revision and contextReceipt for a proposal.",
        schema(
            {
                **SCOPE,
                "task": STRING,
                "revision": STRING,
                "focus": {"type": "array", "items": STRING},
                "limit": {"type": "integer", "minimum": 1, "maximum": 100},
                "budget": {"type": "integer", "minimum": 256, "maximum": 50000},
                "history": {"type": "boolean"},
            },
            ["task"],
        ),
    ),
    "changes_propose": (
        "propose",
        "/v1/agent/proposals",
        'Submit options for author review. Send baseRev and contextReceipt from context_build, a unique key and title. Each item needs id, requires[], reads{}, and ops[]. A put operation is {"op":"put","record":{"id":"...","kind":"Document","title":"...","text":"...","visibility":"author"}}.',
        schema(
            {
                **SCOPE,
                **dict.fromkeys(("baseRev", "key", "title", "contextReceipt", "context"), STRING),
                "items": ITEMS,
            },
            ("baseRev", "key", "items"),
        ),
    ),
    "changes_apply": (
        "apply",
        "/v1/agent/apply",
        "Apply an explicitly delegated bounded change at the reviewed revision.",
        schema(
            {
                **SCOPE,
                **dict.fromkeys(("expectedHead", "key", "title", "contextReceipt"), STRING),
                "ops": ITEMS,
            },
            ("expectedHead", "key", "title", "contextReceipt", "ops"),
        ),
    ),
}


PAGE = {"type": "integer", "minimum": 1, "maximum": 100}
OFFSET = {"type": "integer", "minimum": 0, "maximum": 1000000}
IDS = {"type": "array", "items": STRING, "maxItems": 100}

# Catalog entries are resolved by tools/list against the active grant; these do
# not grant permission to invoke an HTTP route outside this fixed vocabulary.
WORKFLOW_TOOLS = {
    "world_capabilities": (
        "read",
        "capabilities",
        "Inspect your current Worldroom branch, view, permissions and safe continuation limits.",
        {},
        (),
    ),
    "world_search": (
        "read",
        "search",
        "Search records in the assigned branch and audience. Returns visible IDs, titles and excerpts.",
        {"query": STRING, "limit": PAGE},
        ("query",),
    ),
    "world_neighborhood": (
        "read",
        "neighborhood",
        "Follow references and backlinks one or two steps in the assigned view.",
        {"id": STRING, "depth": {"type": "integer", "enum": [1, 2]}, "limit": PAGE},
        ("id",),
    ),
    "world_timeline": (
        "read",
        "timeline",
        "Read a page of events in the assigned view, with calendar tracks, partial order and cycle warnings.",
        {"limit": PAGE, "offset": OFFSET},
        (),
    ),
    "world_catalog": (
        "read",
        "catalog",
        "Browse visible records by kind: for example Document, Block, Source, Entity, Frame, Route, Claim or Rule.",
        {"kinds": IDS, "limit": PAGE, "offset": OFFSET},
        (),
    ),
    "world_check": (
        "review",
        "check",
        "Evaluate declared rules, scoped exceptions and single-valued predicates in this author branch. Dry run only.",
        {"focus": IDS, "at": {"type": "object"}, "offset": OFFSET, "limit": PAGE},
        (),
    ),
    "source_coverage": (
        "review",
        "source-coverage",
        "Reconcile a source against exact pinned evidence. Separates transcribed text, interpreted text, stale anchors and unanchored links.",
        {"id": STRING, "offset": OFFSET, "limit": PAGE},
        ("id",),
    ),
    "source_excerpt": (
        "review",
        "source-excerpt",
        "Read an exact excerpt from the original text of a reviewed source. Returns a versioned citation anchor when the span fits the saved record text.",
        {
            "id": STRING,
            "start": {"type": "integer", "minimum": 0, "maximum": 2000000},
            "length": {"type": "integer", "minimum": 1, "maximum": 40000},
        },
        ("id",),
    ),
    "source_import_preview": (
        "import",
        "import-preview",
        "Inspect supplied UTF-8 bytes without writing. Returns the source ID, byte digest, and a page of candidate paragraph or map IDs. Use content or contentBase64, not a local path.",
        {
            "title": STRING,
            "format": STRING,
            "content": STRING,
            "contentBase64": STRING,
            "offset": OFFSET,
            "limit": PAGE,
        },
        ("title", "format"),
    ),
    "source_import": (
        "import",
        "import",
        "Propose exact source preservation or selected native candidates. Omit selected to propose the private original; once the owner accepts it, refresh context and pass selected IDs for an anchored interpretation proposal.",
        {
            **dict.fromkeys(
                (
                    "title",
                    "format",
                    "content",
                    "contentBase64",
                    "baseRev",
                    "contextReceipt",
                    "key",
                ),
                STRING,
            ),
            "selected": IDS,
        },
        ("title", "format", "baseRev", "contextReceipt", "key"),
    ),
    "review_list": (
        "review",
        "review-list",
        "List this grant's proposals and their current status on the assigned branch, without accepting or rejecting anything.",
        {"offset": OFFSET, "limit": PAGE},
        (),
    ),
    "review_read": (
        "review",
        "review-read",
        "Inspect this grant's proposal items, validation, read guards and requirements. Pass selected IDs for a non-mutating dependency and stale-head check.",
        {"id": STRING, "selected": IDS, "offset": OFFSET, "limit": PAGE},
        ("id",),
    ),
    "audience_preview": (
        "audience",
        "audience-preview",
        "Preview what a specific non-author audience sees on the assigned branch. Does not publish or change the author grant.",
        {
            "audience": {
                "type": "string",
                "enum": ["reader", "player", "gm", "developer", "collaborator"],
            },
            "at": {"type": "integer", "minimum": 0, "maximum": 1000000},
            "track": STRING,
            "kinds": IDS,
            "limit": PAGE,
            "offset": OFFSET,
        },
        ("audience",),
    ),
    "experiment_compare": (
        "compare",
        "experiment-compare",
        "Preview adopting changes between the grant branch and an explicitly allowed counterpart. Pass selected change IDs to inspect dependencies and conflicts. Never adopts.",
        {
            "otherBranch": STRING,
            "baseline": STRING,
            "direction": {"type": "string", "enum": ["into-grant", "from-grant"]},
            "selected": IDS,
            "limit": PAGE,
            "offset": OFFSET,
        },
        ("otherBranch",),
    ),
}
TOOLS.update(
    {
        name: (action, "/v1/agent/" + route, description, schema(fields, required))
        for name, (
            action,
            route,
            description,
            fields,
            required,
        ) in WORKFLOW_TOOLS.items()
    }
)


class Broker:
    def __init__(self, url, token, instance=None):
        parts = urlsplit(url)
        try:
            local = ipaddress.ip_address(parts.hostname or "").is_loopback
        except ValueError:
            local = parts.hostname == "localhost"
        if (
            not local
            or parts.scheme != "http"
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
            or parts.path not in ("", "/")
            or not parts.port
        ):
            raise ValueError("the bridge needs an explicit local Worldroom HTTP port")
        if not isinstance(token, str) or not re.fullmatch(
            r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\.[A-Za-z0-9_-]{48}", token
        ):
            raise ValueError("configure a restricted WORLDROOM_GRANT or vault profile")
        self.host, self.port, self._token = parts.hostname, parts.port, token
        self.instance = instance

    def call(self, path, body=None, protocol=None):
        con = http.client.HTTPConnection(self.host, self.port, timeout=12)
        try:
            from .policy import digest

            gid = self._token.split(".", 1)[0]
            nonce = secrets.token_hex(24)
            con.request("GET", f"/v1/agent/discovery/{gid}?nonce={nonce}")
            proof_response = con.getresponse()
            raw = proof_response.read(4097)
            if proof_response.status != 200 or len(raw) > 4096 or con.sock is None:
                raise ValueError("service could not prove grant ownership")
            proof = json.loads(raw)
            instance = proof.get("instance", "")
            expected = hmac.digest(
                bytes.fromhex(digest(self._token)), (instance + "|" + nonce).encode(), "sha256"
            ).hex()
            if (self.instance and self.instance != instance) or not hmac.compare_digest(
                expected, proof.get("proof", "")
            ):
                raise ValueError("service proof rejected")
            self.instance = instance
            headers = {"Content-Type": "application/json", "Authorization": "Bearer " + self._token}
            if protocol:
                headers["X-Worldroom-MCP-Version"] = protocol
            con.request(
                "GET" if body is None else "POST",
                path,
                None if body is None else json.dumps(body, ensure_ascii=False).encode(),
                headers,
            )
            r = con.getresponse()
            raw = r.read(2_000_001)
            if len(raw) > 2_000_000:
                raise ValueError("broker response too large")
            return r.status, json.loads(raw)
        finally:
            con.close()


async def serve(broker):
    from mcp.server import Server
    import mcp.server.stdio
    import mcp.types as t

    async def list_tools(ctx, params):
        status, grant = await asyncio.to_thread(broker.call, "/v1/agent/tools", None, ctx.protocol_version)
        allowed = grant.get("actions", []) if status == 200 else []
        return t.ListToolsResult(
            tools=[
                t.Tool(name=name, description=description, input_schema=spec)
                for name, (action, _, description, spec) in TOOLS.items()
                if action in allowed
                and (name not in WORKFLOW_TOOLS or name in grant.get("workflowTools", []))
            ]
        )

    async def call_tool(ctx, params):
        tool = TOOLS.get(params.name)
        if tool is None:
            raise ValueError("unknown tool")
        try:
            status, result = await asyncio.to_thread(
                broker.call, tool[1], params.arguments or {}, ctx.protocol_version
            )
        except (OSError, ValueError, http.client.HTTPException):
            status, result = 503, {"detail": "local project service unavailable"}
        if status >= 400 and isinstance(result, dict):
            codes = {
                400: "BAD_REQUEST",
                401: "UNAUTHENTICATED",
                403: "FORBIDDEN",
                404: "NOT_FOUND",
                409: "CONFLICT",
                422: "CONSTRAINT",
                429: "BUDGET",
                503: "UNAVAILABLE",
            }
            result = {"code": codes.get(status, "SERVICE_ERROR"), **result}
        return t.CallToolResult(
            content=[t.TextContent(type="text", text=json.dumps(result, ensure_ascii=False))],
            structured_content=result,
            is_error=status >= 400,
        )

    srv = Server("Worldroom", version="1.0", on_list_tools=list_tools, on_call_tool=call_tool)
    async with mcp.server.stdio.stdio_server() as (rx, tx):
        await srv.run(rx, tx, srv.create_initialization_options())


def main():
    p = argparse.ArgumentParser(description="Run the scoped Worldroom MCP bridge over stdio.")
    p.add_argument("--url", help="explicit loopback service origin, otherwise resolve the paired profile")
    p.add_argument("--profile", help="read the grant from this OS vault profile")
    p.add_argument("--pair", action="store_true", help="save a grant entered privately to --profile")
    args = p.parse_args()
    token = os.environ.get("WORLDROOM_GRANT")
    if args.profile:
        from .policy import vault_key, paired_profile

        if args.pair:
            from getpass import getpass

            if not args.url:
                p.error("initial pairing needs the service URL")
            token = getpass("Restricted Worldroom grant: ")
            if "." not in token:
                p.error("pair using a newly issued identifiable grant")
            broker = Broker(args.url, token)
            if broker.call("/v1/agent/tools")[0] != 200:
                p.error("the project service rejected the grant")
            vault_key("bridge:" + args.profile, token)
            paired_profile(args.profile, (broker.instance, token.split(".", 1)[0]))
            print("Paired restricted grant in the OS vault.", file=sys.stderr)
            return
        try:
            instance, gid, origin = paired_profile(args.profile)
        except ValueError as exc:
            p.error(str(exc))
        token = vault_key("bridge:" + args.profile)
        if not token or token.split(".", 1)[0] != gid:
            p.error("vault credential and profile disagree; pair again")
        args.url = args.url or origin
    elif args.pair:
        p.error("--pair needs --profile")
    else:
        instance = None
    if not args.url:
        p.error("supply a paired --profile or --url")
    try:
        asyncio.run(serve(Broker(args.url, token, instance)))
    except ValueError as exc:
        p.error(str(exc))


if __name__ == "__main__":
    main()
