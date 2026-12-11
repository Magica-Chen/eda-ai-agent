"""Certify the projection into the existing capsule/rectangle fixture kernel."""

from .errors import require
from .model import GROUPS, RULE_KINDS, excluded_rule_names, span_layers, stack_order


def editable_copper(item, net):
    if item.get("native") and ("locked" not in item or item["native"].get("editable") is False):
        return False
    return item["net"] == net and not any(item.get(k) for k in ("locked", "owner", "parent_polygon"))


def rect_outline(vertices):
    if len(vertices) != 5 or any(v["kind"] != "line" for v in vertices):
        return None
    points = [tuple(v["at"]) for v in vertices]
    xs, ys = zip(*points)
    box = [min(xs), min(ys), max(xs), max(ys)]
    corners = {(x, y) for x in (box[0], box[2]) for y in (box[1], box[3])}
    if (
        set(points) != corners
        or len(corners) != 4
        or any(a[0] != b[0] and a[1] != b[1] for a, b in zip(points, points[1:]))
    ):
        return None
    return box


def rule_limits(board, task, *, native_edits=False):
    rules = {}
    evidence = board["constraints"].get("native_evidence")
    if evidence:
        for pair in evidence["pairs"]:
            members = (pair["positive_net"], pair["negative_net"])
            require(
                task and all(members) and task["net"] not in members,
                "UNSUPPORTED_CONSTRAINT",
                "Differential-pair routing is unresolved",
                pair=pair["name"],
            )
    excluded = excluded_rule_names(board, task) if task else set()
    for rule in board["constraints"]["rules"]:
        if not rule["enabled"] or not rule["mandatory"]:
            continue
        kind = rule["kind"]
        universal = all(rule[k].strip().casefold() == "all" for k in ("scope1", "scope2"))
        global_kind = kind in RULE_KINDS and universal and not rule.get("nets")
        supported = global_kind and rule.get("supported", True)
        if not supported:
            require(
                rule["name"] in excluded,
                "UNSUPPORTED_CONSTRAINT",
                "Mandatory rule cannot be resolved",
                rule=rule["name"],
                source_revision=rule["source_revision"],
            )
            continue
        if kind == "width" and "native" in rule:
            needed = task["route_layers"] if task else stack_order(board)
            require(
                set(needed) <= set(rule["native"].get("known_width_layers", [])),
                "UNSUPPORTED_CONSTRAINT",
                "Width is unknown on a requested layer",
                rule=rule["name"],
            )
        rules.setdefault(kind, []).append(rule["values"])
    if evidence and evidence["boundary_only"]:
        rules.setdefault("edge_clearance", [{"clearance": 0}])
    require(
        {"clearance", "edge_clearance", "width"} <= rules.keys(),
        "UNSUPPORTED_CONSTRAINT",
        "Uniform clearance, edge clearance and width are required",
    )
    if task:
        require(
            all(w["min"] <= task["width"] <= w.get("max", task["width"]) for w in rules["width"]),
            "UNSUPPORTED_CONSTRAINT",
            "Task violates width limits",
        )
        for permitted in rules.get("routing_layers", []):
            require(
                set(task["route_layers"]) <= set(permitted["layers"]),
                "UNSUPPORTED_CONSTRAINT",
                "Routing layer restricted",
            )
        if task["via_spans"] and task["max_vias"]:
            if evidence:
                spans = [[p.get("low_layer"), p.get("high_layer")] for p in evidence["drill_pairs"]
                         if p.get("backdrill") is False]
                require(native_edits and rules.get("via_style") and all(span in spans for span in task["via_spans"]),
                        "UNSUPPORTED_CONSTRAINT", "Native via style and drill-pair eligibility are unresolved")
            for style in rules.get("via_style", []):
                require(
                    (task["via_diameter"], task["via_drill"]) == (style["diameter"], style["drill"]),
                    "UNSUPPORTED_CONSTRAINT",
                    "Task violates via style",
                )
    return {key: max(v["clearance"] for v in rules[key]) for key in ("clearance", "edge_clearance")}


def bounds(item):
    """Conservative bounds for reliable shapes only. Missing bounds mean globally relevant."""
    if "bounds" in item:
        return item["bounds"]
    if "span" in item and "diameter" in item and "at" in item:
        # Every concentric via annulus, including a wider inner-layer pad.
        radius = (
            max([item["diameter"], item["drill"], *(s["diameter"] for s in item.get("stack", []))]) + 1
        ) // 2
        x, y = item["at"]
        return [x - radius, y - radius, x + radius, y + radius]
    if "contours" in item and all(v["kind"] == "line" for v in item["contours"]["outer"]):
        xs, ys = zip(*(v["at"] for v in item["contours"]["outer"]))
        return [min(xs), min(ys), max(xs), max(ys)]
    if "rect" in item and not item.get("rotation"):
        return item["rect"]
    if (
        "at" in item
        and item.get("shape") != "custom"
        and not any(k in item for k in ("stack", "hole", "contour"))
    ):
        x, y = item["at"]
        # Sum of side lengths encloses every rotation around the pad centre.
        extent = item.get("diameter", item.get("size_x", 0) + item.get("size_y", 0))
        return [x - extent, y - extent, x + extent, y + extent]
    if "center" in item:
        x, y = item["center"]
        r = item["radius"] + item["width"]
        return [x - r, y - r, x + r, y + r]
    return None


