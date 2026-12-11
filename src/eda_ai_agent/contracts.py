"""Structural validation using the keyword subset in the published JSON Schemas."""

from __future__ import annotations

import json
import math
import re
from copy import deepcopy
from enum import StrEnum
from fractions import Fraction
from functools import cache
from importlib.resources import files
from pathlib import Path
from urllib.parse import quote

from .storage import strict_loads
from .errors import EdaError, require


@cache
def schema(name):
    require(
        isinstance(name, str) and re.fullmatch(r"[a-z0-9-]+(?:\.[a-z0-9-]+)*", name),
        "INVALID_SCHEMA",
        "Unknown contract identifier",
    )
    try:
        directory = files("eda_ai_agent.schemas")
    except ModuleNotFoundError:  # Source checkout without a wheel's package mapping
        directory = Path(__file__).resolve().parents[2] / "schemas"
    path = directory.joinpath(name + ".json")
    if path.is_file():
        return strict_loads(path.read_text(encoding="utf-8"))
    definitions = schema("commands.v1")["$defs"]
    require(name in definitions, "INVALID_SCHEMA", "Unknown contract identifier", schema=name)
    return definitions[name]


def _matches(value, spec):
    try:
        _check(value, spec, "$")
        return True
    except EdaError:
        return False


@cache
def resolve_ref(ref):
    filename, _, fragment = ref.partition("#")
    target = schema(filename.removesuffix(".json"))
    for key in fragment.strip("/").split("/") if fragment else ():
        target = target[key]
    return target


