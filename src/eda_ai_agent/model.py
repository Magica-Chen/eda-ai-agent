"""Semantic checks for canonical routing contracts. Routing support is checked separately."""

from .contracts import schema, structure
from .errors import require


GROUPS = ("pads", "tracks", "arcs", "vias", "regions", "fills", "polygons", "keepouts")
RULE_KINDS = {"clearance", "width", "edge_clearance", "hole_clearance", "via_style", "routing_layers"}


def top_fields(document, version, code):
    if isinstance(document, dict):
        require(
            not (document.keys() - schema(version)["properties"].keys()),
            code,
            f"Unknown {version} fields",
            fields=sorted(document.keys() - schema(version)["properties"].keys()),
        )


def rectangle(rect):
    require(rect[0] < rect[2] and rect[1] < rect[3], "INVALID_SCHEMA", "Empty or inverted rectangle")


def unique(values, what):
    values = list(values)
    require(len(values) == len(set(values)), "INVALID_SCHEMA", f"Duplicate {what}")


def stack_order(board):
    return [layer["id"] for layer in sorted(board["layers"], key=lambda layer: layer["order"])]


def with_copper_edits(board, deleted, tracks, vias):
    return {
        **board,
        "tracks": [item for item in board["tracks"] if item["id"] not in deleted] + tracks,
        "vias": [item for item in board["vias"] if item["id"] not in deleted] + vias,
    }


def valid_span(span, layers):
    require(
        all(layer in layers for layer in span) and layers.index(span[0]) < layers.index(span[1]),
        "INVALID_SPAN",
        "Expected distinct layer IDs in stack order",
        span=span,
    )


def span_layers(span, layers):
    lo, hi = map(layers.index, span)
    return layers[lo : hi + 1]


def validate_loop(loop):
    require(
        loop[0]["at"] == loop[-1]["at"] and loop[0]["kind"] == "line",
        "INVALID_SCHEMA",
        "Contour must start with a point and return to it",
    )
    if all(v["kind"] == "line" for v in loop):
        points = [v["at"] for v in loop]
        twice_area = sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(points, points[1:]))
        require(
            twice_area != 0 and all(a != b for a, b in zip(points, points[1:])),
            "INVALID_SCHEMA",
            "Degenerate polygon",
        )


def validate_constraints(data):
    structure("constraints.v1", data)
    unique((r["name"] for r in data["rules"]), "rule name")
    for rule in data["rules"]:
        values = rule["values"]
        if rule["kind"] == "width":
            require(
                values["min"] <= values.get("preferred", values["min"]) <= values.get("max", float("inf")),
                "INVALID_SCHEMA",
                "Inconsistent width limits",
            )
        elif rule["kind"] == "via_style":
            require(values["drill"] < values["diameter"], "INVALID_SCHEMA", "Via style needs an annulus")
        if rule["origin"] in ("native_rule", "project_hard"):
            require(rule["mandatory"], "INVALID_SCHEMA", "Hard rules must be marked mandatory")
    return data


def validate_primitive(group, item, layers):
    occupied = item.get("layers", [item["layer"]] if "layer" in item else [])
    require(set(occupied) <= set(layers), "INVALID_SCHEMA", "Unknown object layer", object_id=item["id"])
    if "rect" in item:
        rectangle(item["rect"])
    if group == "tracks" and "a" in item and "b" in item:
        require(item["a"] != item["b"], "INVALID_SCHEMA", "Zero-length track")
    if group == "vias":
        occupied = layers
        if "span" in item:
            valid_span(item["span"], layers)
            occupied = span_layers(item["span"], layers)
        if "diameter" in item and "drill" in item:
            require(item["diameter"] > item["drill"], "INVALID_SCHEMA", "Via annulus missing")
    stack = item.get("stack", [])
    unique((s["layer"] for s in stack), "stack layer")
    require(all(s["layer"] in occupied for s in stack), "INVALID_SPAN", "Stack entry outside occupied layers")
    for record in [item, *stack]:
        for key in ("contour", "contours"):
            if key in record:
                validate_loop(record[key]["outer"])
                for hole in record[key]["holes"]:
                    validate_loop(hole)


def check_board_fields(board):
    top_fields(board, "board.v2", "UNSUPPORTED_MODEL_FIELD")


def validate_board(board):
    check_board_fields(board)
    structure("board.v2", board)
    validate_constraints(board["constraints"])
    require(
        board["constraints"]["units"] == board["units"], "UNIT_MISMATCH", "Constraint units differ from board"
    )
    layers = stack_order(board)
    unique(layers, "layer ID")
    unique((x["order"] for x in board["layers"]), "layer order")
    unique((x["id"] for group in GROUPS for x in board[group]), "object ID")
    validate_loop(board["outline"]["vertices"])
    for cutout in board["outline"]["cutouts"]:
        validate_loop(cutout)
    for rule in board["constraints"]["rules"]:
        if rule["kind"] == "routing_layers":
            require(
                set(rule["values"]["layers"]) <= set(layers), "INVALID_SCHEMA", "Rule names unknown layer"
            )
    for issue in board["coverage"]["unknown"] + board["coverage"]["unsupported"]:
        if "bounds" in issue:
            rectangle(issue["bounds"])
    for group in GROUPS:
        for item in board[group]:
            validate_primitive(group, item, layers)
    return board


