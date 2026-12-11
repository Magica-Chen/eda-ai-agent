import copy
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from eda_ai_agent.contracts import (
    Lifecycle,
    check_report,
    convert_length,
    schema,
    structure,
    validate_check_report,
    validate_receipt,
)
from eda_ai_agent.errors import EdaError
from eda_ai_agent.migration import upgrade, upgrade_board
from eda_ai_agent.model import validate_board, validate_constraints, validate_patch, validate_task
from eda_ai_agent.routing import propose
from eda_ai_agent.service import Service, inspect_patch
from eda_ai_agent.storage import digest
from eda_ai_agent.support import kernel_board

ROOT = Path(__file__).resolve().parents[1]
UM = {"name": "um"}
COORD = {"name": "altium_coord", "per_mil": 10000}


def refusal(code, f, *args):
    with pytest.raises(EdaError) as error:
        f(*args)
    assert error.value.code == code
    return error.value.details


def test_length_conversion():
    assert convert_length(50000, COORD, UM)["value"] == 127
    assert convert_length(-127, UM, COORD)["value"] == -50000
    refusal("INEXACT_UNIT_CONVERSION", convert_length, 1, COORD, UM)
    for policy, n in [("floor", -1), ("ceil", 0), ("nearest_even", 0)]:
        assert convert_length(-1, COORD, UM, policy) == {"value": n, "units": UM, "rounding": policy}
    refusal("INVALID_SCHEMA", convert_length, 1.25, UM, COORD)
    refusal("INVALID_SCHEMA", convert_length, 1, {"name": "altium_coord", "per_mil": 254}, UM)


def test_units_on_every_boundary(board, task):
    patch = propose(board, task)
    refusal("UNIT_MISMATCH", inspect_patch, board, {**patch, "units": COORD})
    refusal("UNIT_MISMATCH", validate_task, board, {**task, "units": COORD})
    board["units"] = COORD
    refusal("UNIT_MISMATCH", validate_board, board)
    board["constraints"]["units"] = COORD
    task["units"] = COORD
    board["pads"][0]["at"][0] += 1
    task["grid"] = 1
    # A native integer can be represented without ever going through micrometres.
    validate_board(board)
    assert kernel_board(board, task)["pads"][0]["at"][0] == 1001


@pytest.mark.parametrize("field", ["protected_nets", "allow_delete_ids"])
def test_name_lists_reject_strings(board, task, field):
    refusal("INVALID_SCHEMA", validate_task, board, {**task, field: "SIGNAL"})
    if field == "protected_nets":
        refusal("INVALID_SCHEMA", validate_board, {**board, field: "PART_OF_SIGNAL"})


def test_deterministic_proposals(board, task):
    first = propose(board, task)
    assert propose(copy.deepcopy(board), copy.deepcopy(task)) == first
    assert first["add_tracks"][0]["id"] == first["operation_id"] + "-t0"
    assert propose(board, {**task, "task_id": "another"})["operation_id"] != first["operation_id"]


@pytest.mark.parametrize("shape", ["rect", "roundrect", "octagon", "custom"])
def test_drilled_pad_requires_an_entry_on_its_land(board, task, shape):
    pad = board["pads"][0]
    pad.update(
        shape=shape,
        rotation=45,
        owner="U1",
        pad_name="1",
        plated=True,
        hole={"shape": "slot", "size": 50, "width": 100, "rotation": 45},
        native={"address": "1234", "kind": "ePadObject"},
    )
    pad["stack"] = [{"layer": "Top", "shape": shape, "size_x": 600, "size_y": 300, "offset": [20, 0]}]
    validate_board(board)
    code = "UNSUPPORTED_GEOMETRY" if shape in ("custom","roundrect") else "UNSUPPORTED_PAD_ACCESS"
    assert pad["id"] in refusal(code, propose, board, task)["object_ids"]


def test_foreign_rectangular_pad_is_preserved(board, task):
    item = {
        **board["pads"][0],
        "id": "outside",
        "net": "OTHER",
        "shape": "rect",
        "size_x": 10,
        "size_y": 10,
        "at": [200, 200],
    }
    board["pads"].append(item)
    after, _ = inspect_patch(board, propose(board, task))
    assert after["pads"][-1] == item
    item["at"] = [480, 600]
    after,_=inspect_patch(board,propose(board,task))
    assert after["pads"][-1]==item


