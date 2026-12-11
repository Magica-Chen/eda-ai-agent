"""Explicit upgrade of v1 fixture documents, using the original base for guarded edits."""

from __future__ import annotations

from copy import deepcopy
from fractions import Fraction
import math

from . import legacy
from .errors import require
from .model import validate_board, validate_patch, validate_task, with_copper_edits
from .storage import digest
from .geometry import connected_pad_pairs, connectivity_delta
from .support import kernel_board


UM = {"name": "um"}
RESTRICTIONS = ["track", "arc", "via", "copper", "smd_pad", "th_pad"]


def _object(kind, original, layers):
    item = deepcopy(original)
    if kind == "pads":
        size = 2 * item.pop("radius_um")
        item.update(shape="round", size_x=size, size_y=size, rotation=0)
    elif kind == "vias":
        occupied = item.pop("layers")
        indexes = sorted({layers.index(layer) for layer in occupied})
        require(
            len(indexes) >= 2 and indexes == list(range(indexes[0], indexes[-1] + 1)),
            "INVALID_SPAN",
            "Legacy via does not occupy a contiguous span",
        )
        item.update(
            span=[layers[indexes[0]], layers[indexes[-1]]],
            diameter=2 * item.pop("radius_um"),
            drill=item.pop("drill_um"),
        )
    elif kind == "tracks":
        item["width"] = item.pop("width_um")
    elif kind == "keepouts":
        item["restrictions"] = RESTRICTIONS.copy()
    return item


def upgrade_board(original):
    legacy.validate_board(original)
    source = digest(original)
    rules = []

    def add_rule(name, kind, values, **extra):
        rules.append(
            {
                "name": name,
                "kind": kind,
                "values": values,
                "priority": len(rules),
                "enabled": True,
                "scope1": "All",
                "scope2": "All",
                "mandatory": True,
                "origin": "project_hard",
                "source_revision": source,
                **extra,
            }
        )

    for field, kind, key in (
        ("clearance_um", "clearance", "clearance"),
        ("min_width_um", "width", "min"),
        ("edge_clearance_um", "edge_clearance", "clearance"),
    ):
        add_rule(kind, kind, {key: original["rules"][field]})
    for net, kinds in original.get("net_constraints", {}).items():
        require(
            isinstance(kinds, list) and all(isinstance(k, str) and k for k in kinds),
            "INVALID_SCHEMA",
            "Legacy net constraints must name their requirements",
        )
        for kind in dict.fromkeys(kinds):
            add_rule(
                f"{net}/{kind}", "legacy_requirement", {"requirement": kind}, nets=[net], supported=False
            )
    x0, y0, x1, y1 = original["outline"]
    corners = [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]]
    layers = original["layers"]
    board = {
        "schema": "eda-ai-agent.board.v2",
        "board_id": original["board_id"],
        "revision": original["revision"],
        "units": dict(UM),
        "y_axis": "up",
        "outline": {"vertices": [{"kind": "line", "at": p} for p in corners], "cutouts": []},
        "layers": [{"id": v, "name": v, "kind": "signal", "order": i} for i, v in enumerate(layers)],
        "constraints": {"schema": "eda-ai-agent.constraints.v1", "units": dict(UM), "rules": rules},
        "protected_nets": deepcopy(original.get("protected_nets", [])),
        "coverage": {"unknown": [], "unsupported": []},
        "arcs": [],
        "regions": [],
        "fills": [],
        "polygons": [],
    }
    for kind in ("pads", "tracks", "vias", "keepouts"):
        board[kind] = [_object(kind, item, layers) for item in original[kind]]
    return validate_board(board)


def upgrade_task(original, old_board):
    board = upgrade_board(old_board)
    legacy.validate_task(old_board, original)
    task = deepcopy(original)
    for field in ("width", "grid", "via_diameter", "via_drill"):
        if field + "_um" in task:
            task[field] = task.pop(field + "_um")
    layers = old_board["layers"]
    task.update(
        schema="eda-ai-agent.task.v2",
        units=dict(UM),
        route_layers=task.pop("allowed_layers"),
        via_spans=[[layers[0], layers[-1]]] if task["max_vias"] else [],
    )
    task.setdefault("mode", "agent_only")
    task.setdefault("task_id", digest(original))
    task.setdefault("allow_delete_ids", [])
    exclusions = [
        {"name": rule["name"], "reason": f"Legacy net_constraints applies only to {rule['nets'][0]}."}
        for rule in board["constraints"]["rules"]
        if rule["kind"] == "legacy_requirement" and task["net"] not in rule["nets"]
    ]
    if exclusions:
        task["excluded_rules"] = exclusions
    return validate_task(board, task)


