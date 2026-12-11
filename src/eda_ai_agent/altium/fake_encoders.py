"""Independent layout and PCB-row wire projections of in-memory Altium primitives."""

from collections import Counter
import json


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