def test_outline_arc_cutout_and_native_primitives(board, task):
    loop = [
        {"kind": "line", "at": [0, 0]},
        {
            "kind": "arc",
            "at": [200, 0],
            "center": [100, 0],
            "radius": 100,
            "start_angle": 180,
            "end_angle": 360,
        },
        {"kind": "line", "at": [0, 0]},
    ]
    board["outline"]["cutouts"].append(loop)
    contours = {"outer": loop, "holes": []}
    board["regions"] = [{"id": "cut", "net": "", "kind": "cutout", "layer": "Top", "contours": contours}]
    board["polygons"] = [{"id": "p", "net": "SIGNAL", "layer": "Top", "contours": contours, "poured": True}]
    board["fills"] = [
        {"id": "f", "net": "OTHER", "layer": "Top", "rect": [500, 600, 900, 1000], "rotation": 45}
    ]
    board["keepouts"][0]["restrictions"] = ["via"]
    board["coverage"]["unknown"].append({"id": "unread", "kind": "plane", "reason": "missing geometry"})
    validate_board(board)
    ids = refusal("UNSUPPORTED_GEOMETRY", propose, board, task)["object_ids"]
    assert "board_outline" in ids  # Cutout touches the outer boundary.
    board["outline"]["vertices"].pop()
    refusal("INVALID_SCHEMA", validate_board, board)


def test_rules_and_exclusions(board, task):
    native = {
        **board["constraints"]["rules"][0],
        "name": "PairGap",
        "kind": "differential_pair",
        "origin": "native_rule",
        "values": {"descriptor": "gap controlled by pair"},
    }
    board["constraints"]["rules"].append(native)
    validate_board(board)
    assert refusal("UNSUPPORTED_CONSTRAINT", propose, board, task)["rule"] == "PairGap"
    exclusion = {
        "name": "PairGap",
        "reason": "Only USB_P and USB_N are members. SIGNAL is outside this pair.",
    }
    patch = propose(board, {**task, "excluded_rules": [exclusion]})
    assert patch["task"]["excluded_rules"] == [exclusion]
    native["supported"] = True
    refusal("INVALID_SCHEMA", validate_constraints, board["constraints"])
    native.update(supported=False, enabled=False)
    assert propose(board, task)["add_tracks"]
    native.update(enabled=True, origin="recommendation", mandatory=False)
    assert propose(board, task)["add_tracks"]


def multilayer(board, task):
    board["layers"][-1]["order"] = 2
    board["layers"].append({"id": "Inner", "name": "Inner signal", "order": 1, "kind": "signal"})
    task.update(
        route_layers=["Top", "Bottom"],
        via_spans=[["Top", "Bottom"]],
        max_vias=1,
        grid=1000,
        via_diameter=600,
        via_drill=300,
    )
    board["pads"][1]["layers"] = ["Bottom"]
    board["keepouts"] = []


def test_via_occupies_unauthorized_intermediate_route_layer(board, task):
    multilayer(board, task)
    patch = propose(board, task)
    assert len(patch["add_vias"]) == 1
    assert patch["add_vias"][0]["span"] == ["Top", "Bottom"]
    inspect_patch(board, patch)
    board["keepouts"].append(
        {
            "id": "inner-blocker",
            "layers": ["Inner"],
            "rect": [0, 0, 12000, 8000],
            "restrictions": ["track", "arc", "via", "copper", "smd_pad", "th_pad"],
        }
    )
    patch["base_fingerprint"] = digest(board)
    refusal("GEOMETRY_REJECTED", inspect_patch, board, patch)
    refusal("NO_PATH_IN_SEARCH_GRAPH", propose, board, task)
    board["keepouts"] = []
    task["via_spans"] = []
    refusal("NO_PATH_IN_SEARCH_GRAPH", propose, board, task)


