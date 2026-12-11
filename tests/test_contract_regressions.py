import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from referencing import Registry, Resource

from eda_ai_agent.capabilities import registry
from eda_ai_agent.contracts import _check, schema, structure, validate_receipt
from eda_ai_agent.errors import EdaError
from eda_ai_agent.geometry import collisions, connected_pad_pairs
from eda_ai_agent.migration import upgrade_board, upgrade_patch
from eda_ai_agent.model import validate_board, validate_patch, validate_task
from eda_ai_agent.service import Service
from eda_ai_agent.storage import digest
from eda_ai_agent.support import kernel_board


ROOT = Path(__file__).resolve().parents[1]


def example(path):
    return json.loads((ROOT / "examples" / path).read_text())


def insert_midlayer(board, kind="signal"):
    board["layers"][-1]["order"] = 2
    board["layers"].append({"id": "Mid", "name": "Mid", "order": 1, "kind": kind})


@pytest.mark.parametrize(
    "kind,nets,scope",
    [
        ("legacy_requirement", ["SIGNAL"], "All"),
        ("clearance", [], "InNet('SIGNAL')"),
        ("clearance", ["OTHER"], "All"),
        ("clearance", [], "All"),
    ],
)
def test_rule_exclusion_cannot_override_net_or_known_kind(board, task, kind, nets, scope):
    rule = {
        **board["constraints"]["rules"][0],
        "name": "extra",
        "kind": kind,
        "scope1": scope,
        "values": {"clearance": 2000} if kind == "clearance" else {"requirement": "diff_pair"},
    }
    if nets:
        rule["nets"] = nets
    board["constraints"]["rules"].append(rule)
    validate_board(board)
    if scope != "All" or nets:
        with pytest.raises(EdaError) as exc:
            kernel_board(board, task)
        assert exc.value.code == "UNSUPPORTED_CONSTRAINT"
    task["excluded_rules"] = [{"name": "extra", "reason": "Claimed outside corridor"}]
    for check in (validate_task, kernel_board):
        with pytest.raises(EdaError) as exc:
            check(board, task)
        assert exc.value.code == "UNSUPPORTED_CONSTRAINT"


def test_proposal_reports_transitive_pad_pairs(board, task, tmp_path):
    board["keepouts"] = []
    source = board["pads"][0]
    third = {**source, "id": "P3", "at": [3000, 4000]}
    board["pads"].append(third)
    board["tracks"].append(
        {
            "id": "existing",
            "net": source["net"],
            "layer": "Top",
            "a": source["at"],
            "b": third["at"],
            "width": task["width"],
        }
    )
    task["source"] = third["id"]
    service = Service(tmp_path)
    service.init(board)
    patch = service.propose(task)["candidate"]
    assert patch["expected_connectivity_delta"] == {
        "connect": [["J1.1", "P3"], ["J1.1", "U1.1"]],
        "disconnect": [],
    }
    service.apply(patch)
    assert service.verify()["unconnected_pad_pairs"] == []


@pytest.mark.parametrize("overlap", [True, False])
def test_no_net_pads_check_clearance_and_never_require_connectivity(board, tmp_path, overlap):
    a, b = board["pads"]
    a["net"] = b["net"] = ""
    if overlap:
        b["at"] = list(a["at"])
    service = Service(tmp_path)
    service.init(board)
    report = service.verify()
    assert report["unconnected_pad_pairs"] == []
    assert connected_pad_pairs(kernel_board(board)) == set()
    assert report["geometry"] == ("FAIL" if overlap else "PASS_SUPPORTED_SUBSET")
    assert [v["objects"] for v in report["violations"]] == ([["J1.1", "U1.1"]] if overlap else [])


def test_registry_separates_native_probes_from_fixture_capabilities():
    result = registry()
    structure("capabilities.v1", result)
    entries = {c["name"]: c for c in result["commands"]}
    for name in ("native.apply", "native.preview", "native.capture"):
        assert name not in result["supported"]
        assert "mcp" in entries[name]["interfaces"]
    assert "mcp" in entries["route.apply"]["interfaces"]
    assert "mcp" in entries["bundle.run"]["interfaces"]
    assert entries["native.drc"]["implementation_state"] == "planned"


