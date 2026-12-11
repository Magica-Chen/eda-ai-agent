"""Original v1 fixture validation, used only at the explicit migration boundary.

Coordinates are integer micrometres; y increases upward; copper layers top to bottom.
Only rectangles, round pads/vias and straight tracks are supported in this alpha.
"""
from __future__ import annotations
from .errors import require


def integer(v, name: str, minimum=None):
    require(type(v) is int, "INVALID_SCHEMA", f"{name} must be an integer")
    if minimum is not None:
        require(v >= minimum, "INVALID_SCHEMA", f"{name} must be >= {minimum}")
    return v


def point(p):
    require(isinstance(p, list) and len(p) == 2, "INVALID_SCHEMA", "Expected [x_um,y_um]")
    for value in p:
        integer(value, "coordinate")
    return p


def rectangle(r):
    require(isinstance(r, list) and len(r) == 4, "INVALID_SCHEMA", "Expected rectangle")
    for value in r:
        integer(value, "rectangle coordinate")
    require(r[0] < r[2] and r[1] < r[3], "INVALID_SCHEMA", "Empty/inverted rectangle")


def validate_board(b: dict) -> dict:
    require(isinstance(b, dict), "INVALID_SCHEMA", "Board must be an object")
    require(set(b) <= {"schema", "board_id", "revision", "units", "y_axis", "outline", "layers", "model_complete", "unsupported_constraints", "protected_nets", "net_constraints", "rules", "pads", "tracks", "vias", "keepouts"}, "UNSUPPORTED_MODEL_FIELD", "Unknown board data must not be silently ignored")
    require(b.get("schema") == "eda-ai-agent.board.v1", "INVALID_SCHEMA", "Unknown board schema")
    require(b.get("units") == "um" and b.get("y_axis") == "up", "INVALID_SCHEMA", "Wrong coordinate frame")
    require(isinstance(b.get("board_id"), str) and bool(b["board_id"]), "INVALID_SCHEMA", "board_id required")
    integer(b.get("revision"), "revision", 0)
    rectangle(b.get("outline"))
    layers = b.get("layers")
    require(isinstance(layers, list) and layers and all(isinstance(x, str) and x for x in layers),
            "INVALID_SCHEMA", "Layer names required")
    require(len(layers) == len(set(layers)), "INVALID_SCHEMA", "Duplicate layers")
    require(b.get("model_complete") is True, "INCOMPLETE_MODEL", "Do not route an incomplete projection")
    require(not b.get("unsupported_constraints"), "UNSUPPORTED_CONSTRAINT",
            "Mandatory constraints are not represented", constraints=b.get("unsupported_constraints"))
    require(isinstance(b.get("net_constraints", {}), dict), "INVALID_SCHEMA", "net_constraints must be an object")
    require(isinstance(b.get("protected_nets", []), list) and
            all(isinstance(net, str) for net in b.get("protected_nets", [])),
            "INVALID_SCHEMA", "protected_nets must be a list of names")
    rules = b.get("rules", {})
    require(isinstance(rules, dict) and set(rules) == {"clearance_um", "min_width_um", "edge_clearance_um"}, "UNSUPPORTED_CONSTRAINT", "Unsupported rule fields")
    for name in ("clearance_um", "min_width_um", "edge_clearance_um"):
        integer(rules.get(name), name, 0 if name != "min_width_um" else 1)
    seen = set()
    for kind in ("pads", "tracks", "vias", "keepouts"):
        require(isinstance(b.get(kind), list), "INVALID_SCHEMA", f"{kind} list required")
        for item in b[kind]:
            require(isinstance(item, dict), "INVALID_SCHEMA", "Object must be a mapping")
            allowed_keys = {"id", "net", "locked"} | ({"a", "b", "width_um", "layer"} if kind == "tracks" else {"at", "radius_um", "layers", "drill_um"} if kind == "vias" else {"at", "radius_um", "layers"} if kind == "pads" else {"rect", "layers"})
            require(set(item) <= allowed_keys, "UNSUPPORTED_MODEL_FIELD", "Unknown primitive fields")
            identity = item.get("id")
            require(isinstance(identity, str) and identity and identity not in seen,
                    "INVALID_SCHEMA", "Missing/duplicate object ID", object_id=identity)
            seen.add(identity)
            if kind == "keepouts":
                rectangle(item.get("rect"))
            elif kind == "tracks":
                point(item.get("a")); point(item.get("b"))
                require(item["a"] != item["b"], "INVALID_SCHEMA", "Zero-length track")
                integer(item.get("width_um"), "width_um", 1)
            else:
                point(item.get("at"))
                integer(item.get("radius_um"), "radius_um", 1)
                if kind == "vias":
                    integer(item.get("drill_um"), "drill_um", 1)
                    require(item["drill_um"] < 2 * item["radius_um"], "INVALID_SCHEMA", "Via annulus missing")
            occupied = [item.get("layer")] if kind == "tracks" else item.get("layers", [])
            require(isinstance(occupied, list) and occupied and all(isinstance(x,str) for x in occupied)
                    and set(occupied) <= set(layers), "INVALID_SCHEMA", "Unknown/empty object layers")
            if kind != "keepouts":
                require(isinstance(item.get("net"), str) and bool(item["net"]), "INVALID_SCHEMA", "Copper net required")
            require(type(item.get("locked", False)) is bool, "INVALID_SCHEMA", "locked must be boolean")
    return b