def test_reversed_missing_and_blind_spans(board, task):
    multilayer(board, task)
    for span in (["Bottom", "Top"], ["Top", "Ghost"]):
        refusal("INVALID_SPAN", validate_task, board, {**task, "via_spans": [span]})
    refusal("NO_PATH_IN_SEARCH_GRAPH", propose, board, {**task, "via_spans": [["Top", "Inner"]]})
    via = {
        "id": "v",
        "at": [1000, 4000],
        "net": "SIGNAL",
        "span": ["Inner", "Bottom"],
        "diameter": 600,
        "drill": 300,
    }
    board["vias"] = [via]
    validate_board(board)
    assert kernel_board(board,task)["vias"][0]["layers"]==["Inner","Bottom"]
    via["span"] = ["Bottom", "Inner"]
    refusal("INVALID_SPAN", validate_board, board)


def test_guarded_patch_forms(service, board, task):
    patch = service.propose(task)["candidate"]
    identity = patch["add_tracks"][0]["id"]
    arc = {
        "id": "arc1",
        "net": "SIGNAL",
        "layer": "Top",
        "center": [3000, 4000],
        "radius": 250,
        "start_angle": 0,
        "end_angle": 90,
        "width": 250,
    }
    for extra in (
        {"add_arcs": [arc]},
        {"updates": [{"kind": "track", "id": "old", "old": {"width": 250}, "new": {"width": 300}}]},
    ):
        candidate = {**patch, **extra}
        validate_patch(board, candidate)
        refusal("UNSUPPORTED_GEOMETRY", service.preview, candidate)
    refusal("STALE_CONSTRAINTS", service.apply, {**patch, "constraint_fingerprint": "0" * 64})
    refusal("EDIT_BUDGET_EXCEEDED", service.apply, {**patch, "max_mutations": 1})
    refusal(
        "CONNECTIVITY_DELTA_MISMATCH",
        service.apply,
        {**patch, "expected_connectivity_delta": {"connect": [], "disconnect": []}},
    )
    assert service.snapshot()["board"]["revision"] == 0
    service.apply(patch)
    task["allow_delete_ids"] = [x["id"] for x in patch["add_tracks"]]
    replacement = service.propose(task)["candidate"]
    guard = next(r for r in replacement["deletions"] if r["id"] == identity)
    guard["old"]["width"] += 1
    refusal("STALE_OBJECT", service.apply, replacement)
    assert service.snapshot()["board"]["revision"] == 1


@pytest.mark.parametrize(
    "statuses,expected",
    [
        (["PASS"], "PASS"),
        (["PASS", "UNKNOWN"], "UNKNOWN"),
        (["PASS", "NOT_RUN"], "NOT_RUN"),
        (["UNKNOWN", "NOT_RUN"], "UNKNOWN"),
        (["UNKNOWN", "FAIL", "NOT_RUN"], "FAIL"),
    ],
)
def test_check_aggregation(statuses, expected):
    report = check_report(dict(zip(("a", "b", "c"), statuses)), "fixture-rev")
    assert report["status"] == expected
    assert all(c["source_revision"] == "fixture-rev" for c in report["checks"])
    if expected != "PASS":
        refusal("INVALID_SCHEMA", validate_check_report, {**report, "status": "PASS"})


def test_published_schema_parity(service, board, task):
    patch = service.propose(task)["candidate"]
    bundle = service.export_bundle(patch)
    receipt = service.apply(patch)
    registry = Registry().with_resources(
        (d["$id"], Resource.from_contents(d))
        for path in (ROOT / "schemas").glob("*.json")
        for d in [json.loads(path.read_text())]
    )
    cases = {
        "board.v2": (board, validate_board),
        "constraints.v1": (board["constraints"], validate_constraints),
        "task.v2": (task, lambda d: validate_task(board, d)),
        "patch.v2": (patch, lambda d: validate_patch(board, d)),
        "check-report.v1": (receipt["checks"], validate_check_report),
        "receipt.v1": (receipt, validate_receipt),
        "bundle.v1": (bundle, lambda d: structure("bundle.v1", d)),
    }
    for version, (valid, validate) in cases.items():
        spec = schema(version)
        Draft202012Validator.check_schema(spec)
        validator = Draft202012Validator(spec, registry=registry)
        assert validator.is_valid(valid), version
        validate(valid)
        for invalid in ({**valid, "unexpected": 1}, {**valid, "schema": "unversioned"}):
            assert not validator.is_valid(invalid)
            with pytest.raises(EdaError):
                validate(invalid)
    forged = {**receipt["checks"], "status": "PASS"}
    assert not Draft202012Validator(schema("check-report.v1"), registry=registry).is_valid(forged)
    refusal("INVALID_SCHEMA", validate_check_report, forged)
    assert {s.value for s in Lifecycle} == {
        "PROPOSED",
        "PRECHECKED",
        "PREPARED",
        "SENT",
        "APPLIED_UNVERIFIED",
        "READBACK_VERIFIED",
        "NATIVE_CHECKED",
        "SAVED",
        "REOPEN_VERIFIED",
        "ACCEPTED",
        "REJECTED",
        "IN_DOUBT",
    }


