"""Published v1 command vocabulary, translated into the same validated storage items."""

from __future__ import annotations

from contextlib import closing
from copy import deepcopy
import hashlib
import hmac
import secrets
import time

from .application import stable
from .domain import canonical, fail


class Commands:
    def __init__(self, room):
        self.room = room
        self.store = room.store
        self.preview_key = secrets.token_bytes(32)

    def prepare(self, target, source, selected, baseline=None):
        result = self.store.preview(target, source, selected, baseline)
        if result["ready"]:
            issued = int(time.time())
            preview = stable(
                self.store.project_id,
                target,
                source,
                result["targetHead"],
                result["sourceHead"],
                sorted(result["selected"]),
                baseline,
                issued,
            )
            bind = {
                "target": target,
                "source": source,
                "baseline": baseline,
                "expectedHead": result["targetHead"],
                "sourceHead": result["sourceHead"],
                "selected": sorted(result["selected"]),
                "expires": issued + 300,
                "withdrawals": self.policy_revision(),
            }
            signature = hmac.new(
                self.preview_key, canonical(bind).encode(), hashlib.sha256
            ).hexdigest()
            self.room.save("adoption-preview", preview, bind | {"digest": signature})
            result.update(preview=preview, digest=signature)
        result["canApply"] = result["ready"]
        result["missing"] = [
            {"item": x, "because": "A selected item requires this change."}
            for x in result["required"]
        ]
        return result

    def policy_revision(self):
        return hashlib.sha256(canonical(self.room.entries("withdrawal")).encode()).hexdigest()

    def adopt(self, data):
        info = self.room.work("adoption-preview", data["preview"])
        if not info or not hmac.compare_digest(info["digest"], data["digest"]):
            fail("INVALID_PREVIEW", "Preview the selection before adopting it.", 409)
        if info.get("baseline") != data.get("baseline"):
            fail("INVALID_PREVIEW", "The selected common ancestor changed.", 409)
        for field in ("target", "source", "expectedHead", "sourceHead", "selected"):
            result = sorted(data[field]) if field == "selected" else data[field]
            if result != info[field]:
                fail("INVALID_PREVIEW", "The selection changed. Preview it again.", 409)
        with closing(self.store.connect()) as db:
            replay = db.execute(
                "SELECT 1 FROM receipts WHERE actor='owner' AND key=?", (data["key"],)
            ).fetchone()
        binding = {k: v for k, v in info.items() if k != "digest"}
        valid_signature = hmac.new(
            self.preview_key, canonical(binding).encode(), hashlib.sha256
        ).hexdigest()
        if not replay and (
            info["expires"] < time.time()
            or info["withdrawals"] != self.policy_revision()
            or not hmac.compare_digest(info["digest"], valid_signature)
        ):
            fail("EXPIRED_PREVIEW", "The preview or its disclosure scope changed.", 409)
        return self.store.adopt(
            data["target"],
            data["source"],
            data["expectedHead"],
            data["sourceHead"],
            data["selected"],
            "owner",
            data["key"],
            data.get("baseline"),
        )

    @staticmethod
    def normalize_item(item):
        it = deepcopy(item)
        if "action" in it:
            action, args = it.pop("action"), it.pop("args", {})
            if action == "feature.bind":
                record = {
                    "id": args["feature"],
                    "kind": "SceneElement",
                    "title": args.get("title", "Map feature"),
                    "binds": args["venue"],
                    "frame": args["frame"],
                    "refs": [args["venue"], args["frame"]],
                }
                it["ops"] = [{"op": "put", "record": record}]
            elif action == "record.retire":
                it["ops"] = [{"op": "delete", "id": args["id"]}]
            elif action in {
                "assertion.propose",
                "relation.replace",
                "schema.revise",
                "scene.edit",
                "asset.attach",
                "rule.adopt",
            }:
                it["ops"] = [{"op": "put", "record": args["record"]}]
            elif action == "document.saveBlocks":
                ops = []
                guards = {}
                for block in args["blocks"]:
                    rid = block["id"]
                    record = {
                        "id": rid,
                        "kind": "Block",
                        "title": block.get("title", "Passage"),
                        "text": block["text"],
                        "role": block.get("role", "author"),
                        "refs": [args["document"]],
                    }
                    if block.get("predecessor"):
                        record["predecessor"] = block["predecessor"]
                        record["refs"].append(block["predecessor"])
                    ops.append({"op": "put", "record": record})
                    guards[rid] = block.get("baseVersion")
                it["ops"] = ops
                it["reads"] = {**it.get("reads", {}), **guards}
            else:
                fail("BAD_ACTION", "Unknown domain action.")
        if isinstance(it.get("reads"), list):
            guards = {}
            for entry in it["reads"]:
                rid, separator, version = entry.partition("@")
                if not rid or not separator or not version:
                    fail("BAD_GUARD", "Use object@version for versioned reads.")
                guards[rid] = version
            it["reads"] = guards
        return it

    def execute(self, envelope):
        e = dict(envelope)
        if e.pop("version", 1) != 1:
            fail("BAD_VERSION", "Unsupported command version.", 400)
        if e.pop("project", None) != self.store.project_id:
            fail("NOT_FOUND", "Project not found.", 404)
        method = e.pop("method", None)
        try:
            if method == "history.prepareAdoption":
                target, source = e["target"], e["source"]
                if (
                    self.store.head(target["branch"]) != target["rev"]
                    or self.store.head(source["branch"]) != source["rev"]
                ):
                    fail("STALE_HEAD", "One of the selected branches has changed.", 409)
                return self.prepare(
                    target["branch"], source["branch"], e.get("selected"), e.get("baseline")
                )
            if method == "changes.propose":
                e["items"] = [self.normalize_item(item) for item in e["items"]]
                result = self.room.propose(e)
                return result | {
                    "proposal": result["id"],
                    "proposalVersion": result["digest"],
                    "basis": e["baseRev"],
                    "storedAtHead": self.store.head(e["branch"]),
                    "headAdvanced": False,
                }
            if method != "changes.commit":
                fail("BAD_METHOD", "Unsupported command.", 400)
            if sum(k in e for k in ("ops", "review", "items")) != 1:
                fail("BAD_COMMAND", "Supply one of ops, items or review.", 400)
            review = e.pop("review", None)
            ops = e.get("ops")
            if (
                isinstance(ops, list)
                and len(ops) == 1
                and ops[0].get("action") == "assertion.decide"
            ):
                review = e.pop("ops")[0]["args"]
            if review and "preview" in review:
                info = self.room.work("adoption-preview", review["preview"])
                if not info or review.get("decision") != "accept":
                    fail("INVALID_PREVIEW", "A reviewed selection is required.", 409)
                return self.adopt(
                    {
                        "target": e["branch"],
                        "source": info["source"],
                        "baseline": info.get("baseline"),
                        "expectedHead": e["expectedHead"],
                        "sourceHead": review["sourceRev"],
                        "selected": review["items"],
                        "key": e["key"],
                        "preview": review["preview"],
                        "digest": review["digest"],
                    }
                )
            if review:
                p = self.room.work("proposal", review["proposal"])
                if not p or review["proposalVersion"] not in (p["digest"], "v1"):
                    fail("INVALID_PROPOSAL", "The reviewed proposal version is unavailable.", 409)
                choices = review["dispositions"]
                if len({d["item"] for d in choices}) != len(choices):
                    fail("BAD_DECISION", "Choose one disposition per item.")
                if not all(d["decision"] in {"accept", "reject"} for d in choices):
                    fail("BAD_DECISION", "Unknown disposition.")
                result = self.room.review(
                    {
                        **e,
                        "proposal": p["id"],
                        "accept": [d["item"] for d in choices if d["decision"] == "accept"],
                        "reject": [d["item"] for d in choices if d["decision"] == "reject"],
                        "itemEvidence": {
                            d["item"]: d["evidence"] for d in choices if "evidence" in d
                        },
                    }
                )
            else:
                if "ops" in e:
                    e["items"] = [
                        self.normalize_item({"id": f"{e['key']}-{i}", **op})
                        if "action" in op
                        else {"id": f"{e['key']}-{i}", "ops": [op]}
                        for i, op in enumerate(e.pop("ops"))
                    ]
                else:
                    e["items"] = [self.normalize_item(item) for item in e["items"]]
                result = self.room.commit(e)
            response = result | {"parents": [result["parent"]], "receipt": result["key"]}
            if review:
                decisions = [stable(p["id"], d["item"], e["key"]) for d in choices]
                selected = {d["item"] for d in choices if d["decision"] == "accept"}
                response.update(
                    decisions=decisions,
                    accepted=[
                        op["record"]["id"]
                        for i in p["items"]
                        if i["id"] in selected
                        for op in i["ops"]
                        if op["op"] == "put"
                    ],
                )
            return response
        except (KeyError, TypeError, AttributeError):
            fail("BAD_COMMAND", "Malformed arguments for " + str(method) + ".", 400)
