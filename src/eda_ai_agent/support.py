"""Resolve board rules and project supported physical geometry into per-layer shapes."""

from .errors import EdaError, require
from .geometry import Face, Solid, expand, half, rectangle_solid
from .shapes import arc_face, bore, contour_face, disk, drilled, exact, pad_face, polygon_geometry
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
                spans = [
                    [p.get("low_layer"), p.get("high_layer")]
                    for p in evidence["drill_pairs"]
                    if p.get("backdrill") is False
                ]
                require(
                    native_edits
                    and rules.get("via_style")
                    and all(span in spans for span in task["via_spans"]),
                    "UNSUPPORTED_CONSTRAINT",
                    "Native via style and drill-pair eligibility are unresolved",
                )
            for style in rules.get("via_style", []):
                require(
                    (task["via_diameter"], task["via_drill"]) == (style["diameter"], style["drill"]),
                    "UNSUPPORTED_CONSTRAINT",
                    "Task violates via style",
                )
    return {
        key: max(v["clearance"] for v in rules[key])
        for key in ("clearance", "edge_clearance", "hole_clearance")
        if key in rules
    }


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


def kernel_board(board, task=None, *, native_edits=False, full_geometry=False):
    rules = rule_limits(board, task, native_edits=native_edits)
    if full_geometry:
        # Repair compares every pad pair, including remote branches. Width and
        # routing permissions still apply on the layers being edited.
        task = None
    gap = max(rules["clearance"], rules.get("hole_clearance", 0))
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
    boundary = None
    if rect is None or board["outline"]["cutouts"]:
        try:
            boundary = polygon_geometry(
                dict(outer=board["outline"]["vertices"], holes=board["outline"]["cutouts"])
            )
        except EdaError:
            raise EdaError(
                "UNSUPPORTED_GEOMETRY", "Unresolved board boundary", object_ids=["board_outline"]
            ) from None
        boxes = [boundary[0].box, *(s.box for s in boundary[1])]
        rect = [f(b[i] for b in boxes) for i, f in enumerate((min, min, max, max))]
    if task and rect:
        a, b, c, d = task["corridor"]
        require(
            rect[0] <= a < c <= rect[2] and rect[1] <= b < d <= rect[3],
            "OUT_OF_SCOPE",
            "Corridor must lie within board",
        )
        if native_edits and any(span != through for span in task["via_spans"]):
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
        "solids": [],
    }
    if boundary:
        land, uncertain = boundary
        # Exact polygon complement, limited to a frame outside the checked box.
        exterior = Solid(rectangle_solid(expand(rect, 1)).points, holes=(land.points,))
        result["outside"] = (exterior, *(Solid(h) for h in land.holes), *uncertain)
    for issue in board["coverage"]["unknown"] + board["coverage"]["unsupported"]:
        if not distant(issue, task, gap):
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
            if group == "tracks":
                result[group].append(item)
                continue
            if distant(item, task, gap) and (
                group not in ("pads", "vias") or group == "pads" and item["shape"] != "round"
            ):
                continue
            try:
                projected = project_shape(group, item, occupied, signal_layers, layers, task)
            except EdaError as exc:
                if exc.code != "UNSUPPORTED_GEOMETRY":
                    raise
                if not distant(item, task, gap):
                    blocked.append(item["id"])
                continue
            if projected is not None:
                dest = group if group in ("pads", "vias", "keepouts") else "solids"
                result[dest].append(projected)
    require(
        not blocked,
        "UNSUPPORTED_GEOMETRY",
        "Geometry outside the kernel's supported subset",
        object_ids=sorted(set(blocked)),
    )
    return result