def test_capabilities_deferred_and_readable_without_workspace(tmp_path):
    from eda_ai_agent.mcp_server import Tools

    s = Service(tmp_path / "unused")
    result = s.capabilities()
    rows = result["commands"]
    assert len({r["name"] for r in rows}) == len(rows)
    assert {"place", "schematic", "library", "copper", "export", "relay"} <= {
        r["family"] for r in rows if r["implementation_state"] == "unsupported"
    }
    assert all(
        r["native_validation_state"] == "NOT_RUN" and r["input_schema"] and r["output_schema"] for r in rows
    )
    assert all(r["effect_class"] in {"read", "plan", "fixture_write", "native_write"} for r in rows)
    assert Tools(s).call("eda_capabilities", {}) == result
    for row in rows:
        for key in ("input_schema", "output_schema"):
            assert schema(row[key].removeprefix("eda-ai-agent."))
    structure("capabilities.v1", result)
    assert not s.root.exists()


def test_v1_fixture_round_trip_and_replay(tmp_path, board, task):
    old = json.loads((ROOT / "examples/board.v1.json").read_text())
    assert upgrade(old) == board
    old_task = {
        **task,
        "schema": "eda-ai-agent.task.v1",
        "width_um": task["width"],
        "grid_um": task["grid"],
        "allowed_layers": task["route_layers"],
    }
    for k in ("width", "grid", "route_layers", "via_spans", "units"):
        old_task.pop(k)
    s = Service(tmp_path / "a")
    with pytest.raises(EdaError):
        s.init(old)
    s.init(upgrade_board(old))
    assert upgrade(old_task, old) == task
    patch = s.propose(task)["candidate"]
    old_tracks = []
    for track in patch["add_tracks"]:
        row = dict(track)
        row["width_um"] = row.pop("width")
        old_tracks.append(row)
    legacy = {
        "schema": "eda-ai-agent.patch.v1",
        "operation_id": patch["operation_id"],
        "board_id": old["board_id"],
        "base_fingerprint": digest(old),
        "task": old_task,
        "delete_ids": [],
        "add_tracks": old_tracks,
        "add_vias": [],
        "evidence": {"length_um": 123.25},
    }
    migrated = upgrade(legacy, old)
    assert migrated["evidence"]["legacy_length_ratio"] == [493, 4]
    assert migrated["add_tracks"] == patch["add_tracks"]
    assert migrated["task"] == task
    assert (
        Service(tmp_path / "b").run_bundle(json.loads(json.dumps(s.export_bundle(migrated))))["backend"]
        == "fixture"
    )
    refusal("STALE_SNAPSHOT", upgrade, {**legacy, "base_fingerprint": "0" * 64}, old)
    assert old == json.loads((ROOT / "examples/board.v1.json").read_text())
    assert json.loads((ROOT / "skills/eda-ai-agent/assets/task.example.json").read_text()) == task
    assert json.loads((ROOT / "skills/eda-ai-agent/assets/board.example.json").read_text()) == board


