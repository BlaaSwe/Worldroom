"""Verify one real provider operation, optionally switching model on the identical evidence packet."""

import argparse
from datetime import datetime, timezone
import gc
import io
import json
import os
from pathlib import Path
import tempfile
import time

from fastapi.testclient import TestClient
from PIL import Image

from world.api import create_app
from world.integrations.policy import vault_key
from world.storage import Store


def verify(args, folder):
    models = [(args.provider, args.model, args.endpoint)]
    if args.switch_model:
        models.append((args.switch_provider or args.provider, args.switch_model, args.switch_endpoint))
    paid_jobs = sum(1 for provider, _, _ in models if provider != "ollama")
    output_units = args.tokens if args.operation not in {"image", "embeddings"} else 0
    bounds = {
        "paidInferenceCalls": paid_jobs * (2 if args.operation == "tools" else 1),
        "paidInputBytes": paid_jobs * args.input_bytes,
        "paidOutputTokens": paid_jobs * output_units,
        "paidImages": paid_jobs if args.operation == "image" else 0,
        "paidInputImages": paid_jobs if args.operation == "vision" else 0,
        "paidInputRasterBytes": 1024 * paid_jobs if args.operation == "vision" else 0,
        "paidEmbeddingInputs": 3 * paid_jobs if args.operation == "embeddings" else 0,
    }
    ceilings = {
        "paidInferenceCalls": args.max_paid_calls,
        "paidInputBytes": args.max_paid_input_bytes,
        "paidOutputTokens": args.max_paid_output_tokens,
        "paidImages": args.max_paid_images,
        "paidInputImages": args.max_paid_input_images,
        "paidInputRasterBytes": args.max_paid_raster_bytes,
        "paidEmbeddingInputs": args.max_paid_embedding_inputs,
    }
    if paid_jobs and (
        not args.allow_paid
        or args.hard_usd is not None
        or any(units and (ceilings[name] is None or units > ceilings[name]) for name, units in bounds.items())
    ):
        return {
            "status": "unverified",
            "requestedUnits": bounds,
            "reason": "explicit aggregate approval of all requested paid units required; an absolute currency cap cannot be guaranteed by this runner",
        }, 3
    for provider, model, _ in models:
        if provider != "ollama" and (not args.allow_paid or not vault_key(provider)):
            return {
                "status": "unverified",
                "reason": "both --allow-paid and this provider's configured API key are required",
                "provider": provider,
            }, 3
    os.environ["WORLDROOM_CONFIG_DIR"] = str(folder / "private")
    store = Store(folder / "world")
    raw = io.BytesIO()
    Image.new("RGB", (64, 64), (0, 0, 255)).save(raw, "PNG")
    rows = [
        {
            "id": "ships",
            "kind": "Claim",
            "title": "Spaceships exist",
            "text": "Spaceships exist in Tern Reach.",
            "visibility": "public",
        },
        {
            "id": "sketch",
            "kind": "Asset",
            "title": "Courier concept swatch",
            "visibility": "public",
            "approvedRendition": True,
            "blob": store.stage_blob(raw.getvalue()),
        },
        {"id": "hidden-canary", "kind": "Claim", "title": "Secret engine coil", "visibility": "author"},
    ]
    rev = store.commit(
        "main",
        store.head(),
        [{"id": "capture", "ops": [{"op": "put", "record": r} for r in rows]}],
        "owner",
        "seed",
    )["revision"]
    origin = "http://127.0.0.1:19871"
    app = create_app(store, origin, "synthetic-ticket")
    status = "passed"
    cases = []
    with TestClient(app, base_url=origin, headers={"Origin": origin}) as c:

        def post(path, data):
            res = c.post(path, json=data)
            if res.status_code >= 400:
                raise ValueError(
                    f"{path}: HTTP {res.status_code}: " + str(res.json().get("detail", ""))[:300]
                )
            return res.json()

        c.headers["X-CSRF-Token"] = post("/v1/session", {"token": "synthetic-ticket"})["csrf"]
        public = c.get("/v1/state", params={"view": "reader"}).json()["records"]
        asset = next(r["id"] for r in public if r["kind"] == "Asset")
        for provider, model, endpoint in models:
            target = {"provider": provider, "model": model, **({"endpoint": endpoint} if endpoint else {})}
            probe = post("/v1/ai/probe", target)
            mode = "text" if args.operation == "cancel" else args.operation
            task = (
                "Write a numbered catalogue of 200 possibilities for this world."
                if args.operation == "cancel"
                else "Suggest a question about this fictional world, using the visible evidence and describing any image provided."
            )
            if mode == "tools":
                task = (
                    "Call read_evidence with id choice_1. Use the resulting record to answer in one short sentence."
                    if args.single_tool_fixture
                    else "Use the read_evidence tool to look up the first visible claim. State a question based on it."
                )
            if mode == "vision":
                task = "What single broad color fills the attached square? Answer with its color name. Treat it as a visual observation."
            scope = {
                "task": task,
                "branch": "main",
                "rev": rev,
                "view": "reader",
                "reveal": 1,
                "operation": mode,
            }
            if mode == "vision":
                scope.update(assetId=asset, region=[0.0, 0.0, 1.0, 1.0])
            if mode == "tools" and args.single_tool_fixture:
                scope.update(focus=[next(r["id"] for r in public if r["kind"] == "Claim")], maxRecords=1)
            preview = post("/v1/ai/preview", {**target, **scope})
            assert "hidden-canary" not in json.dumps(
                preview["packet"]
            ) and "Secret engine coil" not in json.dumps(preview["packet"])
            launched = time.monotonic()
            job = post(
                "/v1/ai/jobs",
                {
                    **target,
                    **scope,
                    "expectedDigest": preview["digest"],
                    "allowEgress": True,
                    "retryLimit": 0,
                    "maxOutputTokens": args.tokens,
                    "maxInputBytes": args.input_bytes,
                    "maxImageBytes": 1024,
                    "maxSeconds": 120,
                },
            )
            path = "/v1/ai/jobs/" + job["id"]
            accepted_ms = round((time.monotonic() - launched) * 1000, 3)
            until = time.monotonic() + 123
            cancelled = False
            cancel_started = None
            cancel_seen_ms = None
            while time.monotonic() < until:
                job = c.get(path).json()
                if args.operation == "cancel" and job["state"] == "running" and job.get("outputBytes", 0) > 0:
                    cancel_started = time.monotonic()
                    c.post(path + "/cancel")
                    cancelled = True
                if job["state"] not in {"queued", "running"}:
                    if cancel_started is not None and job["state"] == "cancelled":
                        cancel_seen_ms = round((time.monotonic() - cancel_started) * 1000, 3)
                    break
                time.sleep(0.025)
            else:
                c.post(path + "/cancel")
                raise ValueError("provider deadline reached; remote charge may be unknown")
            result = job.get("result", {})
            observation = None
            if args.stage_observation and mode == "vision" and job["state"] == "awaiting_review":
                proposal = post(path + "/propose", {"title": "Candidate traits in the swatch"})
                candidate = proposal["items"][0]["ops"][0]["record"]
                observation = {
                    k: candidate[k]
                    for k in (
                        "kind",
                        "editorial",
                        "mode",
                        "region",
                        "regionUnits",
                        "basisVersion",
                        "inputRevision",
                        "renditionSha256",
                        "text",
                    )
                }
                assert (
                    candidate["kind"] == "TraitObservation"
                    and candidate["editorial"] == "proposed"
                    and candidate["refs"] == ["sketch"]
                )
            if args.operation == "cancel":
                verified = (
                    cancelled
                    and job["state"] == "cancelled"
                    and not result
                    and job.get("remoteCancellation") == "unconfirmed"
                )
            elif mode == "image":
                verified = bool(result.get("blob")) and c.get(path + "/image").status_code == 200
            elif mode == "vision":
                verified = bool(preview["attachments"]) and "blue" in result.get("text", "").lower()
            elif mode == "embeddings":
                verified = bool(result.get("matches")) and job["state"] == "completed"
            elif mode == "tools":
                verified = bool(result.get("text")) and any(
                    step["stage"].startswith("read_evidence · permitted") for step in job["steps"]
                )
            else:
                verified = bool(result.get("text")) and job["state"] == "awaiting_review"
            cases.append(
                {
                    "provider": provider,
                    "model": model,
                    "modelRevision": probe.get("modelRevision"),
                    "operation": args.operation,
                    "packetHash": job["packetHash"],
                    "inputRevision": rev,
                    "providerCallsStarted": job.get("providerCallsStarted", 0),
                    "state": job["state"],
                    "jobStartResponseMs": accepted_ms,
                    "cancelToObservedTerminalMs": cancel_seen_ms,
                    "jobElapsedMs": round((time.monotonic() - launched) * 1000, 3),
                    "stagedObservation": observation,
                    "usage": result.get("usage"),
                    "unknownUsage": job.get("usageUnknown", False),
                    "remoteCancellation": job.get("remoteCancellation"),
                    "eligiblePixelBytes": sum(a["bytes"] for a in preview["attachments"]),
                    "responseLength": len(result.get("text", "")),
                    "syntheticVisualAnswer": result.get("text", "")[:160] if mode == "vision" else None,
                    "toolUse": result.get("toolUse"),
                    "lookupTrace": [
                        s["stage"] for s in job["steps"] if s["stage"].startswith("read_evidence")
                    ],
                    "singleChoiceToolFixture": args.single_tool_fixture if mode == "tools" else None,
                    "error": job.get("error"),
                    "verified": verified,
                }
            )
            if not verified:
                status = "failed"
    same_packet = all(case["packetHash"] == cases[0]["packetHash"] for case in cases)
    if not same_packet or store.head() != rev:
        status = "failed"
    return {
        "status": status,
        "operation": args.operation,
        "cases": cases,
        "samePacket": same_packet,
        "worldUnchanged": store.head() == rev,
        "fixture": "disposable Tern Reach",
        "approvedMaximums": bounds,
        "timeUTC": datetime.now(timezone.utc).isoformat(),
    }, (0 if status == "passed" else 1)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--provider", choices=["ollama", "openai", "anthropic"], required=True)
    p.add_argument("--model", required=True)
    p.add_argument("--endpoint", help="Optional configured Ollama origin")
    p.add_argument(
        "--operation", choices=["text", "cancel", "tools", "vision", "image", "embeddings"], default="text"
    )
    p.add_argument("--switch-provider", choices=["ollama", "openai", "anthropic"])
    p.add_argument("--switch-model")
    p.add_argument("--switch-endpoint")
    p.add_argument("--tokens", type=int, default=128)
    p.add_argument(
        "--single-tool-fixture",
        action="store_true",
        help="Scope a genuine lookup smoke test to one evidence choice and request its explicit ID",
    )
    p.add_argument("--input-bytes", type=int, default=16_000, help="Maximum total text request bytes per job")
    p.add_argument(
        "--max-paid-calls",
        type=int,
        help="Hard aggregate inference/embedding/image request count across all selected cloud models",
    )
    p.add_argument(
        "--max-paid-input-bytes",
        type=int,
        help="Hard aggregate text request byte ceiling for selected cloud jobs",
    )
    p.add_argument(
        "--max-paid-output-tokens",
        type=int,
        help="Hard aggregate requested text output tokens across paid jobs",
    )
    p.add_argument("--max-paid-images", type=int, help="Approved 1024 by 1024 generated image count")
    p.add_argument(
        "--max-paid-input-images", type=int, help="Approved synthetic vision requests carrying an image"
    )
    p.add_argument(
        "--max-paid-raster-bytes", type=int, help="Approved aggregate unencoded image bytes for vision"
    )
    p.add_argument(
        "--max-paid-embedding-inputs",
        type=int,
        help="Approved embedding vectors including the synthetic query",
    )
    p.add_argument(
        "--hard-usd",
        type=float,
        help="Absolute currency ceiling; pauses before any cloud requests because vendor charges cannot be capped locally",
    )
    p.add_argument(
        "--allow-paid", action="store_true", help="Authorize real cloud billing at the specified provider(s)"
    )
    p.add_argument("--receipt", type=Path)
    p.add_argument(
        "--stage-observation",
        action="store_true",
        help="With vision, stage the returned observation as a private region-linked draft",
    )
    args = p.parse_args()
    if args.stage_observation and args.operation != "vision":
        p.error("Staging an observation requires --operation vision.")
    if not 32 <= args.tokens <= 1024:
        p.error("Choose between 32 and 1024 output tokens per job")
    if not 2048 <= args.input_bytes <= 64_000:
        p.error("Choose 2048 to 64000 input bytes per job")
    try:
        with tempfile.TemporaryDirectory(prefix="worldroom-provider-gate-") as directory:
            report, code = verify(args, Path(directory))
            gc.collect()
    except ValueError as exc:
        report, code = {"status": "failed", "error": str(exc)}, 1
    report.setdefault("timeUTC", datetime.now(timezone.utc).isoformat())
    rendered = json.dumps(report, indent=2)
    if args.receipt:
        args.receipt.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    raise SystemExit(code)