def find_pad(board: dict, identity: str) -> dict:
    match = next((p for p in board["pads"] if p["id"] == identity), None)
    require(match is not None, "NOT_FOUND", "Unknown pad", pad=identity)
    return match


def validate_task(board: dict, task: dict) -> dict:
    require(isinstance(task, dict), "INVALID_SCHEMA", "Task must be an object")
    require(set(task) <= {"schema", "mode", "task_id", "net", "source", "target", "allowed_layers", "width_um", "grid_um", "max_vias", "via_diameter_um", "via_drill_um", "corridor", "allow_delete_ids", "decision_summary", "constraint_sources"}, "UNSUPPORTED_CONSTRAINT", "Unknown task fields may contain requirements; refusing to ignore them")
    require(task.get("schema") == "eda-ai-agent.task.v1", "INVALID_SCHEMA", "Unknown task schema")
    require(task.get("mode", "agent_only") == "agent_only", "POLICY_DENIED", "Only agent_only is implemented")
    require(isinstance(task.get("decision_summary"), str) and bool(task["decision_summary"].strip()),
            "MISSING_DECISION", "Provide a concise design decision, not a private reasoning transcript")
    a, z = find_pad(board, task.get("source")), find_pad(board, task.get("target"))
    require(a["id"] != z["id"] and a["net"] == z["net"] == task.get("net"),
            "NET_MISMATCH", "Task endpoints must be distinct pads on the declared net")
    constraints = board.get("net_constraints", {}).get(task["net"], [])
    require(not constraints, "UNSUPPORTED_CONSTRAINT", "Ordinary signals only in the alpha", constraints=constraints)
    allowed = task.get("allowed_layers")
    require(isinstance(allowed, list) and allowed and all(isinstance(x,str) for x in allowed) and set(allowed) <= set(board["layers"]),
            "INVALID_SCHEMA", "Invalid allowed layers")
    integer(task.get("width_um"), "width_um", board["rules"]["min_width_um"])
    integer(task.get("grid_um"), "grid_um", 1)
    integer(task.get("max_vias"), "max_vias", 0)
    require(task["max_vias"] <= 2, "BUDGET_EXCEEDED", "Alpha supports at most two via transitions")
    if task["max_vias"]:
        # Alpha creates through vias only, and cannot use an unapproved intermediate layer.
        require(set(allowed) == set(board["layers"]), "UNSUPPORTED_CONSTRAINT", "Through-via task must allow every copper layer")
        integer(task.get("via_diameter_um"), "via_diameter_um", 1)
        integer(task.get("via_drill_um"), "via_drill_um", 1)
        require(task["via_diameter_um"] > task["via_drill_um"] and task["via_diameter_um"] % 2 == 0,
                "INVALID_SCHEMA", "Via needs an annulus and an even diameter")
    rectangle(task.get("corridor"))
    o, c = board["outline"], task["corridor"]
    require(o[0] <= c[0] < c[2] <= o[2] and o[1] <= c[1] < c[3] <= o[3],
            "OUT_OF_SCOPE", "Corridor must lie inside board outline")
    for pad in (a, z):
        x, y = pad["at"]
        require(c[0] <= x <= c[2] and c[1] <= y <= c[3], "OUT_OF_SCOPE", "Pad outside corridor")
        require(set(pad["layers"]) & set(allowed), "NO_PAD_ACCESS", "Pad has no allowed layer")
    deletes = task.get("allow_delete_ids", [])
    require(isinstance(deletes, list) and all(isinstance(x, str) for x in deletes), "INVALID_SCHEMA", "Bad deletion list")
    return task