def test_typed_rules_and_scopes(board, task):
    multilayer(board, task)
    template = board["constraints"]["rules"][0]
    rules = board["constraints"]["rules"]
    rules.extend(
        [
            {**template, "name": "drilling", "kind": "via_style", "values": {"diameter": 600, "drill": 300}},
            {**template, "name": "layers", "kind": "routing_layers", "values": {"layers": ["Top", "Bottom"]}},
        ]
    )
    validate_board(board)
    assert propose(board, task)["add_vias"]
    refusal("UNSUPPORTED_CONSTRAINT", propose, board, {**task, "via_drill": 299})
    rules[-1]["values"]["layers"] = ["Top"]
    refusal("UNSUPPORTED_CONSTRAINT", propose, board, task)
    rules[-1]["values"]["layers"] = ["Missing"]
    refusal("INVALID_SCHEMA", validate_board, board)
    rules.pop()
    rules[-1].update(kind="unknown", nets=["OTHER"], values={"descriptor": "raw"})
    refusal("UNSUPPORTED_CONSTRAINT", propose, board, task)
    rules[-1].update(kind="width", values={"min": 100}, scope1="InNet('OTHER')")
    refusal("UNSUPPORTED_CONSTRAINT", propose, board, task)
    rules[-1]["mandatory"] = False
    refusal("INVALID_SCHEMA", validate_board, board)


def test_native_units_survive_patch_and_receipt(board, task, tmp_path):
    board["units"] = board["constraints"]["units"] = task["units"] = COORD.copy()
    task["width"] = 251
    service = Service(tmp_path)
    service.init(board)
    patch = service.propose(task)["candidate"]
    receipt = service.apply(patch)
    assert all(t["width"] == 251 for t in service.snapshot()["board"]["tracks"])
    assert receipt["after_fingerprint"] == service.snapshot()["fingerprint"]
    assert all(c["source_revision"] == receipt["after_fingerprint"] for c in receipt["checks"]["checks"])


