"""Independent layout and PCB-row wire projections of in-memory Altium primitives."""

from collections import Counter
import json
import re

from .abi import GEOMETRY
from .fake_wire import FakeCommandError


def layout_number(value):
    # scripts/altium/Utils.pas:416-457, FloatToStr general format (15 significant digits).
    return json.loads(format(value, ".15g"))


def rows_angle(degrees):
    # scripts/altium/RowsCore.pas:79-84, RowsPcb.pas:365-368.
    return round(degrees * 10000.0)


def size_on_layer(via, layer):
    # scripts/altium/PCB.pas:29516-29534, RowsPadVia.pas:203-219,241-245.
    if layer == "BottomLayer":
        default = via["size_bottom"]
    elif layer.startswith("MidLayer"):
        default = via["size_mid"]
    else:
        default = via["size"]
    return via.get("layer_sizes", {}).get(layer, default)


def layout_primitive(kind, obj, layers):
    # scripts/altium/PCB.pas:29467-29534. A child may have an empty net even
    # while its parent polygon names the net. Layout reports angles in degrees.
    out = dict(
        k=kind,
        layer=obj.get("layer", "MultiLayer"),
        net=obj["net"],
        comp=obj["designator"],
        keepout=obj["keepout"],
        in_polygon=obj["poured"],
        pour=obj.get("pour", ""),
        pour_net=obj.get("pour_net", ""),
    )
    if kind == "track":
        out["v"] = [obj[k] for k in ("x1", "y1", "x2", "y2", "width")]
    elif kind == "arc":
        out["v"] = [
            obj["cx"],
            obj["cy"],
            obj["radius"],
            layout_number(obj["start_angle"]),
            layout_number(obj["end_angle"]),
            obj["width"],
        ]
    else:
        low, high = obj["low_layer"], obj["high_layer"]
        ids = [l["id"] for l in sorted(layers, key=lambda l: l["order"])]
        sizes = []
        if low in ids and high in ids:
            a, b = sorted((ids.index(low), ids.index(high)))
            signals = {l["id"] for l in layers if l["kind"] == "signal"}
            sizes = [[layer, size_on_layer(obj, layer)] for layer in ids[a : b + 1] if layer in signals]
        out.update(
            v=[obj["x"], obj["y"], obj["size"], obj["hole"]],
            low=low,
            high=high,
            sizes=sizes,
            tent=[False, False],
            from_hole=False,
            mask=None,
        )
    return out


def layout_copper(sections, objects):
    # scripts/altium/PCB.pas:29356-29380 walks these kinds across AllLayers.
    copper = list(sections.get("copper", []))
    for kind in ("track", "arc", "via"):
        copper.extend(
            layout_primitive(kind, obj, sections["board"]["layers"]) for obj in objects[kind].values()
        )
    return copper


def pcb_row(kind, obj):
    # scripts/altium/RowsPcb.pas:273-295,355-368. Unlike LmCopperSection,
    # rows resolve polygon nets and quantize arc angles from the native Double.
    row = dict(obj)
    if kind in ("track", "arc") and obj["poured"] and not obj["net"]:
        row["net"] = obj.get("pour_net", "")
    if kind == "arc":
        for k in ("start_angle", "end_angle"):
            row[k] = rows_angle(obj[k])
    if kind == "via":
        row["size"] = size_on_layer(obj, "TopLayer")
        row["size_bottom"] = size_on_layer(obj, "BottomLayer")
    return row


def component_text(components):
    # scripts/altium/RowsPcb.pas:56-69,381-425,1008-1026. Each component owns
    # a designator and a comment, including when the underlying value is empty.
    for comp in components:
        for i, (role, text, shown) in enumerate(
            (("designator", ".Designator", comp["ref"]), ("comment", ".Comment", comp["comment"]))
        ):
            x, y = comp["x"], comp["y"] + (i + 1) * 12000
            yield dict(
                role=role,
                designator=comp["ref"],
                owner="component",
                layer="BottomOverlay" if comp["layer"] == "BottomLayer" else "TopOverlay",
                text=text,
                shown=shown,
                left=x,
                bottom=y,
                right=x + 15000,
                top=y + 8000,
            )


def primitive_counts(sections, objects):
    # scripts/altium/PCB.pas:29907-29921 reads the counter, independently of paging.
    counts = Counter(obj["k"] for obj in sections.get("copper", []))
    counts.update({kind: len(objects[kind]) for kind in ("track", "arc", "via", "text")})
    counts.update(pad=len(sections["pads"]), component=len(sections["components"]["components"]))
    return [
        counts[k] for k in ("track", "arc", "via", "pad", "region", "fill", "polygon", "component", "text")
    ]


