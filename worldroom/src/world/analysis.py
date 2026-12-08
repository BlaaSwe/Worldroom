"""Bounded evaluation of creator-declared rules and scenario parameters."""

from __future__ import annotations

from decimal import Decimal, DecimalException, InvalidOperation, localcontext, Context
import hashlib
import platform
from pathlib import Path
from functools import lru_cache
import operator

from .domain import fail, canonical, refs
from .timeviews import overlap


def aggregate(records, rule, spec):
    select = spec.get("select", {})
    if not isinstance(select, dict) or not isinstance(select.get("kind"), str):
        fail("BAD_RULE", "An aggregate requires a record kind for its selection.")
    where = select.get("where", {})
    if not isinstance(where, dict) or len(where) > 8:
        fail("BAD_RULE", "Invalid aggregate filters.")
    members = [
        r
        for r in records.values()
        if r["kind"] == select["kind"]
        and r.get("editorial", "accepted") == "accepted"
        and all(r.get(k) == v for k, v in where.items())
    ]
    missing = []
    total = Decimal(0)
    if select.get("complete") is not True:
        missing.append("declared complete selection")
    if len(members) > 5000:
        missing.append("narrow selection to at most 5,000 records")
    if not missing:
        for r in members:
            if spec["op"] == "count":
                total += 1
                continue
            v = r.get(spec.get("field"))
            if (
                not isinstance(v, dict)
                or v.get("unit") != spec.get("unit")
                or not isinstance(v.get("amount"), (str, int, float))
            ):
                missing.append(r["id"] + " requires a quantity in the declared unit")
                continue
            try:
                number = Decimal(str(v["amount"]))
            except DecimalException:
                number = Decimal("NaN")
            if not number.is_finite() or abs(number.adjusted()) > 50 or len(str(v["amount"])) > 64:
                missing.append(r["id"] + " requires a bounded finite quantity")
            else:
                total += number
    op = spec.get("comparison", "atMost")
    if op not in ("atMost", "atLeast", "equals"):
        fail("BAD_RULE", "Choose a supported aggregate comparison.")
    try:
        threshold = Decimal(str(spec.get("value")))
    except DecimalException:
        threshold = Decimal("NaN")
    if not threshold.is_finite():
        missing.append("finite comparison value")
    status = (
        "unknown"
        if missing
        else (
            "pass"
            if {"atMost": operator.le, "atLeast": operator.ge, "equals": operator.eq}[op](
                total, threshold
            )
            else "fail"
        )
    )
    return {
        "rule": rule["id"],
        "status": status,
        "reason": "Declared aggregate comparison" if not missing else "Missing declared inputs.",
        "amount": None if missing else str(total),
        "unit": spec.get("unit"),
        "witnesses": [r["id"] for r in members[:5000]],
        "missing": missing,
        "versions": {r["id"]: r.get("version") for r in [rule, *members[:5000]]},
    }


