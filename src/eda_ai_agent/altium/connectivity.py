"""Bind physical walk results to the objects in a specific pinned capture."""

from collections import Counter, defaultdict
from fractions import Fraction
from itertools import combinations
from math import floor

from ..geometry import half
from ..shapes import pad_face
from ..errors import EdaError, require
from .native_geometry import identified_records, pad_base, copper_base
from .native_policy import arc_projection

KINDS = ("pad", "track", "arc", "via", "fill", "region")
EDGES = ("left", "bottom", "right", "top")


def known(ok, message):
    require(ok, "CONNECTIVITY_UNKNOWN", message)


def bounds(points, xpad=0, ypad=0):
    xs, ys = zip(*points)
    return (min(xs) - xpad, min(ys) - ypad, max(xs) + xpad, max(ys) + ypad)


def object_box(kind, obj):
    if kind == "track":
        return bounds([obj["a"], obj["b"]], half(obj["width"]), half(obj["width"]))
    if kind == "arc":
        if (obj["end_angle"] - obj["start_angle"]) % 360:
            return bounds(arc_projection(obj)["arc_extents"], half(obj["width"]), half(obj["width"]))
        radius = obj["radius"] + half(obj["width"])
        return bounds([obj["center"]], radius, radius)
    if kind == "via":
        radius = half(max([obj["diameter"], *(c["diameter"] for c in obj.get("stack", []))]))
        return bounds([obj["at"]], radius, radius)
    if kind == "pad":
        cells = [c for c in obj["stack"] if not c.get("removed")]
        if not cells or any(c["shape"] == "custom" for c in cells):
            return None
        # altium_scripts/EdaAiPCB.pas:2757-2780,1709-1714. Centre matching requires concentric
        # faces; asymmetric mask openings and a displaced bore can shift the box.
        if (
            len({tuple(c["offset"]) for c in obj["stack"]}) != 1
            or obj.get("hole")
            and any(cells[0]["offset"])
        ):
            return None
        boxes = [pad_face(obj["at"], obj["rotation"], c).box for c in cells]
        return tuple(f(b[i] for b in boxes) for i, f in enumerate((min, min, max, max)))
    if kind == "fill":
        x, y, u, v = obj["rect"]
        return pad_face(
            (half(x + u), half(y + v)), obj["rotation"], dict(shape="rect", size_x=u - x, size_y=v - y)
        ).box
    if kind == "region" and all(p["kind"] == "line" for p in obj["contours"]["outer"]):
        return bounds([p["at"] for p in obj["contours"]["outer"]])
    return None


def index_objects(board, raw_pads, raw_copper):
    # Index the full raw enumeration first. A rejected primitive can otherwise
    # impersonate the only normalized object with the same wire rectangle.
    index, unresolved = defaultdict(list), set()
    objects = {(k, o["id"]): o for k in KINDS for o in board[k + "s"]}
    for kind, records, base in (("pad", raw_pads, pad_base), ("copper", raw_copper, copper_base)):
        for ident, raw, _ in identified_records(records, base):
            k = raw["k"] if kind == "copper" else kind
            if k not in KINDS:
                continue
            obj = objects.get((k, ident))
            box = object_box(k, obj) if obj is not None else None
            # Both layout and walk use Utils.pas LayerDisplayName. The normalized
            # routing net can be inherited from a pour; the walk returns Q.Net.
            key = (k, raw["net"] or "(no net)", raw["layer"].replace(" ", "").casefold())
            if box is None:
                unresolved.add(key)
            else:
                x = Fraction(box[0] + box[2], 2) if k in ("pad", "via") else box[0]
                index[key, floor(x)].append((ident, box))
    return index, unresolved