# Utils.pas:1592-1671,2095-2192. Canonical tokens precede stack and mechanical aliases.
CANONICAL_LAYERS = {
    token.upper(): token
    for token in (
        "TopLayer",
        "BottomLayer",
        "MultiLayer",
        "KeepOutLayer",
        "DrillGuide",
        "DrillDrawing",
        *(side + suffix for side in ("Top", "Bottom") for suffix in ("Overlay", "Paste", "Solder")),
        *("MidLayer" + str(i) for i in range(1, 31)),
        *("InternalPlane" + str(i) for i in range(1, 17)),
    )
}


def resolve_layer(board, name):
    key = name.strip().replace(" ", "").upper()
    if key in CANONICAL_LAYERS:
        return CANONICAL_LAYERS[key]
    mech = re.fullmatch(r"MECH(?:ANICAL)?([0-9]{1,4})", key)
    if mech and 1 <= int(mech[1]) <= 1024:
        return "Mechanical" + str(int(mech[1]))
    for layer in [*board["layers"], *board["mech_layers"]]:
        if layer["name"].strip().replace(" ", "").upper() == key:
            return layer["id"]
    return None


def layer_user_name(board, token):
    # RowsCore.pas:1502-1519 returns the stack layer name or empty on a missing entry.
    return next(
        (layer["name"] for layer in [*board["layers"], *board["mech_layers"]] if layer["id"] == token), ""
    )


def board_walk(peer, kind):
    # RowsPcb.pas:1077-1111 traverses the board's First/NextPCBObject.
    # Dict iteration represents that opaque order, independent of live IDs.
    # RowsPadVia.pas:1759-1790,1931-1947 also suppresses repeated via addresses.
    seen = set()
    for key, obj in peer.rows[kind].items():
        if kind == "via":
            if obj["id"] in seen:
                continue
            seen.add(obj["id"])
        yield key, obj


def read_copper_rows(peer, kind, params, predicate):
    # RowsPcb.pas:812-844,1252-1264; RowsPadVia.pas:2035-2083.
    # Apply where and page offsets in walk order. Field order comes from the request.
    fields = params["fields"].split(",")
    offset, limit = params["offset"], params["limit"]
    rows = []
    scanned = matched = 0
    more = False
    for _, obj in board_walk(peer, kind):
        scanned += 1
        if kind != "via" and obj["poured"] and params.get("poured") != "include":
            continue
        row = pcb_row(kind, obj)
        if not predicate(row):
            continue
        matched += 1
        if matched <= offset:
            continue
        if len(rows) == limit:
            more = True
            break
        rows.append([row[k] for k in fields])
    if kind == "via":
        # The via collector runs to completion before its separate paging pass.
        scanned = len({obj["id"] for obj in peer.rows[kind].values()})
    return dict(
        doc="pcb",
        kind=kind,
        fields=fields,
        rows=rows,
        count=len(rows),
        offset=offset,
        more=more,
        units="coord",
        scanned=scanned,
    )


def place_vias(peer, payload, fault):
    # PCB.pas:10850-10926 checks each record independently; an unknown name skips it.
    lines = payload.split("|")
    placed, bad_layers, bad_nets = 0, [], []
    board = peer.sections["board"]
    for i, line in enumerate(lines):
        x, y, size, hole, low, high, net = line.split(",")
        low_id, high_id = resolve_layer(board, low), resolve_layer(board, high)
        if low_id is None or high_id is None:
            bad_layers.append(low + "/" + high)
        elif net not in peer.nets:
            bad_nets.append(net)
        elif fault != "partial" or i != len(lines) - 1:
            # Utils.pas:18-21 and PCB.pas:10850-10853,10900-10903 use Round(Double * 10000).
            dims = [round(float(v) * 10000) for v in (x, y, size, hole)]
            peer._put(
                "via",
                dict(zip(("x", "y", "size", "hole"), dims), low_layer=low_id, high_layer=high_id, net=net),
            )
            placed += 1
    return dict(
        placed=placed,
        failed=len(lines) - placed,
        unknown_nets=", ".join(dict.fromkeys(bad_nets)),
        unknown_layers=", ".join(dict.fromkeys(bad_layers)),
    )


def row_changes(kind, row):
    # RowsPcb.pas:653-689 and RowsCore.pas:79-90.
    result = {
        k: int(v) if k in GEOMETRY[kind] else v for k, v in row.items() if k != "id" and not k.startswith("?")
    }
    if kind == "arc":
        for k in result.keys() & {"start_angle", "end_angle"}:
            result[k] /= 10000
    return result