@cache
def _bundled_tool_schema(name):
    """Bundle published references locally so an MCP client can validate offline."""
    definitions = {}

    def bundle(node):
        if isinstance(node, list):
            return [bundle(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            ref = node["$ref"]
            key = ref.replace(".json#/$defs/", ".").removesuffix(".json")
            if key not in definitions:
                definitions[key] = bundle(resolve_ref(ref))
            pointer = key.replace("~", "~0").replace("/", "~1")
            return {"$ref": "#/$defs/" + quote(pointer, safe="")}
        return {k: bundle(v) for k, v in node.items() if k not in ("$id", "$schema")}

    result = bundle(schema(name))
    if definitions:
        result["$defs"] = definitions
    return result


def tool_schema(name):
    return deepcopy(_bundled_tool_schema(name))


def _check(v, spec, path):
    def check(condition, why):
        require(condition, "INVALID_SCHEMA", f"{path}: {why}")

    if isinstance(spec, bool):
        check(spec, "excluded value")
        return
    if "$ref" in spec:
        return _check(v, resolve_ref(spec["$ref"]), path)
    if "oneOf" in spec:
        check(sum(_matches(v, option) for option in spec["oneOf"]) == 1, "no unique matching shape")
    if "not" in spec:
        check(not _matches(v, spec["not"]), "excluded value")
    for condition in spec.get("allOf", []):
        _check(v, condition, path)
    if "if" in spec and _matches(v, spec["if"]):
        _check(v, spec["then"], path)
    if "enum" in spec or "const" in spec:
        choices = spec.get("enum", [spec.get("const")])
        check(any(type(v) is type(c) and v == c for c in choices), "unexpected value")
    kind = spec.get("type")
    if not kind:
        return
    if kind == "object":
        check(isinstance(v, dict), "expected an object")
        check(set(spec.get("required", ())) <= v.keys(), "missing required fields")
        check(len(v) >= spec.get("minProperties", 0), "empty object")
        for key, value in v.items():
            field = spec.get("properties", {}).get(key)
            patterns = spec.get("patternProperties", {})
            matches = [rule for pattern, rule in patterns.items() if re.search(pattern, key)] if patterns else ()
            if field is None and not matches:
                field = spec.get("additionalProperties", True)
            if field is not None:
                check(field is not False, f"unknown field {key}")
                _check(value, field, f"{path}.{key}")
            for rule in matches:
                _check(value, rule, f"{path}.{key}")
    elif kind == "array":
        check(isinstance(v, list), "expected a list")
        check(spec.get("minItems", 0) <= len(v) <= spec.get("maxItems", len(v)), "invalid list length")
        for i, value in enumerate(v):
            _check(value, spec["items"], f"{path}[{i}]")
        if "contains" in spec:
            check(any(_matches(value, spec["contains"]) for value in v), "required value is missing")
        if spec.get("uniqueItems"):
            check(len({json.dumps(x, sort_keys=True) for x in v}) == len(v), "duplicate entries")
    elif kind == "string":
        check(isinstance(v, str), "expected a string")
        check(spec.get("minLength", 0) <= len(v) <= spec.get("maxLength", len(v)), "invalid string length")
        if "pattern" in spec:
            check(re.search(spec["pattern"], v) is not None, "invalid string")
    elif kind == "null":
        check(v is None, "expected null")
    elif kind == "boolean":
        check(type(v) is bool, "expected a boolean")
    elif kind in ("integer", "number"):
        valid = type(v) is int or (kind == "number" and type(v) is float and math.isfinite(v))
        check(valid, f"expected finite {kind}")
        check(spec.get("minimum", v) <= v <= spec.get("maximum", v), "outside supported range")
    else:
        raise RuntimeError(f"Unsupported schema type {kind}")


def structure(name, data):
    _check(data, schema(name), name)
    return data


def command_envelope(name, arguments):
    """Check argument names and document containers before interpreting their contents."""
    spec = schema(name)
    fields = {
        key: {"type": "object"} if "$ref" in field or field.get("type") == "object" else True
        for key, field in spec["properties"].items()
    }
    _check(arguments, {**spec, "properties": fields}, name)


def convert_length(value, source, target, rounding=None):
    """Convert integer lengths exactly, recording any explicit rounding policy."""
    spec = schema("common")["$defs"]["units"]
    for unit in (source, target):
        _check(unit, spec, "units")
    require(type(value) is int, "INVALID_SCHEMA", "Length must be an integer")
    scales = {"um": Fraction(1), "altium_coord": Fraction(127, 50000)}
    exact = value * scales[source["name"]] / scales[target["name"]]
    policies = {"floor": math.floor, "ceil": math.ceil, "nearest_even": round}
    require(
        rounding is None or isinstance(rounding, str) and rounding in policies,
        "INVALID_SCHEMA",
        "Unknown rounding policy",
    )
    require(
        exact.denominator == 1 or rounding is not None,
        "INEXACT_UNIT_CONVERSION",
        "Conversion needs an explicit rounding policy",
    )
    return {
        "value": int(exact) if rounding is None else policies[rounding](exact),
        "units": dict(target),
        "rounding": rounding,
    }


Lifecycle = StrEnum("Lifecycle", {s: s for s in schema("common")["$defs"]["lifecycle"]["enum"]})


def aggregate(checks):
    statuses = {c["status"] for c in checks}
    require(
        bool(statuses) and statuses <= {"PASS", "FAIL", "UNKNOWN", "NOT_RUN"},
        "INVALID_SCHEMA",
        "Checks need recognized statuses",
    )
    return next(s for s in ("FAIL", "UNKNOWN", "NOT_RUN", "PASS") if s in statuses)


def validate_check_report(report):
    structure("check-report.v1", report)
    checks = report["checks"]
    require(len({c["name"] for c in checks}) == len(checks), "INVALID_SCHEMA", "Duplicate checks")
    require(report["status"] == aggregate(checks), "INVALID_SCHEMA", "Inconsistent check summary")
    return report


def check_report(results, revision):
    checks = [
        {"name": name, "status": status, "source_revision": revision} for name, status in results.items()
    ]
    return validate_check_report(
        {"schema": "eda-ai-agent.check-report.v1", "checks": checks, "status": aggregate(checks)}
    )


def validate_receipt(receipt):
    structure("receipt.v1", receipt)
    if "checks" in receipt:
        validate_check_report(receipt["checks"])
    return receipt