def walk_nets(raw, net):
    # altium_scripts/EdaAiPCB.pas:1687-1723 counts and names precisely the returned BFS prefix, even when capped.
    known(raw.get("success") is not False and not raw.get("error"), "Native copper walk was refused")
    rows = raw["objects"]
    known(type(raw["total"]) is int and 0 < len(rows) == raw["total"], "Incomplete copper walk")
    counts, nets = Counter(), set()
    for row in rows:
        known(
            isinstance(row, dict)
            and row.get("kind") in KINDS
            and all(isinstance(row.get(k), str) and row[k] for k in ("layer", "net")),
            "Malformed walk object",
        )
        counts[row["kind"]] += 1
        nets.add(row["net"])
    known(rows[0]["kind"] == "pad" and rows[0]["net"] == net, "Unexpected walk seed")
    known(
        all(type(raw.get(k + "s")) is int and raw[k + "s"] == counts[k] for k in KINDS)
        and all(isinstance(n, str) for n in raw["nets"])
        and set(raw["nets"]) == nets,
        "Walk counts or nets disagree",
    )
    return nets


def map_object(row, object_index):
    index, unresolved = object_index
    coords = [row.get(k) for k in EDGES]
    known(all(type(n) in (int, float) and abs(n) < 2**31 for n in coords), "Malformed walk bounds")
    coord = [round(Fraction(str(v)) * 10000) for v in coords]
    key = row["kind"], row["net"], row["layer"].replace(" ", "").casefold()
    known(key not in unresolved, "Unresolved bounding rectangle in walk")
    masked = row["kind"] in ("pad", "via")
    left, bottom, right, top = coord
    x = (left + right) // 2 if masked else left
    candidates = (item for bucket in range(x - 1, x + 2) for item in index.get((key, bucket), ()))
    if masked:
        # altium_scripts/EdaAiUtils.pas. Symmetric unoffset copper retains its centre
        # under mask expansion. Require the centre itself to identify one object.
        matches = [
            (ident, box)
            for ident, box in candidates
            if abs(left + right - box[0] - box[2]) <= 2 and abs(bottom + top - box[1] - box[3]) <= 2
        ]
        known(len(matches) == 1, "Walk object has no unique center match")
        ident, (x0, y0, x1, y1) = matches[0]
        dx, dy = right - left - (x1 - x0), top - bottom - (y1 - y0)
        # altium_scripts/EdaAiPCB.pas:1588,1709-1714 emits four integer TCoordRect edges.
        # Each rounded extent can differ by one TCoord from its ideal diameter.
        known(abs(dx - dy) <= 2 and min(dx, dy) >= -2, "Walk bounds do not show uniform mask expansion")
        return ident
    matches = [ident for ident, box in candidates if all(abs(a - b) <= 1 for a, b in zip(coord, box))]
    known(len(matches) == 1, "Walk object has no unique geometry match")
    return matches[0]


def mapped_walk(raw, object_index, seed):
    known(raw["capped"] is False, "Copper walk reached its cap")
    ids = [map_object(row, object_index) for row in raw["objects"]]
    known(ids[0] == seed and len(set(ids)) == len(ids), "Walk seed or object multiplicity differs")
    return ids


def walk_context(capture, patch):
    task, board = patch["task"], capture["board"]
    net = task["net"]
    layers = board["layers"]
    span = {layers[0]["id"], layers[-1]["id"]}
    sections = capture["raw_geometry"]["sections"]
    # altium_scripts/EdaAiLibrary.pas:213-216 classifies every via as spanning layers.
    # altium_scripts/EdaAiPCB.pas:1563-1568 uses this predicate before PrimPrimDistance.
    # A blind via elsewhere cannot contribute to an uncapped walk unless visited.
    blind = {o["id"] for o in board["vias"] if set(o["span"]) != span}
    raw_copper = [r for page in sections["copper"] for r in page["copper"]]
    # Vias with unresolved endpoints are present in the walk and raw capture,
    # but absent from board["vias"]. Require a mapped walk to rule them out.
    raw_non_through = any({r.get("low"), r.get("high")} != span for r in raw_copper if r["k"] == "via")
    raw_pads = [p for page in sections["pads"] for p in page["pads"]]
    pads = {p["id"]: p for p in board["pads"] if p["net"] == net}
    known(
        len(pads) == sum(p["net"] == net for p in raw_pads)
        and {task["source"], task["target"]} <= pads.keys(),
        "Touched pad missing from capture",
    )
    seeds = Counter((p["comp"], p["name"]) for p in raw_pads)
    index = index_objects(board, raw_pads, raw_copper)
    return pads, seeds, index, blind, raw_non_through


