"""Exact projection of pinned layout primitives and one-to-one live identity joins."""

from collections import Counter, defaultdict
import re
from urllib.parse import quote

from ..storage import digest
from .abi import GEOMETRY, TEXT_BOUNDS
from .native_rules import complete

SHAPES = {"round", "rect", "roundrect", "octagon"}


def issue(board, category, identity, kind, reason, **evidence):
    board["coverage"][category].append(dict(id=identity, kind=kind, reason=reason, **evidence))


def loop(entries):
    """Native segments describe outgoing edges. Keep exact vertices and the native angular interval."""
    complete(isinstance(entries, list) and len(entries) >= 2, "Missing native contour")
    if entries[-1] == entries[0][:2]:
        entries = entries[:-1]
    vertices = [dict(kind="line", at=entries[0][:2])]
    for i, entry in enumerate(entries):
        endpoint = entries[(i + 1) % len(entries)][:2]
        complete(len(entry) in (2, 7), "Unknown native outline vertex representation")
        vertex = dict(kind="line", at=endpoint)
        if len(entry) == 7:
            _, _, cx, cy, r, a, b = entry
            vertex.update(kind="arc", center=[cx, cy], radius=r, start_angle=a, end_angle=b)
        vertices.append(vertex)
    return vertices


def add_pads(board, records):
    # Escape the separators so owner/name pairs and duplicate suffixes cannot collide.
    def ident(p):
        return ".".join(quote(p[k], safe="").replace(".", "%2E") for k in ("comp", "name"))

    counts = Counter(map(ident, records))
    seen = Counter()
    for p in sorted(records, key=lambda p: (ident(p), digest(p))):
        base = ident(p)
        identity = base
        if counts[base] > 1:
            seen[base] += 1
            identity += f"#{seen[base]}"
            issue(board, "identity", identity, "pad", "Duplicate owner and pad name")
        expected = (
            {l["id"] for l in board["layers"] if l["kind"] == "signal"}
            if p["layer"] == "MultiLayer"
            else {p["layer"]}
        )
        stack = pad_stack(p, identity)
        if not stack:
            issue(board, "unknown", identity, "pad", "Empty or unresolved per-layer pad shape")
            continue
        if {cell["layer"] for cell in stack} != expected:
            issue(board, "unknown", identity, "pad", "Pad stack differs from its declared layer coverage")
        pad = dict(
            id=identity,
            owner=p["comp"],
            pad_name=p["name"],
            net=p["net"],
            at=[p["x"], p["y"]],
            rotation=p["rotation"],
            layers=[cell["layer"] for cell in stack],
            stack=stack,
            plated=p["plated"],
            native=dict(kind="pad", editable=False),
        )
        pad.update({k: stack[0][k] for k in ("shape", "size_x", "size_y", "corner_percent")})
        if any(cell["shape"] == "custom" for cell in stack):
            issue(board, "unsupported", identity, "pad", "Custom or unknown pad contour")
        complete(
            type(p["hole"]) is int and type(p["hole_width"]) is int,
            "Invalid native hole dimensions",
            object_id=identity,
        )
        if p["hole"]:
            pad["hole"] = dict(shape=p["hole_type"], size=p["hole"], rotation=p["hole_rotation"])
            if p["hole_width"]:
                pad["hole"]["width"] = p["hole_width"]
        board["pads"].append(pad)


def pad_stack(p, identity):
    stack = []
    for entry in p["copper"]:
        complete(len(entry) in (7, 8), "Incomplete native pad stack", object_id=identity)
        layer, shape, sx, sy, cr, ox, oy = entry[:7]
        complete(type(sx) is int and type(sy) is int, "Invalid pad size", object_id=identity)
        if sx == sy == 0:
            fallback = {"TopLayer": "top", "BottomLayer": "bot"}.get(layer, "top" if p["simple"] else "mid")
            shape, sx, sy = p[fallback]
        if sx <= 0 or sy <= 0:
            return []
        cell = dict(
            layer=layer,
            shape=shape if shape in SHAPES else "custom",
            size_x=sx,
            size_y=sy,
            corner_percent=cr,
            offset=[ox, oy],
        )
        if len(entry) == 8:
            cell["removed"] = entry[7]
        elif p["layer"] == "MultiLayer":
            return []
        stack.append(cell)
    return stack


# Canonical tokens from Utils.pas:1626-1631,1648-1693. MultiLayer and
# unknown tokens may carry electrical geometry.
def non_copper_layer(layer):
    if layer in {
        "TopOverlay",
        "BottomOverlay",
        "TopPaste",
        "BottomPaste",
        "TopSolder",
        "BottomSolder",
        "DrillGuide",
        "DrillDrawing",
    }:
        return True
    mechanical = re.fullmatch(r"Mechanical([1-9][0-9]{0,3})", layer)
    return mechanical is not None and int(mechanical[1]) <= 1024