def distant(item, task, gap):
    if not task or item.get("net") == task["net"] or item.get("id") in task["allow_delete_ids"]:
        return False
    if "net" not in item and "restrictions" not in item and item.get("kind") != "text":
        return False
    box = bounds(item)
    if box is None:
        return False
    x0, y0, x1, y1 = task["corridor"]
    return box[2] < x0 - gap or box[0] > x1 + gap or box[3] < y0 - gap or box[1] > y1 + gap


def kernel_board(board, task=None, *, native_edits=False):
    rules = rule_limits(board, task, native_edits=native_edits)
    layers = stack_order(board)
    through = [layers[0], layers[-1]]
    rect = rect_outline(board["outline"]["vertices"])
    blocked = []
    if task:
        blocked.extend(
            i["id"]
            for i in board["coverage"].get("identity", [])
            if i["kind"] == "pad" and i["id"] in (task["source"], task["target"])
        )
    if rect is None or board["outline"]["cutouts"]:
        blocked.append("board_outline")
    if task and rect:
        a, b, c, d = task["corridor"]
        require(
            rect[0] <= a < c <= rect[2] and rect[1] <= b < d <= rect[3],
            "OUT_OF_SCOPE",
            "Corridor must lie within board",
        )
        if any(span != through for span in task["via_spans"]):
            blocked.append("task.via_spans")
    non_signal = {layer["id"] for layer in board["layers"] if layer["kind"] != "signal"}
    needed_layers = set(layers)
    delete_ids = set()
    if task:
        needed_layers = set(task["route_layers"])
        for span in task["via_spans"]:
            needed_layers.update(span_layers(span, layers))
        delete_ids = set(task["allow_delete_ids"])
    blocked.extend(non_signal & needed_layers)
    signal_layers = [layer for layer in layers if layer not in non_signal]
    result = {
        "outline": rect,
        "rules": rules,
        "layers": signal_layers,
        "pads": [],
        "tracks": [],
        "vias": [],
        "keepouts": [],
    }
    for issue in board["coverage"]["unknown"] + board["coverage"]["unsupported"]:
        if not distant(issue, task, rules["clearance"]):
            blocked.append(issue["id"])
    for group in GROUPS:
        for item in board[group]:
            if "span" in item:
                occupied = span_layers(item["span"], layers)
            elif "layer" in item:
                occupied = [item["layer"]]
            else:
                occupied = item["layers"]
            if item["id"] in delete_ids and non_signal.intersection(occupied):
                blocked.append(item["id"])
            # A pad's hole or ambiguous multilayer stack can extend beyond its listed copper.
            confined_to_layers = group != "pads" or (len(occupied) == 1 and "hole" not in item)
            if confined_to_layers and non_signal.issuperset(occupied):
                continue
            supported = True
            projected = item
            if group == "pads":
                supported = (
                    item["shape"] == "round"
                    and item["size_x"] == item["size_y"]
                    and not any(k in item for k in ("hole", "contour"))
                    and (
                        "stack" not in item
                        or (
                            board.get("native_setup")
                            and {s["layer"] for s in item["stack"]} == set(occupied)
                        )
                    )
                    and all(
                        s["shape"] == "round"
                        and s["size_x"] == s["size_y"] == item["size_x"]
                        and s.get("offset", [0, 0]) == [0, 0]
                        and not s.get("removed")
                        and "contour" not in s
                        for s in item.get("stack", [])
                    )
                    and (len(occupied) == 1 or (set(occupied) == set(layers) and item.get("plated", True)))
                )
                # TODO(A08): use exact clearance predicates for half-unit pad and via radii.
                projected = {
                    **item,
                    "layers": [layer for layer in occupied if layer not in non_signal],
                    "radius": item["size_x"] / 2,
                }
            elif group == "vias":
                supported = item["span"] == through and (
                    "stack" not in item
                    or (
                        board.get("native_setup")
                        and {s["layer"] for s in item["stack"]} == set(signal_layers)
                        and all(s["diameter"] == item["diameter"] for s in item["stack"])
                    )
                )
                projected = {**item, "layers": signal_layers, "radius": item["diameter"] / 2}
            elif group == "keepouts":
                supported = "rect" in item and set(item["restrictions"]) == {
                    "track",
                    "arc",
                    "via",
                    "copper",
                    "smd_pad",
                    "th_pad",
                }
            elif group != "tracks":
                supported = False
            if supported:
                result[group].append(projected)
            elif not distant(item, task, rules["clearance"]):
                blocked.append(item["id"])
    require(
        not blocked,
        "UNSUPPORTED_GEOMETRY",
        "Geometry outside the kernel's supported subset",
        object_ids=sorted(set(blocked)),
    )
    return result


def check_patch_support(patch):
    blocked = [x["id"] for x in patch["add_arcs"] + patch["updates"]]
    blocked.extend(x["id"] for x in patch["deletions"] if x["kind"] == "arc")
    require(
        not blocked,
        "UNSUPPORTED_GEOMETRY",
        "Arc mutations and guarded updates require a later kernel",
        object_ids=blocked,
    )