def checks(records, revision, at=None, focus=None):
    results = []
    rules = [
        r
        for r in records.values()
        if r["kind"] == "Rule" and r.get("editorial", "accepted") == "accepted"
    ]
    waived = [
        r
        for r in records.values()
        if r["kind"] == "Exception" and r.get("editorial", "accepted") == "accepted"
    ]
    for rule in rules:
        spec = rule.get("check", {})
        if spec.get("op") in ("sum", "count"):
            results.append(aggregate(records, rule, spec))
            continue
        targets = [
            r
            for r in records.values()
            if r["kind"] == spec.get("kind")
            and (not spec.get("typeId") or spec["typeId"] in r.get("types", []))
            and r.get("editorial", "accepted") == "accepted"
        ]
        if not targets:
            results.append(
                {
                    "rule": rule["id"],
                    "status": "inapplicable",
                    "reason": "No applicable records in this view.",
                    "witnesses": [],
                }
            )
        for r in targets:
            witnesses = [r["id"]]
            scoped = [
                x
                for x in waived
                if x.get("ruleId") == rule["id"]
                and x.get("targetId") == r["id"]
                and ("at" not in x or x["at"] == at)
                and (not x.get("continuity") or x["continuity"] == r.get("continuity"))
            ]

            def applies(x):
                if "valid" not in x or x["valid"].get("kind") == "all":
                    return True
                return overlap(x["valid"], at) if isinstance(at, dict) else None

            exception = next((x for x in scoped if applies(x) is True), None)
            possible = [x["id"] for x in scoped if applies(x) is None]
            missing = []
            if exception:
                status, reason = "exempt", exception.get("text", "Author exception.")
                witnesses.append(exception["id"])
            elif spec.get("op") == "licensed":
                lic = records.get(spec.get("register"), {})
                holder = r.get(spec.get("operatorField", "operatorId"))
                if lic:
                    witnesses.append(lic["id"])
                if not lic or holder is None:
                    status, reason = "unknown", "Missing register or operator."
                    missing.extend(f for f, v in (("register", lic), ("operator", holder)) if not v)
                elif any(
                    lic.get(k) and lic[k] != r.get(k, spec.get(k))
                    for k in ("continuity", "practiceId")
                ):
                    status, reason = (
                        "unknown",
                        "No matching register for this continuity and practice.",
                    )
                    missing.append("matching authorization scope")
                elif (
                    "valid" in lic
                    and lic["valid"].get("kind") != "all"
                    and (not isinstance(at, dict) or overlap(lic["valid"], at) is not True)
                ):
                    status, reason = (
                        "unknown",
                        "Register coverage is unavailable at the requested time.",
                    )
                    missing.append("temporally applicable authorization")
                elif holder in lic.get("members", []):
                    status, reason = "pass", "The operator appears in the declared register."
                elif lic.get("complete") is True:
                    status, reason = "fail", "The declared complete register omits the operator."
                else:
                    status, reason = "unknown", "The register is incomplete."
            elif spec.get("op") in {"exists", "equals", "atMost", "atLeast"}:
                field = spec.get("field")
                if field not in r:
                    status, reason = (
                        ("fail", "The required field is absent.")
                        if spec.get("complete")
                        else ("unknown", "The value is unknown.")
                    )
                    missing.append(field)
                elif spec["op"] == "exists":
                    status, reason = "pass", "The required value is recorded."
                else:
                    val = r[field]
                    threshold = spec.get("value")
                    if spec["op"] != "equals" and (
                        type(val) not in {int, float}
                        or type(threshold) not in {int, float}
                        or (spec.get("unit") and r.get("unit") != spec["unit"])
                    ):
                        status, reason = (
                            "unknown",
                            "Compatible numeric values and units are required.",
                        )
                    else:
                        ok = {"equals": operator.eq, "atMost": operator.le, "atLeast": operator.ge}[
                            spec["op"]
                        ](val, threshold)
                        status, reason = ("pass" if ok else "fail"), "Compared the declared values."
            else:
                status, reason = "unknown", "No supported evaluator for this rule."
            if status == "fail" and possible:
                status, reason = (
                    "unknown",
                    "A time-limited exception may apply. Supply a comparable date.",
                )
                witnesses.extend(possible)
                missing.append("comparable date")
            results.append(
                {
                    "rule": rule["id"],
                    "title": rule.get("title"),
                    "status": status,
                    "reason": reason,
                    "witnesses": witnesses,
                    "missing": missing,
                    "scope": {"at": at, "continuity": r.get("continuity")},
                    "versions": {
                        rid: records[rid].get("version")
                        for rid in [rule["id"], *witnesses]
                        if rid in records
                    },
                }
            )
    for predicate in records.values():
        if predicate["kind"] != "PredicateDef" or predicate.get("cardinality") != "one":
            continue
        seen = {}
        for claim in records.values():
            if (
                claim["kind"] not in {"Claim", "Relationship"}
                or claim.get("predicate") != predicate["id"]
                or claim.get("editorial", "accepted") != "accepted"
            ):
                continue
            key = (
                claim.get("subject"),
                claim.get("holder"),
                claim.get("continuity"),
                claim.get("mode", "world"),
            )
            for other in seen.get(key, []):
                if other.get("value") == claim.get("value"):
                    continue
                v1, v2 = other.get("valid", {}), claim.get("valid", {})
                intersect = overlap(v1, v2)
                if intersect is False:
                    continue
                results.append(
                    {
                        "rule": predicate["id"],
                        "status": "fail" if intersect else "unknown",
                        "reason": "Exclusive predicate has different values."
                        if intersect
                        else "Compare validity before deciding whether claims overlap.",
                        "witnesses": [other["id"], claim["id"]],
                    }
                )
            seen.setdefault(key, []).append(claim)
    if focus:
        selected = set(focus)
        results = [
            entry
            for entry in results
            if entry["rule"] in selected
            or selected.intersection(entry.get("witnesses", []))
            or selected.intersection(refs(records.get(entry["rule"], {})))
        ]
    return {
        "type": "deterministic",
        "revision": revision,
        "evaluator": "declarations/1",
        "results": results,
        "checked": len(results),
        "focus": list(focus or []),
        "coverage": "Only declared rules, scoped exceptions and single-valued predicates were evaluated.",
    }


@lru_cache(maxsize=1)
def evaluator_hash():
    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def scenario(records, revision, parameters):
    with localcontext(Context(prec=28)):
        report = run_scenario(records, revision, parameters)
    report.update(
        evaluatorHash=evaluator_hash(),
        runtime=platform.python_version(),
        precision="decimal, 28 significant digits",
        horizon=parameters.get(
            "horizon", "one shift" if "model" not in parameters else "author-defined"
        ),
        seed=parameters.get("seed"),
        inputDigest=hashlib.sha256(canonical(parameters).encode()).hexdigest(),
    )
    return report


