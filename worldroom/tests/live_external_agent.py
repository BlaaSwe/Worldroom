"""Opt-in native-agent release gate. Run --help for the account and budget flags."""

import argparse
from contextlib import closing
from datetime import datetime, timezone
import gc
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time

import httpx
import uvicorn

from world.api import create_app
from world.storage import Store


def verify(args, stage):
    executable = str(Path(args.executable).resolve()) if args.executable else shutil.which(args.client)
    if not executable:
        raise ValueError(f"{args.client} executable unavailable")
    env = dict(os.environ)
    if args.claude_config_dir and args.client == "claude":
        env["CLAUDE_CONFIG_DIR"] = str(args.claude_config_dir.resolve())
    # This gate exclusively tests native accounts. Never fall back to metered API tokens.
    for key in (
        "OPENAI_API_KEY",
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "ANTHROPIC_BASE_URL",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
        "CLAUDE_CODE_USE_FOUNDRY",
    ):
        env.pop(key, None)
    version = subprocess.check_output([executable, "--version"], env=env, text=True, timeout=12).strip()
    if args.client == "claude":
        status = subprocess.run(
            [executable, "auth", "status", "--json"], env=env, text=True, capture_output=True, timeout=15
        )
        try:
            signed_in = json.loads(status.stdout).get("loggedIn") is True
        except ValueError:
            signed_in = False
    else:
        status = subprocess.run(
            [executable, "login", "status"], env=env, text=True, capture_output=True, timeout=15
        )
        signed_in = "chatgpt" in (status.stdout + status.stderr).lower() and status.returncode == 0
    receipt = {
        "timeUTC": datetime.now(timezone.utc).isoformat(),
        "client": args.client,
        "version": version,
        "authenticated": signed_in,
        "fixture": "disposable Tern Reach",
        "inference": "unverified",
    }
    if not signed_in:
        return {**receipt, "reason": "native sign-in required"}, 3
    if not args.run:
        return {**receipt, "reason": "account present; pass --run to authorize native inference"}, 3
    os.environ["WORLDROOM_CONFIG_DIR"] = str(stage / "broker-config")
    store = Store(stage / "owner")
    launch = secrets.token_urlsafe(32)
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
    app = create_app(store, origin, launch)
    server = uvicorn.Server(uvicorn.Config(app, log_level="error", access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    client = httpx.Client(base_url=origin, headers={"Origin": origin}, trust_env=False)
    grant = None

    def post(path, body):
        response = client.post(path, json=body)
        response.raise_for_status()
        return response.json()

    try:
        for _ in range(120):
            if server.started:
                break
            time.sleep(0.05)
        client.headers["X-CSRF-Token"] = post("/v1/session", {"token": launch})["csrf"]
        rows = [
            {"id": "reach", "kind": "Entity", "title": "Tern Reach"},
            {"id": "Q1", "kind": "Turn", "text": "Which is settled?"},
            {"id": "O1", "kind": "Option", "text": "Spaceships are a rumour", "refs": ["Q1"]},
            {"id": "O2", "kind": "Option", "text": "Spaceships exist", "refs": ["Q1"]},
            {"id": "T2", "kind": "Turn", "text": "2.", "refs": ["Q1", "O2"]},
            {"id": "T3", "kind": "Turn", "text": "more like the start of steam power.", "refs": ["T2"]},
        ]
        base = post(
            "/v1/commits",
            {
                "branch": "main",
                "expectedHead": store.head(),
                "key": "capture",
                "items": [
                    {
                        "id": "capture",
                        "ops": [
                            {
                                "op": "put",
                                "record": {"title": r.get("text", r["id"]), "visibility": "author", **r},
                            }
                            for r in rows
                        ],
                    }
                ],
            },
        )["revision"]
        grant = post(
            "/v1/agent/grants",
            {
                "branch": "main",
                "view": "author",
                "actions": ["context", "propose"],
                "ttlMinutes": 5,
                "maxCalls": 12,
                "maxOperations": 4,
            },
        )
        agent = stage / "empty-agent-workspace"
        agent.mkdir()
        env["WORLDROOM_GRANT"] = grant["token"]
        src_path = Path(__file__).resolve().parents[1] / "src"
        env["PYTHONPATH"] = str(src_path)
        bridge = ["-m", "world.integrations.bridge", "--url", origin]
        prompt = (
            "Use only the two Worldroom MCP tools on a synthetic world. Call context_build about spaceships. "
            "Then call changes_propose once, using the returned baseRev and contextReceipt. Use key live-m1 and "
            "title Spaceship interpretations. Supply three separate items: fact, analogy, possibility. "
            "fact: Claim F1 with subject reach, predicate hasSpaceships, value true, mode world, refs O2/T2. "
            "analogy: Intent I1 whose text is the exact T3 quotation with subtype analogy, plus Question Q2 "
            "about which aspects the analogy might apply to. possibility: Document tentative-access with a "
            "possible consequence. Mark all proposed and author-only. No global technology cap. Finish after submitting."
        )
        if args.client == "codex":
            cmd = [
                executable,
                "exec",
                "--ignore-user-config",
                "--ignore-rules",
                "--ephemeral",
                "--skip-git-repo-check",
                "--sandbox",
                "read-only",
                "--json",
                "-C",
                str(agent),
                "-c",
                "project_doc_max_bytes=0",
                "-c",
                'model_reasoning_effort="low"',
                "-c",
                "mcp_servers.worldroom.command=" + json.dumps(sys.executable),
                "-c",
                "mcp_servers.worldroom.args=" + json.dumps(bridge),
                "-c",
                'mcp_servers.worldroom.env_vars=["WORLDROOM_GRANT","PYTHONPATH"]',
                "-c",
                'mcp_servers.worldroom.enabled_tools=["context_build","changes_propose"]',
                "-c",
                'mcp_servers.worldroom.tools.context_build.approval_mode="approve"',
                "-c",
                'mcp_servers.worldroom.tools.changes_propose.approval_mode="approve"',
                prompt,
            ]
        else:
            config = stage / "mcp.json"
            config.write_text(
                json.dumps({"mcpServers": {"worldroom": {"command": sys.executable, "args": bridge}}}),
                encoding="utf-8",
            )
            cmd = [
                executable,
                "-p",
                "--no-session-persistence",
                "--strict-mcp-config",
                "--restricted",
                "--disable-slash-commands",
                "--mcp-config",
                str(config),
                "--tools",
                "",
                "--allowedTools",
                "mcp__worldroom__context_build",
                "mcp__worldroom__changes_propose",
                "--permission-mode",
                "dontAsk",
                "--max-budget-usd",
                str(args.claude_max_usd),
                "--output-format",
                "json",
                "--",
                prompt,
            ]
        result = subprocess.run(
            cmd,
            cwd=agent,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        if result.returncode:
            return {**receipt, "exit": result.returncode, "reason": "native invocation did not complete"}, 1
        proposals = client.get("/v1/state").json()["proposals"]
        proposal = next((p for p in proposals if p["actor"] == "agent:" + grant["id"]), None)
        if (
            proposal is None
            or proposal["baseRev"] != base
            or {r["id"] for r in proposal["items"]} != {"fact", "analogy", "possibility"}
        ):
            return {**receipt, "reason": "model did not submit the required independent fixture items"}, 1
        revision = post(
            "/v1/review",
            {
                "branch": "main",
                "expectedHead": base,
                "proposal": proposal["id"],
                "key": "fixture-review",
                "accept": ["fact", "analogy"],
                "reject": ["possibility"],
                "reason": "Preserve fact, wording and open question.",
            },
        )["revision"]
        state = Store(store.path).state()
        ok = (
            state.get("F1", {}).get("value") is True
            and state.get("F1", {}).get("mode") == "world"
            and state.get("I1", {}).get("text") == state["T3"]["text"]
            and "Q2" in state
            and "tentative-access" not in state
            and state["T2"]["text"] == "2."
            and state["T2"]["refs"] == ["Q1", "O2"]
        )
        with closing(store.connect()) as db:
            traces = [
                json.loads(r[0]) for r in db.execute("SELECT data FROM work_records WHERE kind='agent_call'")
            ]
        traces = [
            {"action": t["action"], "reportedProtocol": t["reportedProtocol"]}
            for t in traces
            if t["grant"] == grant["id"]
        ]
        checked = ok and {"context", "propose"} <= {r["action"] for r in traces}
        return {
            **receipt,
            "grant": {"actions": ["context", "propose"], "maxCalls": 12, "branch": "main"},
            "trace": traces,
            "base": base,
            "proposal": proposal["id"],
            "review": revision,
            "reopenedSemanticsPassed": ok,
            "inference": "passed" if checked else "failed",
        }, (0 if checked else 1)
    finally:
        if grant:
            client.delete("/v1/agent/grants/" + grant["id"])
        client.close()
        server.should_exit = True
        thread.join(6)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client", choices=("codex", "claude"), required=True)
    parser.add_argument("--executable", help="Optional installed native client path")
    parser.add_argument(
        "--run",
        action="store_true",
        help="Authorize one synthetic inference session against the native account",
    )
    parser.add_argument(
        "--claude-max-usd", type=float, default=0.25, help="Claude native CLI's maximum session budget, USD"
    )
    parser.add_argument("--receipt", type=Path, help="Write the sanitized result here")
    parser.add_argument(
        "--claude-config-dir",
        type=Path,
        help="A clean, separately signed-in native Claude configuration for this synthetic gate",
    )
    args = parser.parse_args()
    if not 0 < args.claude_max_usd <= 5:
        parser.error("Choose a positive budget up to USD 5.")
    with tempfile.TemporaryDirectory(prefix="worldroom-agent-gate-") as directory:
        evidence, code = verify(args, Path(directory))
        gc.collect()
    rendered = json.dumps(evidence, indent=2)
    if args.receipt:
        args.receipt.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    sys.exit(code)