def project_shape(group, item, occupied, signal_layers, layers, task):
    available = [l for l in occupied if l in signal_layers]
    if group == "pads":
        stack = {c["layer"]: c for c in item.get("stack", [])}
        require(not stack or set(stack) == set(occupied), "UNSUPPORTED_GEOMETRY", "Incomplete pad stack")
        multi = len(occupied) > 1
        require(
            not multi or set(occupied) == set(layers) and item.get("plated", "hole" not in item),
            "UNSUPPORTED_GEOMETRY",
            "Unproven multilayer pad connection",
        )
        if multi and stack and "hole" not in item:
            require(
                all(
                    not c.get("removed")
                    and not any(c.get("offset", (0, 0)))
                    and c["shape"] == item["shape"]
                    and c["size_x"] == item["size_x"]
                    and c["size_y"] == item["size_y"]
                    and not c.get("contour")
                    for c in stack.values()
                ),
                "UNSUPPORTED_GEOMETRY",
                "Nonuniform multilayer land needs barrel evidence",
            )
        hole = None
        if "hole" in item:
            require(
                set(signal_layers) == set(layers),
                "UNSUPPORTED_GEOMETRY",
                "Unknown drill interaction with plane",
            )
            hole = bore(item["at"], item["hole"], item["rotation"])
        faces = {}
        for l in signal_layers if hole else available:
            cell = stack.get(l, item)
            if l not in available or cell.get("removed"):
                if hole:
                    # PCB.pas:29088-29098: removal leaves the barrel. Keep its nominal
                    # land and bore as an outer obstacle; no observed land proves contact.
                    uncertain = ()
                    if item.get("plated") and cell.get("removed"):
                        uncertain = (*pad_face(item["at"], item["rotation"], cell).outer, hole)
                    faces[l] = Face(uncertain, (), hole)
                continue
            f = pad_face(item["at"], item["rotation"], cell)
            faces[l] = drilled(f, hole) if hole else f
        require(faces, "UNSUPPORTED_GEOMETRY", "No observed land")
        return {
            **item,
            "layers": list(faces),
            "faces": faces,
            "radius": half(item["size_x"]),
            "primitive": "th_pad" if hole else "smd_pad",
        }
    if group == "vias":
        sizes = {c["layer"]: c["diameter"] for c in item.get("stack", [])}
        require(
            set(occupied) <= set(signal_layers) and (not sizes or set(sizes) == set(occupied)),
            "UNSUPPORTED_GEOMETRY",
            "Unresolved via stack or plane connection",
        )
        hole = disk(item["at"], half(item["drill"]))
        faces = {}
        for l in available:
            diameter = sizes.get(l, item["diameter"])
            require(diameter > item["drill"], "UNSUPPORTED_GEOMETRY", "Via annulus missing")
            faces[l] = drilled(exact(disk(item["at"], half(diameter))), hole)
        return {**item, "layers": available, "radius": half(item["diameter"]), "faces": faces}
    if group == "fills":
        x, y, u, v = item["rect"]
        at = (half(x + u), half(y + v))
        f = pad_face(at, item["rotation"], dict(shape="rect", size_x=u - x, size_y=v - y))
    elif group == "arcs":
        f = arc_face(item)
    elif group == "keepouts" and "rect" in item:
        f = exact(rectangle_solid(item["rect"]))
    else:
        if group == "regions":
            require(item["kind"] == "copper", "UNSUPPORTED_GEOMETRY", "Unresolved region semantics")
        f = contour_face(item["contours"])
        if group == "polygons" and not item.get("poured"):
            # PCB.pas:29553-29579 exposes the placement boundary; only child primitives
            # prove actual poured copper. Never use the boundary to connect a net.
            require(task and item["net"] != task["net"], "UNSUPPORTED_GEOMETRY", "Pour state unavailable")
            return {**item, "faces": {l: Face(f.outer, ()) for l in available}, "boundary_only": True}
    return {**item, "faces": {l: f for l in available}, "primitive": group[:-1]}


def check_patch_support(patch):
    blocked = [x["id"] for x in patch["add_arcs"] + patch["updates"]]
    blocked.extend(x["id"] for x in patch["deletions"] if x["kind"] == "arc")
    require(
        not blocked,
        "UNSUPPORTED_GEOMETRY",
        "Arc mutations and guarded updates require a later kernel",
        object_ids=blocked,
    )
