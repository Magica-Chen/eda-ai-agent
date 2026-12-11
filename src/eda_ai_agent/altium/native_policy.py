"""Certify straight connections for isolated circular arcs in the A01 kernel."""

import math
import re
from fractions import Fraction

from ..errors import require
from ..geometry import capsule, copper, occupied_layers, point_segment_squared
from ..support import distant, kernel_board


def via_style(descriptor):
    """Pinned layout/rules.py descriptor spelling; require all six mil values."""
    match = re.fullmatch(
        r"routing via(?: style constraint)?((?: +\([a-z]+=[0-9]+(?:\.[0-9]+)?mil\)){6})(?: +\(all\))?",
        descriptor,
    )
    if not match:
        return None
    values = {
        k.replace("preferred", "prefered"): Fraction(v) * 10000
        for k, v in re.findall(r"\(([a-z]+)=([0-9.]+)mil\)", match[1])
    }
    dims = {}
    for field, suffix in (("drill", "holewidth"), ("diameter", "width")):
        lo, pref, hi = (values.get(p + suffix) for p in ("min", "prefered", "max"))
        if None in (lo, pref, hi) or not 0 < lo <= pref <= hi or pref.denominator != 1:
            return None
        dims[field] = int(pref)
    return dims if dims["diameter"] > dims["drill"] else None


def with_via_rules(board, task):
    # A04 snapshots keep their original rule fingerprint. Resolve the retained
    # descriptor only for this compiler's through-via policy projection.
    if not (task["via_spans"] and task["max_vias"]):
        return board
    rules = []
    for rule in board["constraints"]["rules"]:
        if rule["enabled"] and rule["kind"] == "unresolved_via_style":
            style = via_style(rule["native"]["descriptor"].lower())
            require(
                style and all(rule[k].strip().lower() == "all" for k in ("scope1", "scope2")),
                "UNSUPPORTED_CONSTRAINT",
                "Native routing via style cannot be resolved",
                rule=rule["name"],
            )
            rule = {**rule, "kind": "via_style", "supported": True, "values": style}
        rules.append(rule)
    return {**board, "constraints": {**board["constraints"], "rules": rules}}


def arc_projection(arc):
    start, end = arc["start_angle"], arc["end_angle"]
    require(
        0 <= start <= 360 and 0 <= end <= 360 and (end - start) % 360 != 0,
        "UNSUPPORTED_GEOMETRY",
        "An arc needs two distinct angular endpoints",
    )
    cx, cy = arc["center"]

    def point(deg):
        x, y = math.cos(math.radians(deg)), math.sin(math.radians(deg))
        if deg % 90 == 0:
            x, y = round(x), round(y)
        return (cx + arc["radius"] * Fraction(x), cy + arc["radius"] * Fraction(y))

    a, b = point(start), point(end)
    points = [a, b, *(point(q) for q in (0, 90, 180, 270) if (q - start) % 360 <= (end - start) % 360)]
    xs, ys = zip(*points)
    return {**arc, "a": a, "b": b, "arc_extents": ((min(xs), min(ys)), (max(xs), max(ys)))}


def separate(lower, upper, rect, margin):
    return (
        upper[0] + margin < rect[0]
        or lower[0] - margin > rect[2]
        or upper[1] + margin < rect[1]
        or lower[1] - margin > rect[3]
    )


def project(board, task):
    modeled = kernel_board({**with_via_rules(board, task), "arcs": []}, task, native_edits=True)
    gap, edge = (modeled["rules"][k] for k in ("clearance", "edge_clearance"))
    for arc in board["arcs"]:
        if distant(arc, task, gap):
            continue
        chord = arc_projection(arc)
        lo, hi = chord["arc_extents"]
        a, b, r = capsule(chord)
        x0, y0, x1, y1 = modeled["outline"]
        require(
            x0 + r + edge <= lo[0]
            and y0 + r + edge <= lo[1]
            and hi[0] + r + edge <= x1
            and hi[1] + r + edge <= y1,
            "GEOMETRY_REJECTED",
            "Arc crosses the modeled edge margin",
        )
        for keepout in modeled["keepouts"]:
            if arc["layer"] in keepout["layers"]:
                require(
                    separate(lo, hi, keepout["rect"], gap + r), "UNSUPPORTED_GEOMETRY", "Arc near keepout"
                )
        for other in copper(modeled):
            if arc["layer"] not in occupied_layers(other):
                continue
            c, d, radius = capsule(other)
            lower, upper = other.get("arc_extents", (tuple(map(min, zip(c, d))), tuple(map(max, zip(c, d)))))
            same = other["net"] == arc["net"] and bool(arc["net"])
            if separate(lo, hi, [*lower, *upper], r + radius + (0 if same else gap)):
                continue
            # Within overlapping envelopes a shared endpoint contact certifies the
            # same graph edge for both the real arc and its straight projection.
            require(
                same
                and "arc_extents" not in other
                and min(point_segment_squared(p, c, d) for p in (a, b)) <= (r + radius) ** 2,
                "UNSUPPORTED_GEOMETRY",
                "Arc interaction outside the certified endpoint subset",
                object_ids=[arc["id"], other["id"]],
            )
        modeled["tracks"].append(chord)
    return modeled