def add_text(board, rows):
    # RowsPcb.pas:56-69,381-425. Text exposes its drawn bounds but no net.
    observations = [{k: v for k, v in row.items() if k != "id"} for row in rows]
    board["native_setup"]["text"] = sorted(observations, key=digest)
    seen = Counter()
    for obj in board["native_setup"]["text"]:
        if non_copper_layer(obj["layer"]):
            continue
        base = "text-" + digest({k: v for k, v in obj.items() if k != "locked"})
        seen[base] += 1
        identity = base if seen[base] == 1 else f"{base}#{seen[base]}"
        box = [obj[k] for k in TEXT_BOUNDS]
        has_bounds = all(type(n) is int for n in box) and box[0] < box[2] and box[1] < box[3]
        issue(
            board,
            "unsupported",
            identity,
            "text",
            "Electrical, keepout or unresolved text layer",
            **({"bounds": box} if has_bounds else {}),
        )


def addressed_rows(raw, kind, address):
    return [
        dict(zip(page["fields"], values))
        for page in raw["rows"][kind]
        for values in page["rows"]
        if values[page["fields"].index("id")] == address
    ]


def row_key(kind, row):
    if kind == "via":
        # RowsPadVia.pas:241-249 reports the top-layer size even for a buried via.
        return kind, row["net"], (row["low_layer"], row["high_layer"]), (row["x"], row["y"], row["hole"])
    geom = [row[k] for k in GEOMETRY[kind]]
    if kind == "arc":
        geom[3:5] = [a % 3600000 if a is not None else None for a in geom[3:5]]
    return kind, row["net"], row["layer"], tuple(geom)


def layout_key(item):
    kind = item["k"]
    if kind not in GEOMETRY:
        return None
    net = item["net"] or (item["pour_net"] if item["in_polygon"] else "")
    v = list(item["v"])
    if kind == "via":
        x, y, _, hole = v
        return kind, net, (item["low"], item["high"]), (x, y, hole)
    if kind == "arc":
        # RowsCore.pas:81-84 uses Round(Double * 10000), ties to even.
        # RowsPcb.pas:128-133 compares wire angles modulo a full turn.
        v[3:5] = [round(a * 10000) % 3600000 for a in v[3:5]]
    return kind, net, item["layer"], tuple(v)


def copper_base(item):
    kind = item["k"]
    # Lock, selection and live address are properties of an observation, never identity.
    fields = (
        "net",
        "comp",
        "layer",
        "v",
        "low",
        "high",
        "sizes",
        "pts",
        "holes",
        "shape",
        "kind",
        "name",
        "pour",
        "pour_net",
    )
    return kind + "-" + digest({k: item[k] for k in fields if k in item})


def joined_identity(board, item, identity, matches, multiplicity, addresses):
    kind = item["k"]
    native = dict(kind=kind, editable=False)
    if multiplicity != 1 or len(matches) != 1:
        issue(board, "identity", identity, kind, "Ambiguous or missing layout-to-row match")
        return {"native": native}
    row = matches[0]
    if not row["id"] or addresses[row["id"]] != 1:
        issue(board, "identity", identity, kind, "Missing or repeated live address")
        return {"native": native}
    if row["designator"] != item["comp"] or (row["owner"] == "free") != (not item["comp"]):
        issue(board, "identity", identity, kind, "Ownership differs between readers")
        return {"native": native}
    native["address"] = row["id"]
    if kind == "via" or type(row["locked"]) is not bool:
        issue(board, "identity", identity, kind, "Lock state unavailable")
        return {"native": native}
    native["editable"] = not (row["locked"] or row["poured"] or row["keepout"] or item["comp"])
    return {"native": native, "locked": row["locked"]}