def create_copper_rows(peer, kind, rows, fault):
    # RowsCreate.pas:1819-1881 resolves the batch's nets and layers first.
    # RowsCore.pas:941,965-979,1066-1072 reindexes by string ID;
    # RowsCreate.pas:1888-1892,1926-1948 creates and emits addresses in that order.
    rows = sorted(rows, key=lambda row: row["id"].casefold())
    board = peer.sections["board"]
    nets = {net.upper(): net for net in peer.nets}
    if any(row["net"].upper() not in nets or resolve_layer(board, row["layer"]) is None for row in rows):
        raise FakeCommandError("ROWS_REFUSED", "Unknown net or layer; nothing was created")
    ids, notes, failed = [], [], 0
    for i, row in enumerate(rows):
        changes = row_changes(kind, row)
        changes["net"] = nets[row["net"].upper()]
        changes["layer"] = resolve_layer(board, row["layer"])
        last = i == len(rows) - 1
        # RowsCreate.pas:1887-1949. A failed setter still reaches AddPCBObject.
        if last and fault == "partial":
            ids.append("-")
            failed += 1
            notes.append("row " + row["id"] + ": raised;")
            continue
        if last and fault == "setter_failure":
            changes["width"] = 1
            failed += 1
            notes.append("row " + row["id"] + ": width was not written;")
        ids.append(peer._put(kind, changes))
    return dict(
        doc="pcb",
        kind=kind,
        rows=len(rows),
        created=len(rows) - failed,
        failed=failed,
        ids=ids,
        results=[],
        note="".join(notes),
    )


def delete_copper_rows(peer, kind, predicate, fault):
    # RowsCreate.pas:2007-2062 removes the collected list in walk order, then walks
    # again and returns only counts. This profile uses the board route (RowsPcb.pas:237-245).
    table = peer.rows[kind]

    def matching():
        return [
            key
            for key, obj in board_walk(peer, kind)
            if obj["owner"] == "free" and not obj["poured"] and predicate(pcb_row(kind, obj))
        ]

    matches = matching()
    for key in matches[: len(matches) - int(bool(matches) and fault == "partial")]:
        del table[key]
    left = len(matching())
    peer.modified |= len(matches) > left
    return dict(
        doc="pcb", kind=kind, matched=len(matches), removed=len(matches) - left, left=left, route="board"
    )


def write_copper_rows(peer, kind, rows, fault, matches):
    board = peer.sections["board"]
    requested = {row["id"]: row for row in rows}
    # RowsPcb.pas:1370-1394 preflights all setter layer names before the find walk.
    for address in sorted(requested):
        row = requested[address]
        if "layer" in row and resolve_layer(board, row["layer"]) is None:
            raise FakeCommandError(
                "BAD_VALUE", f'row {address}: no layer named "{row["layer"]}"; nothing was changed'
            )
    # RowsPcb.pas:228,735,794-807,1401-1423,1455-1463,1527 emits Found order.
    # RowsPadVia.pas:2177-2198,2224-2235,2260-2263 joins Matches to Ids the same way.
    found = {}
    repeats = 0
    for _, obj in board_walk(peer, kind):
        if kind != "via" and obj["poured"]:
            continue
        address = obj["id"]
        if address in requested:
            if address in found:
                repeats += 1
                continue
            found[address] = obj
            if len(found) == len(requested):
                break
    if found.keys() != requested.keys():
        raise FakeCommandError("ROWS_REFUSED", "Row address missing from scope; nothing was changed")
    for address, obj in found.items():
        row = requested[address]
        old = {k[1:]: v for k, v in row.items() if k.startswith("?")}
        current = pcb_row(kind, obj)
        if "layer" in old:
            old["layer"] = resolve_layer(board, old["layer"]) or ""
        # RowsPcb.pas:128-133,258-266 compares guards modulo a complete turn.
        for key in ("start_angle", "end_angle"):
            if key in old and key in current and (int(old[key]) - current[key]) % 3600000 == 0:
                old[key] = str(current[key])
        if not matches(current, old):
            raise FakeCommandError("ROWS_REFUSED", "Row address or old-value guard differs")
    results = []
    for i, (address, obj) in enumerate(found.items()):
        row = requested[address]
        changes = row_changes(kind, row)
        # RowsPcb.pas:1465-1531 attempts each setter, increments written even if verify fails.
        ok = fault not in ("partial", "setter_failure") or i != len(rows) - 1
        fields = list(changes)
        if not ok:
            changes.pop(fields[-1])
        if kind == "via":
            # RowsPadVia.pas:517-534 addresses the top/bottom cells on a full stack.
            if "layer_sizes" in obj:
                if "size" in changes:
                    obj["layer_sizes"]["TopLayer"] = changes.pop("size")
                if "size_bottom" in changes:
                    obj["layer_sizes"]["BottomLayer"] = changes["size_bottom"]
            elif "size" in changes:
                changes.setdefault("size_mid", changes["size"])
                changes.setdefault("size_bottom", changes["size"])
        if "layer" in changes:
            changes["layer"] = resolve_layer(board, changes["layer"])
            obj["layer_name"] = layer_user_name(board, changes["layer"])
        obj.update(changes)
        peer.modified |= bool(changes)
        observed = pcb_row(kind, obj)
        results.append(dict(id=row["id"], ok=ok, **{k: observed[k] for k in fields}))
    return dict(
        doc="pcb",
        kind=kind,
        rows=len(rows),
        written=len(results),
        failed=sum(not r["ok"] for r in results),
        results=results,
        repeats=repeats,
        note="",
    )