def find_pad(board, identity):
    match = next((p for p in board["pads"] if p["id"] == identity), None)
    require(match is not None, "NOT_FOUND", "Unknown pad", pad=identity)
    return match


def board_outline_descriptor(descriptor):
    return "board outline clearance" in descriptor.casefold()


def excluded_rule_names(board, task):
    names = [e["name"] for e in task.get("excluded_rules", [])]
    unique(names, "excluded rule")
    rules = {r["name"]: r for r in board["constraints"]["rules"]}
    require(set(names) <= rules.keys(), "INVALID_SCHEMA", "Unknown rule exclusion")
    for name in names:
        rule = rules[name]
        require(
            rule["kind"] not in RULE_KINDS
            and not board_outline_descriptor(rule.get("native", {}).get("descriptor", ""))
            and task["net"] not in rule.get("nets", []),
            "UNSUPPORTED_CONSTRAINT",
            "Cannot exclude a known rule kind or a rule that explicitly names the task net",
            rule=name,
            source_revision=rule["source_revision"],
        )
    return set(names)


def check_task_fields(task):
    top_fields(task, "task.v2", "UNSUPPORTED_CONSTRAINT")
    if isinstance(task, dict) and "mode" in task:
        require(task["mode"] == "agent_only", "POLICY_DENIED", "Only agent_only is implemented")


def validate_task(board, task):
    check_task_fields(task)
    structure("task.v2", task)
    require(task["units"] == board["units"], "UNIT_MISMATCH", "Task units differ from board")
    require(
        task["net"] not in board["protected_nets"] + task.get("protected_nets", []),
        "PROTECTED_OBJECT",
        "Task net is protected",
    )
    layers = stack_order(board)
    require(set(task["route_layers"]) <= set(layers), "INVALID_SCHEMA", "Unknown route layer")
    for span in task["via_spans"]:
        valid_span(span, layers)
    require(task["max_vias"] <= 2, "BUDGET_EXCEEDED", "At most two via transitions")
    if task["via_spans"] and task["max_vias"]:
        require(
            task.get("via_diameter", 0) > task.get("via_drill", 0) > 0,
            "INVALID_SCHEMA",
            "Authorized vias need diameter and drill",
        )
    rectangle(task["corridor"])
    x0, y0, x1, y1 = task["corridor"]
    source, target = (find_pad(board, task[k]) for k in ("source", "target"))
    require(
        source != target and source["net"] == target["net"] == task["net"],
        "NET_MISMATCH",
        "Expected distinct pads on the task net",
    )
    for role,pad in (("source",source),("target",target)):
        x,y=task.get("pad_entries",{}).get(role,pad["at"])
        require(x0 <= x <= x1 and y0 <= y <= y1, "OUT_OF_SCOPE", "Pad outside corridor")
        require(set(pad["layers"]) & set(task["route_layers"]), "NO_PAD_ACCESS", "Pad has no route layer")
    excluded_rule_names(board, task)
    return task


def check_patch_fields(patch):
    top_fields(patch, "patch.v2", "UNSUPPORTED_PATCH_FIELD")
    if isinstance(patch, dict):
        check_task_fields(patch.get("task"))


def check_bundle_fields(bundle):
    payload = bundle.get("payload") if isinstance(bundle, dict) else None
    if isinstance(payload, dict):
        check_board_fields(payload.get("board"))
        check_patch_fields(payload.get("patch"))


def validate_patch(board, patch):
    check_patch_fields(patch)
    structure("patch.v2", patch)
    ratio = patch.get("evidence", {}).get("legacy_length_ratio")
    if ratio is not None:
        require(ratio[0] >= 0 and ratio[1] > 0, "INVALID_SCHEMA", "Invalid legacy length ratio")
    require(patch["units"] == board["units"], "UNIT_MISMATCH", "Patch units differ from board")
    validate_task(board, patch["task"])
    mutations = [*patch["updates"], *patch["deletions"]]
    additions = [*patch["add_tracks"], *patch["add_arcs"], *patch["add_vias"]]
    layers = stack_order(board)
    for group in ("tracks", "arcs", "vias"):
        for item in patch["add_" + group]:
            validate_primitive(group, item, layers)
    existing = {(kind, item["id"]): item for kind in ("track", "arc", "via") for item in board[kind + "s"]}
    for mutation in mutations:
        kind, identity = mutation["kind"], mutation["id"]
        old = {"id": identity, **mutation["old"]}
        validate_primitive(kind + "s", old, layers)
        if "new" in mutation:
            updated = {**existing.get((kind, identity), {}), **old, **mutation["new"]}
            validate_primitive(kind + "s", updated, layers)
    unique((m["id"] for m in [*mutations, *additions]), "mutation ID")
    require(
        len(mutations) + len(additions) <= patch["max_mutations"] <= patch["task"].get("max_mutations", 288)
        and len(additions) <= 256
        and len(patch["deletions"]) <= 32,
        "EDIT_BUDGET_EXCEEDED",
        "Mutation budget exceeded",
    )
    return patch