def add_copper(board, items, rows):
    matches = defaultdict(list)
    addresses = Counter()
    for kind, records in rows.items():
        for row in records:
            matches[row_key(kind, row)].append(row)
            addresses[row["id"]] += 1
    multiplicity = Counter(layout_key(o) for o in items)
    flags = defaultdict(set)
    for o in items:
        if o["k"] in ("track", "arc"):
            flags[layout_key(o)].add((o["keepout"], o["in_polygon"]))
    conflicting = {
        key
        for key, records in matches.items()
        if key[0] in ("track", "arc")
        and any((row["keepout"], row["poured"]) not in flags[key] for row in records)
    }
    bases = Counter(copper_base(o) for o in items)
    seen = Counter()
    layers = [s["id"] for s in board["layers"]]
    decorative = board["native_setup"]["non_copper"] = []
    for o in sorted(items, key=lambda o: (copper_base(o), digest(o))):
        kind, identity = o["k"], copper_base(o)
        if bases[identity] > 1:
            seen[identity] += 1
            identity += f"#{seen[identity]}"
        layer = o["layer"]
        if kind in GEOMETRY:
            key = layout_key(o)
            provenance = joined_identity(board, o, identity, matches[key], multiplicity[key], addresses)
            if key in conflicting:
                issue(board, "unknown", identity, kind, "Keepout or pour flags disagree")
                provenance["native"]["editable"] = False
        else:
            provenance = {"native": dict(kind=kind, editable=False)}
        data = dict(id=identity, net=o["net"] or o["pour_net"], **provenance)
        if o["comp"]:
            data["owner"] = o["comp"]
        if o["net"] and o["pour_net"] and o["net"] != o["pour_net"]:
            issue(board, "unknown", identity, kind, "Conflicting primitive and parent pour nets")
        if o["in_polygon"]:
            data["parent_polygon"] = o["pour"] or "(unnamed pour)"
        if o["keepout"] or layer.replace(" ", "").lower() == "keepoutlayer":
            issue(board, "unsupported", identity, "keepout", "Per-kind keepout restrictions unavailable")
            continue
        if (
            kind in ("track", "arc", "fill", "polygon", "region")
            and non_copper_layer(layer)
            and layer not in layers
            and (kind != "region" or o["cutout"] is False)
            and o["keepout"] is False
        ):
            decorative.append({"id": identity, "geometry": o})
            continue
        if o.get("shape"):
            issue(
                board,
                "unsupported",
                identity,
                kind,
                "True-arc region has signed sweeps, without exact centers",
            )
            continue
        if kind == "region" and o.get("cutout"):
            if o["holes"]:
                issue(board, "unsupported", identity, "cutout", "Board cutout with internal islands")
            else:
                board["outline"]["cutouts"].append(loop(o["pts"]))
                issue(
                    board,
                    "unsupported",
                    identity,
                    "cutout",
                    "Fixture kernel cannot enforce native board cutouts",
                )
            continue
        if kind not in ("track", "arc", "via", "fill", "region", "polygon") or (
            kind != "via" and layer not in layers
        ):
            issue(board, "unsupported", identity, kind, "Unresolved primitive kind or layer")
            continue
        if kind != "via":
            data["layer"] = layer
        v = o.get("v", [])
        if kind == "track":
            x1, y1, x2, y2, w = v
            data.update(a=[x1, y1], b=[x2, y2], width=w)
        elif kind == "arc":
            cx, cy, r, a, b, w = v
            data.update(center=[cx, cy], radius=r, start_angle=a, end_angle=b, width=w)
        elif kind == "via":
            x, y, d, h = v
            span = [o["low"], o["high"]]
            if not all(s in layers for s in span):
                issue(board, "unknown", identity, kind, "Unresolved via span")
                continue
            span.sort(key=layers.index)
            data.update(at=[x, y], span=span, diameter=d, drill=h)
            sizes = o["sizes"]
            expected = {
                s["id"]
                for s in board["layers"][layers.index(span[0]) : layers.index(span[1]) + 1]
                if s["kind"] == "signal"
            }
            if {s[0] for s in sizes} != expected:
                issue(board, "unknown", identity, kind, "Incomplete per-layer via diameters")
            if sizes:
                data["stack"] = [dict(layer=ly, diameter=sz) for ly, sz in sizes]
        elif kind == "fill":
            x1, y1, x2, y2, rot = v
            data.update(rect=[min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)], rotation=rot)
        else:
            data["contours"] = dict(
                outer=loop(o["pts"]), holes=[loop(h) for h in (o["holes"] if kind == "region" else [])]
            )
            if any(len(p) == 7 for p in o["pts"]):
                issue(
                    board,
                    "unsupported",
                    identity,
                    kind,
                    "Raw arc interval retained; traversal direction unresolved",
                )
            if kind == "region":
                data["kind"] = (
                    "split_plane"
                    if o.get("split_plane")
                    else ("copper" if o["copper"] else f"native_{o['kind']}")
                )
            else:
                data["name"] = o["name"]
        board[kind + "s"].append(data)
    for key, records in matches.items():
        if (
            key[0] != "via"
            and key[2] not in layers
            and non_copper_layer(key[2])
            and all(row["keepout"] is False for row in records)
        ):
            continue
        if len(records) > multiplicity[key]:
            # Count excess is geometry evidence even when identical strokes overlay each other.
            evidence = sorted(
                ({k: v for k, v in row.items() if k not in ("id", "selected")} for row in records),
                key=digest,
            )
            board["coverage"]["unknown"].append(
                dict(
                    id="row-" + digest(key),
                    kind=key[0],
                    reason="Live rows exceed matching layout obstacles",
                    native=dict(kind=key[0], editable=False),
                    row_evidence=evidence,
                    unmatched_count=len(records) - multiplicity[key],
                )
            )