def test_partial_multilayer_pad_cannot_hide_inner_layer_collision(board, task):
    insert_midlayer(board)
    pad = board["pads"][0]
    pad["layers"] = ["Bottom", "Top"]
    board["tracks"] = [
        {
            "id": "inner-track",
            "net": "OTHER",
            "layer": "Mid",
            "a": [1000, 3500],
            "b": [1000, 4500],
            "width": 200,
        }
    ]
    validate_board(board)
    with pytest.raises(EdaError) as exc:
        kernel_board(board, task)
    assert exc.value.code == "UNSUPPORTED_GEOMETRY"
    assert pad["id"] in exc.value.details["object_ids"]
    pad["layers"].append("Mid")
    assert any(
        v["layer"] == "Mid" and pad["id"] in v["objects"] for v in collisions(kernel_board(board, task))
    )


def test_legacy_via_layer_membership_is_unordered_but_contiguous():
    old = example("board.v1.json")
    old["layers"].insert(1, "Mid")
    via = {
        "id": "via",
        "net": "SIGNAL",
        "at": [2000, 4000],
        "radius_um": 300,
        "drill_um": 200,
        "layers": ["Bottom", "Mid", "Bottom", "Top"],
    }
    old["vias"].append(via)
    assert upgrade_board(old)["vias"][0]["span"] == ["Top", "Bottom"]
    via["layers"] = ["Bottom", "Top"]
    with pytest.raises(EdaError) as exc:
        upgrade_board(old)
    assert exc.value.code == "INVALID_SPAN"


@pytest.mark.parametrize(
    "kind,old,new,code",
    [
        ("track", {"width": 200}, {"a": [100, 100], "b": [100, 100]}, "INVALID_SCHEMA"),
        ("via", {"diameter": 400}, {"diameter": 200, "drill": 300}, "INVALID_SCHEMA"),
        ("via", {"drill": 100}, {"stack": [{"layer": "Missing", "diameter": 300}]}, "INVALID_SPAN"),
        ("via", {"drill": 100}, {"stack": [{"layer": "Top", "diameter": 300}] * 2}, "INVALID_SCHEMA"),
        ("via", {"span": ["Top", "Mid"]}, {"stack": [{"layer": "Bottom", "diameter": 300}]}, "INVALID_SPAN"),
        ("via", {"diameter": 200, "drill": 200}, {"drill": 100}, "INVALID_SCHEMA"),
    ],
)
def test_update_fields_obey_primitive_invariants(board, kind, old, new, code):
    insert_midlayer(board)
    patch = example("output/candidate.json")
    patch["updates"] = [{"id": "existing", "kind": kind, "old": old, "new": new}]
    with pytest.raises(EdaError) as exc:
        validate_patch(board, patch)
    assert exc.value.code == code


def test_update_checks_partial_fields_against_current_via(board):
    board["vias"] = [
        {
            "id": "existing",
            "net": "SIGNAL",
            "at": [2000, 4000],
            "span": ["Top", "Bottom"],
            "diameter": 400,
            "drill": 200,
        }
    ]
    patch = example("output/candidate.json")
    patch["updates"] = [{"id": "existing", "kind": "via", "old": {"net": "SIGNAL"}, "new": {"drill": 400}}]
    with pytest.raises(EdaError) as exc:
        validate_patch(board, patch)
    assert exc.value.code == "INVALID_SCHEMA"
    patch["updates"][0]["new"]["drill"] = 300
    assert validate_patch(board, patch) == patch


@pytest.mark.parametrize("bad_id", ["op1\n", "op1\r", "op1\r\n"])
def test_operation_id_rejects_line_breaks_in_published_and_runtime_contracts(board, bad_id):
    resources = Registry().with_resources(
        (s["$id"], Resource.from_contents(s))
        for p in (ROOT / "schemas").glob("*.json")
        for s in [json.loads(p.read_text())]
    )
    for key, path, check in [
        ("patch.v2", "output/candidate.json", lambda p: validate_patch(board, p)),
        ("receipt.v1", "output/receipt.json", validate_receipt),
    ]:
        document = example(path)
        document["operation_id"] = bad_id
        assert not Draft202012Validator(schema(key), registry=resources).is_valid(document)
        with pytest.raises(EdaError) as exc:
            check(document)
        assert exc.value.code == "INVALID_SCHEMA"