def upgrade_patch(original, old_board):
    fields = {
        "schema",
        "operation_id",
        "board_id",
        "base_fingerprint",
        "task",
        "delete_ids",
        "add_tracks",
        "add_vias",
    }
    require(
        isinstance(original, dict)
        and fields <= original.keys() <= fields | {"evidence"}
        and original["schema"] == "eda-ai-agent.patch.v1",
        "INVALID_SCHEMA",
        "Expected a v1 patch",
    )
    board = upgrade_board(old_board)
    require(
        original["board_id"] == old_board["board_id"] and original["base_fingerprint"] == digest(old_board),
        "STALE_SNAPSHOT",
        "Upgrade requires the matching original board",
    )
    task = upgrade_task(original["task"], old_board)
    ids = original["delete_ids"]
    require(
        isinstance(ids, list) and all(isinstance(i, str) for i in ids) and len(ids) == len(set(ids)),
        "INVALID_SCHEMA",
        "Invalid legacy delete IDs",
    )
    old = {item["id"]: (kind, item) for kind in ("track", "via") for item in board[kind + "s"]}
    require(set(ids) <= old.keys(), "NOT_FOUND", "Cannot establish old deletion values")
    legacy_after = deepcopy(old_board)
    for kind in ("tracks", "vias"):
        additions = original["add_" + kind]
        require(isinstance(additions, list), "INVALID_SCHEMA", "Expected additions list")
        legacy_after[kind] = [item for item in old_board[kind] if item["id"] not in ids] + additions
    legacy.validate_board(legacy_after)
    patch = {
        "schema": "eda-ai-agent.patch.v2",
        "operation_id": original["operation_id"],
        "board_id": board["board_id"],
        "base_fingerprint": digest(board),
        "constraint_fingerprint": digest(board["constraints"]),
        "units": dict(UM),
        "task": task,
        "updates": [],
        "add_arcs": [],
        "max_mutations": 288,
        "deletions": [
            {"id": i, "kind": old[i][0], "old": {k: v for k, v in old[i][1].items() if k != "id"}}
            for i in ids
        ],
    }
    for kind in ("tracks", "vias"):
        additions = original["add_" + kind]
        patch["add_" + kind] = [_object(kind, item, old_board["layers"]) for item in additions]
    after = with_copper_edits(board, set(ids), patch["add_tracks"], patch["add_vias"])
    # V1 allowed additional pad pairs to connect. Preserve the proposed geometry's actual delta.
    validate_board(after)
    before_pairs = connected_pad_pairs(kernel_board(board, task))
    after_pairs = connected_pad_pairs(kernel_board(after, task))
    patch["expected_connectivity_delta"] = connectivity_delta(before_pairs, after_pairs)
    if "evidence" in original:
        evidence = deepcopy(original["evidence"])
        allowed = {
            "algorithm",
            "expansions",
            "length_um",
            "via_count",
            "search_cost",
            "native_drc",
            "optimality_scope",
        }
        require(
            isinstance(evidence, dict) and evidence.keys() <= allowed, "INVALID_SCHEMA", "Unknown v1 evidence"
        )
        if "length_um" in evidence:
            value = evidence.pop("length_um")
            require(
                type(value) is int or (type(value) is float and math.isfinite(value)),
                "INVALID_SCHEMA",
                "Invalid legacy length",
            )
            ratio = Fraction(value)
            evidence["legacy_length_ratio"] = [ratio.numerator, ratio.denominator]
        if "search_cost" in evidence:
            evidence["legacy_search_cost"] = evidence.pop("search_cost")
        patch["evidence"] = evidence
    return validate_patch(board, patch)


def upgrade(document, old_board=None):
    require(isinstance(document, dict), "INVALID_SCHEMA", "Expected a v1 document")
    kind = document.get("schema")
    if kind == "eda-ai-agent.board.v1":
        return upgrade_board(document)
    require(
        kind in ("eda-ai-agent.task.v1", "eda-ai-agent.patch.v1") and isinstance(old_board, dict),
        "INVALID_SCHEMA",
        "A v1 task or patch requires its original v1 board",
    )
    return (
        upgrade_task(document, old_board) if kind.endswith("task.v1") else upgrade_patch(document, old_board)
    )
