"""Bind physical walk results to the objects in a specific pinned capture."""

from collections import Counter, defaultdict
from fractions import Fraction
from itertools import combinations
from math import floor

from ..geometry import half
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
        if obj["rotation"] % 90 or any(c["shape"] == "custom" or any(c["offset"]) for c in obj["stack"]):
            return None
        sx, sy = (max(c[k] for c in obj["stack"]) for k in ("size_x", "size_y"))
        if obj["rotation"] % 180:
            sx, sy = sy, sx
        return bounds([obj["at"]], half(sx), half(sy))
    if kind == "fill" and obj["rotation"] == 0:
        return obj["rect"]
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
                x = obj["at"][0] if k in ("pad", "via") else box[0]
                index[key, floor(x)].append((ident, box))
    return index, unresolved


def walk_nets(raw, net):
    # PCB.pas:14820-14856 counts and names precisely the returned BFS prefix, even when capped.
    rows = raw["objects"]
    known(0 < len(rows) == raw["total"], "Incomplete copper walk")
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
    candidates = (
        item for bucket in range(x - 1, x + 2) for item in index.get((key, bucket), ())
    )
    if masked:
        # Utils.pas:2264-2268,2314-2318. Symmetric unoffset copper retains its centre
        # under mask expansion. Require the centre itself to identify one object.
        matches = [
            (ident, box)
            for ident, box in candidates
            if abs(left + right - box[0] - box[2]) <= 2 and abs(bottom + top - box[1] - box[3]) <= 2
        ]
        known(len(matches) == 1, "Walk object has no unique center match")
        ident, (x0, y0, x1, y1) = matches[0]
        dx, dy = right - left - (x1 - x0), top - bottom - (y1 - y0)
        # PCB.pas:14721,14842-14847 emits four integer TCoordRect edges.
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


async def connectivity(adapter, capture, patch):
    task, board = patch["task"], capture["board"]
    net = task["net"]  # A05 authorizes exactly this net for every mutation.
    result = dict(status="UNKNOWN", walks=[], pairs=[], shorts=[])
    try:
        result["unrouted"] = (await adapter.unrouted()).fields
    except EdaError as exc:
        result["unrouted_error"] = str(exc)
    try:
        layers = board["layers"]
        span = {layers[0]["id"], layers[-1]["id"]}
        sections = capture["raw_geometry"]["sections"]
        known(
            all(
                {r.get("low"), r.get("high")} == span
                for page in sections["copper"]
                for r in page["copper"]
                if r["k"] == "via"
            ),
            "Blind or buried via on board",
        )
        raw_pads = [p for page in sections["pads"] for p in page["pads"]]
        pads = {p["id"]: p for p in board["pads"] if p["net"] == net}
        known(
            len(pads) == sum(p["net"] == net for p in raw_pads)
            and {task["source"], task["target"]} <= pads.keys(),
            "Touched pad missing from capture",
        )
        seeds = Counter((p["comp"], p["name"]) for p in raw_pads)
        index = index_objects(board, raw_pads, [r for page in sections["copper"] for r in page["copper"]])
        components = {}
        pairs = set()
        for ident, p in pads.items():
            owner, name = p["owner"], p["pad_name"]
            walk = dict(seed=ident)
            result["walks"].append(walk)
            try:
                known(seeds[(owner, name)] == 1, "Ambiguous native pad seed")
                reply = await adapter.connected_copper(owner, name)
                walk.update(capped=reply.raw["capped"], response=reply.raw)
                nets = walk_nets(reply.raw, net)
                if nets - {net, "(no net)"}:
                    result["shorts"].append(dict(seed=ident, nets=sorted(nets)))
                ids = mapped_walk(reply.raw, index, ident)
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