def test_full_legacy_geometry_round_trip():
    old = json.loads((ROOT / "examples/board.v1.json").read_text())
    old["tracks"] = [
        {"id": "track-1", "net": "OTHER", "a": [123, 456], "b": [234, 567], "layer": "Top", "width_um": 201}
    ]
    old["vias"] = [
        {
            "id": "via-1",
            "net": "OTHER",
            "at": [234, 567],
            "layers": ["Top", "Bottom"],
            "radius_um": 263,
            "drill_um": 99,
        }
    ]
    v2 = json.loads(json.dumps(upgrade(old)))
    corners = [p["at"] for p in v2["outline"]["vertices"]]
    rules = {r["kind"]: r["values"] for r in v2["constraints"]["rules"]}
    restored = {
        "schema": "eda-ai-agent.board.v1",
        "board_id": v2["board_id"],
        "revision": v2["revision"],
        "y_axis": v2["y_axis"],
        "units": v2["units"]["name"],
        "outline": [*corners[0], *corners[2]],
        "layers": [s["name"] for s in v2["layers"]],
        "model_complete": not any(v2["coverage"].values()),
        "unsupported_constraints": [],
        "net_constraints": {},
        "protected_nets": v2["protected_nets"],
        "rules": {
            "clearance_um": rules["clearance"]["clearance"],
            "edge_clearance_um": rules["edge_clearance"]["clearance"],
            "min_width_um": rules["width"]["min"],
        },
        "keepouts": [{k: v for k, v in x.items() if k != "restrictions"} for x in v2["keepouts"]],
    }
    restored["pads"] = [
        {**{k: x[k] for k in ("id", "net", "at", "layers")}, "radius_um": x["size_x"] // 2}
        for x in v2["pads"]
    ]
    restored["tracks"] = [
        {**{k: v for k, v in x.items() if k != "width"}, "width_um": x["width"]} for x in v2["tracks"]
    ]
    restored["vias"] = [
        {
            **{k: x[k] for k in ("id", "net", "at")},
            "layers": x["span"],
            "radius_um": x["diameter"] // 2,
            "drill_um": x["drill"],
        }
        for x in v2["vias"]
    ]
    assert restored == old


def test_unknown_guard_and_native_lock_are_refused(board, task):
    item = {
        "id": "old",
        "a": [1000, 4000],
        "b": [2000, 4000],
        "width": 250,
        "net": "SIGNAL",
        "layer": "Top",
        "native": {"address": "123", "kind": "track"},
    }
    board["tracks"].append(item)
    task["allow_delete_ids"] = ["old"]
    refusal("PROTECTED_OBJECT", propose, board, task)
    item["locked"] = False
    patch = propose(board, task)
    assert patch["deletions"][0]["old"]["native"]["address"] == "123"
    patch["deletions"][0]["old"]["misspelled"] = 7
    refusal("INVALID_SCHEMA", inspect_patch, board, patch)


def test_cli_registry_matches_service(tmp_path, capsys):
    from eda_ai_agent.cli import main

    assert main(["--workspace", str(tmp_path / "unused"), "capabilities"]) == 0
    assert json.loads(capsys.readouterr().out) == Service(tmp_path / "unused").capabilities()


def test_every_published_schema_uses_supported_validator_vocabulary():
    from eda_ai_agent.contracts import _check, resolve_ref

    # A witness for both acceptance and refusal ensures a type on this list
    # really has a runtime implementation (including when it occurs in oneOf).
    witnesses = {
        "array": ([], {}), "object": ({}, []), "string": ("", None), "boolean": (False, 0),
        "null": (None, False), "integer": (0, False), "number": (1.5, "1.5"),
    }
    annotations = {"$schema", "$id", "$defs", "description", "default"}
    assertions = {"$ref", "type", "oneOf", "allOf", "not", "if", "then", "enum", "const"}
    type_keywords = {
        "object": {"properties", "required", "patternProperties", "additionalProperties", "minProperties"},
        "array": {"items", "contains", "uniqueItems", "minItems", "maxItems"},
        "string": {"minLength", "maxLength", "pattern"},
        "integer": {"minimum", "maximum"}, "number": {"minimum", "maximum"},
    }

    def visit(node, path):
        if isinstance(node, bool):
            return
        kind = node.get("type")
        assert kind is None or isinstance(kind, str) and kind in witnesses, (path, kind)
        unknown = node.keys() - annotations - assertions - type_keywords.get(kind, set())
        assert not unknown, (path, unknown)
        if "$ref" in node:
            assert node.keys() <= annotations | {"$ref"}, path
            assert resolve_ref(node["$ref"]) is not None, path
        if "if" in node or "then" in node:
            assert "if" in node and "then" in node, path
        for key in ("$defs", "properties", "patternProperties"):
            for name, child in node.get(key, {}).items():
                visit(child, f"{path}/{key}/{name}")
        for key in ("oneOf", "allOf"):
            for i, child in enumerate(node.get(key, [])):
                visit(child, f"{path}/{key}/{i}")
        for key in ("items", "contains", "if", "then", "not", "additionalProperties"):
            if key in node:
                visit(node[key], f"{path}/{key}")

    for path in sorted((ROOT / "schemas").glob("*.json")):
        visit(json.loads(path.read_bytes()), path.name)
    for kind, (valid, invalid) in witnesses.items():
        spec = {"type": kind}
        _check(valid, spec, kind)
        refusal("INVALID_SCHEMA", _check, invalid, spec, kind)

    # Each assertion must actually reject a counterexample. This also catches
    # keywords that a future change might accidentally accept and ignore.
    for spec, invalid in [
        ({"$ref": "common.json#/$defs/operation-id"}, ""),
        ({"enum": [1]}, 2), ({"const": True}, 1),
        ({"oneOf": [True, True]}, 1), ({"allOf": [True, False]}, 1),
        ({"not": True}, 1), ({"if": True, "then": False}, 1),
        ({"type": "object", "properties": {"x": False}}, {"x": 1}),
        ({"type": "object", "required": ["x"]}, {}),
        ({"type": "object", "patternProperties": {"^x": False}}, {"xx": 1}),
        ({"type": "object", "additionalProperties": False}, {"unknown": 1}),
        ({"type": "object", "minProperties": 1}, {}),
        ({"type": "array", "items": False}, [1]),
        ({"type": "array", "items": True, "contains": {"const": 2}}, [1]),
        ({"type": "array", "items": True, "uniqueItems": True}, [1, 1]),
        ({"type": "array", "items": True, "minItems": 1}, []),
        ({"type": "array", "items": True, "maxItems": 0}, [1]),
        ({"type": "string", "maxLength": 0}, "x"), ({"type": "string", "minLength": 1}, ""),
        ({"type": "string", "pattern": "^x"}, "y"),
        ({"type": "integer", "minimum": 1}, 0), ({"type": "number", "maximum": 1}, 1.5),
    ]:
        refusal("INVALID_SCHEMA", _check, invalid, spec, str(spec))