def evaluate_walks(context, net, raw_walks):
    pads, seeds, index, blind, raw_non_through = context
    result = dict(status="UNKNOWN", walks=[], pairs=[], shorts=[])
    try:
        components = {}
        pairs = set()
        known(len(raw_walks) == len(pads), "Incomplete seed enumeration")
        for (ident, p), source in zip(pads.items(), raw_walks):
            known(source["seed"] == ident, "Unexpected seed order")
            walk = dict(seed=ident)
            result["walks"].append(walk)
            try:
                known(seeds[(p["owner"], p["pad_name"])] == 1, "Ambiguous native pad seed")
                if "response" not in source:
                    walk["error"] = result["error"] = source["error"]
                    continue
                raw = source["response"]
                walk.update(capped=raw["capped"], response=raw)
                nets = walk_nets(raw, net)
                short = bool(nets - {net, "(no net)"})
                ambiguous_span = bool((blind or raw_non_through) and raw["vias"])
                if short and not ambiguous_span:
                    result["shorts"].append(dict(seed=ident, nets=sorted(nets)))
                ids = mapped_walk(raw, index, ident)
                known(blind.isdisjoint(ids), "Blind or buried via in native walk")
                if short and ambiguous_span:
                    result["shorts"].append(dict(seed=ident, nets=sorted(nets)))
                group = frozenset(ids)
                known(all(components.get(i, group) == group for i in ids), "Native walks disagree")
                components.update(dict.fromkeys(ids, group))
                walk["objects"] = ids
                known("(no net)" not in nets, "Walk includes copper with no native net attribution")
                pairs.update(combinations(sorted(group & pads.keys()), 2))
            except EdaError as exc:
                walk["error"] = result["error"] = str(exc)
        result["pairs"] = [list(p) for p in sorted(pairs)]
        if result["shorts"]:
            result["status"] = "FAIL"
        elif "error" not in result:
            result["status"] = "PASS"
    except EdaError as exc:
        result["error"] = str(exc)
    return result


async def connectivity(adapter, capture, patch):
    diagnostics = {}
    try:
        diagnostics["unrouted"] = (await adapter.unrouted()).fields
    except EdaError as exc:
        diagnostics["unrouted_error"] = str(exc)
    try:
        context = walk_context(capture, patch)
    except EdaError as exc:
        return dict(status="UNKNOWN", walks=[], pairs=[], shorts=[], error=str(exc), **diagnostics)
    pads, seeds, *_ = context
    raw_walks = []
    for ident, pad in pads.items():
        owner, name = pad["owner"], pad["pad_name"]
        source = dict(seed=ident)
        if seeds[(owner, name)] == 1:
            try:
                source["response"] = (await adapter.connected_copper(owner, name)).raw
            except EdaError as exc:
                source["error"] = str(exc)
        raw_walks.append(source)
    return {**evaluate_walks(context, patch["task"]["net"], raw_walks), **diagnostics}


def required_pairs(patch, before, after):
    pairs = {tuple(p) for p in before["pairs"]}
    pairs.update(tuple(sorted(p)) for p in patch["expected_connectivity_delta"]["connect"])
    pairs.add(tuple(sorted([patch["task"]["source"], patch["task"]["target"]])))
    missing = sorted(pairs - {tuple(p) for p in after["pairs"]})
    if after["status"] == "FAIL" or (after["status"] == "PASS" and missing):
        status = "FAIL"
    elif before["status"] != "PASS" or after["status"] != "PASS":
        status = "UNKNOWN"
    else:
        status = "PASS"
    return dict(status=status, required=[list(p) for p in sorted(pairs)], missing=[list(p) for p in missing])