@pytest.mark.parametrize("number", [float("nan"), float("inf"), -float("inf")])
def test_invalid_legacy_length_is_a_contract_refusal(number, task):
    old = example("board.v1.json")
    v1_task = {
        k: v
        for k, v in task.items()
        if k not in ("schema", "units", "route_layers", "via_spans", "width", "grid")
    }
    v1_task.update(
        schema="eda-ai-agent.task.v1", allowed_layers=task["route_layers"], width_um=250, grid_um=250
    )
    patch = {
        "schema": "eda-ai-agent.patch.v1",
        "operation_id": "old",
        "board_id": old["board_id"],
        "base_fingerprint": digest(old),
        "task": v1_task,
        "add_tracks": [],
        "add_vias": [],
        "delete_ids": [],
        "evidence": {"length_um": number},
    }
    with pytest.raises(EdaError) as exc:
        upgrade_patch(patch, old)
    assert exc.value.code == "INVALID_SCHEMA"


def test_duplicate_legacy_constraints_preserve_distinct_requirements_in_order():
    old = example("board.v1.json")
    old["net_constraints"] = {"USB": ["diff_pair", "length", "diff_pair"], "SIGNAL": ["diff_pair"]}
    rules = upgrade_board(old)["constraints"]["rules"]
    assert [r["name"] for r in rules if r["kind"] == "legacy_requirement"] == [
        "USB/diff_pair",
        "USB/length",
        "SIGNAL/diff_pair",
    ]


def test_schema_default_allows_additional_properties_but_closed_objects_refuse():
    spec = {"type": "object", "properties": {"value": {"type": "integer"}}}
    sample = {"value": 1, "extra": "extension"}
    assert Draft202012Validator(spec).is_valid(sample)
    _check(sample, spec, "example")
    with pytest.raises(EdaError):
        _check(sample, {**spec, "additionalProperties": False}, "example")


def test_signal_only_task_can_route_beside_a_plane(board, task, tmp_path):
    insert_midlayer(board, "plane")
    board["fills"].append(
        {"id": "plane-copper", "net": "GND", "layer": "Mid", "rect": [500, 500, 11500, 7500], "rotation": 0}
    )
    service = Service(tmp_path)
    service.init(board)
    patch = service.propose(task)["candidate"]
    service.apply(patch)
    assert service.snapshot()["board"]["fills"] == board["fills"]
    with pytest.raises(EdaError) as exc:
        service.verify()
    assert exc.value.code == "UNSUPPORTED_GEOMETRY"


@pytest.mark.parametrize(
    "route_layers,spans", [(["Top", "Mid"], []), (["Top", "Bottom"], [["Top", "Bottom"]])]
)
def test_task_cannot_route_on_or_authorize_vias_across_plane(board, task, route_layers, spans):
    insert_midlayer(board, "plane")
    task.update(
        route_layers=route_layers, via_spans=spans, max_vias=len(spans), via_diameter=600, via_drill=300
    )
    with pytest.raises(EdaError) as exc:
        kernel_board(board, task)
    assert exc.value.code == "UNSUPPORTED_GEOMETRY"
    assert "Mid" in exc.value.details["object_ids"]


def test_odd_pad_and_via_diameters_keep_half_unit_radii(board):
    board["pads"][0].update(size_x=601, size_y=601)
    board["vias"] = [
        {
            "id": "v",
            "net": "SIGNAL",
            "span": ["Top", "Bottom"],
            "at": [3000, 4000],
            "diameter": 501,
            "drill": 201,
        }
    ]
    projected = kernel_board(board)
    assert projected["pads"][0]["radius"] == 300.5
    assert projected["vias"][0]["radius"] == 250.5


def test_deletion_on_untouched_plane_is_refused(board, task):
    insert_midlayer(board, "plane")
    board["tracks"] = [
        {
            "id": "plane-track",
            "net": task["net"],
            "layer": "Mid",
            "a": [1500, 4000],
            "b": [2000, 4000],
            "width": task["width"],
        }
    ]
    task["allow_delete_ids"] = ["plane-track"]
    with pytest.raises(EdaError) as exc:
        kernel_board(board, task)
    assert exc.value.code == "UNSUPPORTED_GEOMETRY"
    assert "plane-track" in exc.value.details["object_ids"]


def test_plane_pad_with_unknown_hole_span_remains_a_blocker(board, task):
    insert_midlayer(board, "plane")
    pad = {
        **board["pads"][0],
        "id": "mount",
        "net": "",
        "layers": ["Mid"],
        "hole": {"shape": "round", "size": 150},
    }
    board["pads"].append(pad)
    validate_board(board)
    with pytest.raises(EdaError) as exc:
        kernel_board(board, task)
    assert exc.value.code == "UNSUPPORTED_GEOMETRY"
    assert pad["id"] in exc.value.details["object_ids"]
