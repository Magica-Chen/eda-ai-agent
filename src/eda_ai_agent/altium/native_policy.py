"""Resolve native via rules and project captured geometry for native edit inspection."""

import math
import re
from fractions import Fraction

from ..errors import require
from ..support import kernel_board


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


def project(board, task):
    return kernel_board(with_via_rules(board, task), task, native_edits=True)