def run_scenario(records, revision, parameters):
    if "model" in parameters:
        return declared_scenario(records, revision, parameters)
    register = records.get(parameters.get("register", ""), {})
    benches = parameters.get("benches")
    rate = parameters.get("rate")
    missing = []
    if "members" not in register:
        missing.append("licensing register")
    if not isinstance(benches, dict):
        missing.append("staffed and supplied benches by institution")
    if rate is None:
        missing.append("batches per bench per shift")
    result = {
        "type": "scenario",
        "mechanism": "licensed-bench-capacity/1",
        "revision": revision,
        "parameters": parameters,
        "assumptions": ["Each listed bench is staffed and supplied throughout one shift."],
        "unchecked": ["demand", "staffing in the world", "political response"],
        "missing": missing,
    }
    if missing:
        return {**result, "status": "unknown", "output": None}
    if len(benches) > 2000 or any(
        type(n) is not int or n < 0 or n > 1000000 for n in benches.values()
    ):
        fail("BAD_SCENARIO", "Bench counts must be nonnegative bounded integers.")
    try:
        number = Decimal(str(rate))
    except InvalidOperation:
        fail("BAD_SCENARIO", "Use a finite nonnegative throughput.")
    if not number.is_finite() or not 0 <= number <= 1_000_000 or number.as_tuple().exponent < -12:
        fail(
            "BAD_SCENARIO",
            "Use finite rates from 0 to 1,000,000 with at most twelve decimal places.",
        )
    if not register.get("complete") and any(k not in register["members"] for k in benches):
        return {
            **result,
            "status": "unknown",
            "missing": ["licensing status for unlisted institutions"],
            "output": None,
        }
    active = sum(n for k, n in benches.items() if k in register["members"])
    return {
        **result,
        "status": "calculated",
        "output": {
            "amount": str(active * number),
            "unit": "batches per shift",
            "eligibleBenches": active,
        },
    }


def declared_scenario(records, revision, request):
    model = records.get(request["model"], {})
    if model.get("kind") != "ScenarioModel":
        fail("BAD_SCENARIO", "Choose a scenario model from this revision.")
    inputs = model.get("parameters", {})
    outputs = model.get("outputs", {})
    values = request.get("values", {})
    if (
        not isinstance(inputs, dict)
        or not isinstance(values, dict)
        or not isinstance(outputs, dict)
        or not 1 <= len(outputs) <= 32
        or len(inputs) > 100
    ):
        fail("BAD_MODEL", "Declare named inputs and between one and 32 outputs.")
    if set(values) - set(inputs):
        fail("BAD_PARAMETER", "The model does not declare one or more supplied parameters.")
    report = {
        "type": "scenario",
        "mechanism": "worldroom.decimal/1",
        "revision": revision,
        "modelVersion": model["version"],
        "parameters": request,
        "assumptions": model.get("assumptions", []),
        "unchecked": model.get("exclusions", []),
    }
    missing = [k for k in inputs if values.get(k) is None]
    if missing:
        return {**report, "status": "unknown", "missing": missing, "output": None}
    remaining = 400

    def evaluate(expr, depth=0):
        nonlocal remaining
        remaining -= 1
        if remaining < 0 or depth > 12 or not isinstance(expr, dict):
            fail("MODEL_LIMIT", "The expression exceeds the evaluator's bounds.")
        if "param" in expr or "literal" in expr:
            if "param" in expr:
                name = expr["param"]
                if (
                    not isinstance(name, str)
                    or name not in inputs
                    or not isinstance(inputs[name], dict)
                ):
                    fail("BAD_MODEL", "Unknown parameter or invalid parameter definition.")
                value, unit = values[name], inputs[name].get("unit", "")
            else:
                value, unit = expr["literal"], expr.get("unit", "")
            if not isinstance(unit, str) or len(unit) > 80 or len(str(value)) > 64:
                fail("BAD_PARAMETER", "Invalid quantity or unit.")
            number = Decimal(str(value))
            if not number.is_finite() or abs(number.adjusted()) > 50:
                fail("BAD_PARAMETER", "Use a bounded finite quantity.")
            return number, ({unit: 1} if unit else {})
        args = expr.get("args")
        if not isinstance(args, list) or len(args) != 2:
            fail("BAD_MODEL", "Each arithmetic operation needs two operands.")
        (a, ua), (b, ub) = [evaluate(x, depth + 1) for x in args]
        op = expr.get("op")
        if op in {"add", "subtract", "min", "max"}:
            if ua != ub:
                fail("UNIT_MISMATCH", "Additive operands must use the same units.")
            return {"add": operator.add, "subtract": operator.sub, "min": min, "max": max}[op](
                a, b
            ), ua
        if op not in {"multiply", "divide"}:
            fail("BAD_MODEL", "Unknown arithmetic operation.")
        units = dict(ua)
        for unit, power in ub.items():
            units[unit] = units.get(unit, 0) + (power if op == "multiply" else -power)
        return (a * b if op == "multiply" else a / b), {u: p for u, p in units.items() if p}

    calculated = {}
    try:
        for name, expr in outputs.items():
            val, units = evaluate(expr)
            calculated[name] = {"amount": str(val), "dimensions": units}
    except DecimalException:
        fail("INVALID_ARITHMETIC", "A parameter or arithmetic operation is undefined.")
    return {**report, "status": "calculated", "missing": [], "output": calculated}
