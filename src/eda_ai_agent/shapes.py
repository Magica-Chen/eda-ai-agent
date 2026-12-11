"""Compile normalized board geometry into outer collision and inner contact witnesses."""

from fractions import Fraction as F
from functools import lru_cache
from math import factorial, isqrt
from .errors import require
from .geometry import (
    Face,
    Solid,
    half,
    rectangle_solid,
    stroke,
    point_segment_squared,
    intersects,
    in_ring,
    ring_orientation,
    collinear_overlap,
)


def exact(s):
    return Face((s,), (s,))


def disk(p, r):
    return Solid((tuple(p),), r)


@lru_cache(maxsize=512)
def rotation(degrees):
    # Reduce to [−45,45]. Taylor remainder through degree 16 is < 1/17!.
    # The decimal pi bound is within 1e-15; quantization dominates both errors.
    d = F(str(degrees)) % 360
    quadrant = (d + 45) // 90
    residual = d - 90 * quadrant
    x = residual * F("3.141592653589793") / 180
    c = sum((-1) ** (i // 2) * x**i / factorial(i) for i in range(0, 17, 2))
    s = sum((-1) ** (i // 2) * x**i / factorial(i) for i in range(1, 17, 2))
    scale = 10**12
    c, s = F(round(c * scale), scale), F(round(s * scale), scale)
    if not residual:
        c, s = int(c), int(s)
    for _ in range(quadrant % 4):
        c, s = -s, c
    return c, s, F(1, scale) if residual else 0


def pad_face(at, angle, cell):
    # PCB.pas:29087-29110 exports local copper offsets and per-layer corner %.
    # Pinned layout/geom.py:103-143 specifies obround, chamfer and rotation.
    hx, hy = half(cell["size_x"]), half(cell["size_y"])
    ox, oy = cell.get("offset", (0, 0))
    shape = cell["shape"]
    if cell.get("contour"):
        # Explicit v2 contours are in the absolute board coordinate frame.
        return contour_face(cell["contour"])
    require(shape != "custom", "UNSUPPORTED_GEOMETRY", "Custom copper requires an explicit contour")
    radius = 0
    if shape == "round":
        radius = min(hx, hy)
    elif shape == "roundrect":
        require("corner_percent" in cell, "UNSUPPORTED_GEOMETRY", "Rounded corner radius unavailable")
        radius = F(str(cell["corner_percent"])) * min(hx, hy) / 100
    u, v = hx - radius, hy - radius
    local = [(-u, -v), (u, -v), (u, v), (-u, v)]
    if shape == "octagon":
        k = half(min(hx, hy))
        local = [
            (-hx + k, -hy),
            (hx - k, -hy),
            (hx, -hy + k),
            (hx, hy - k),
            (hx - k, hy),
            (-hx + k, hy),
            (-hx, hy - k),
            (-hx, -hy + k),
        ]
    c, s, err = rotation(angle)

    def transform(x, y):
        return (at[0] + c * (x + ox) - s * (y + oy), at[1] + s * (x + ox) + c * (y + oy))

    pts = tuple(dict.fromkeys(transform(x, y) for x, y in local))
    # Coordinate error <= err*(|x|+|y|); L1 bounds Euclidean displacement.
    delta = 2 * err * max(abs(x + ox) + abs(y + oy) for x, y in local)
    outer = Solid(pts, radius + delta)
    if not delta:
        return exact(outer)
    safe = min(hx, hy) - 2 * err * (abs(ox) + abs(oy))
    inner = (disk(transform(0, 0), safe),) if safe > 0 else ()
    if safe > 0:
        # The true convex land contains a disk of radius safe about this centre.
        # Its support in every direction is >= safe; approximate support differs
        # by <= delta. Scaling by safe/(safe+delta) therefore lies inside it.
        scale = F(safe, safe + delta)
        cx, cy = transform(0, 0)
        inner += (
            Solid(tuple((cx + (x - cx) * scale, cy + (y - cy) * scale) for x, y in pts), radius * scale),
        )
    if radius >= delta:
        inner += (Solid(pts, radius - delta),)
    return Face((outer,), inner)


def bore(at, hole, pad_angle):
    size = hole["size"]
    kind = hole["shape"]
    if kind == "round":
        return disk(at, half(size))
    require(
        kind != "slot" or hole.get("width", 0) >= size,
        "UNSUPPORTED_GEOMETRY",
        "Slot length unavailable or shorter than its diameter",
    )
    # Native slot rotation is relative to the pad (layout/drc.py:598-616).
    cell = dict(
        shape="round" if kind == "slot" else "rect",
        size_x=hole["width"] if kind == "slot" else size,
        size_y=size,
    )
    return pad_face(at, F(str(pad_angle)) + F(str(hole.get("rotation", 0))), cell).outer[0]


def drilled(face, hole):
    # Witness disks on the four sides of a circular land, outside the entire bore box.
    # An arbitrary track touching only the uncertain band causes a refusal.
    inner = []
    # Only a bore strictly enclosed by a convex land certifies a continuous
    # annulus. For clipped/custom lands retain the obstacle and refuse uncertain contacts.
    certified = []
    for part in face.inner:
        if len(part.points) <= 2:
            center = tuple(half(a + b) for a, b in zip(part.points[0], part.points[-1]))
            if part.radius > hole.radius and all(
                (p[0] - center[0]) ** 2 + (p[1] - center[1]) ** 2 < (part.radius - hole.radius) ** 2
                for p in hole.points
            ):
                certified.extend((part, disk(center, part.radius)) if len(part.points) > 1 else (part,))
            continue
        x, y, u, v = part.box
        at = (half(x + u), half(y + v))
        if part.holes or not part.contains_core(at):
            continue
        d2 = min(point_segment_squared(at, a, b) for a, b in part.edges)
        incircle = disk(at, isqrt(int(d2)) + part.radius)
        if (
            all(
                (p[0] - at[0]) ** 2 + (p[1] - at[1]) ** 2 < (incircle.radius - hole.radius) ** 2
                for p in hole.points
            )
            and incircle.radius > hole.radius
        ):
            certified.append(incircle)
            certified.append(part)
    for part in certified:
        for x, y in part.points:
            for axis, sign in ((0, 1), (0, -1), (1, 1), (1, -1)):
                origin = (x, y)[axis]
                gap = sign * (hole.box[axis + 2 if sign > 0 else axis] - origin)
                radius = min(part.radius, (part.radius - gap) * F(1, 2))
                if radius >= 0:
                    at = [x, y]
                    at[axis] += sign * (part.radius - radius)
                    inner.append(disk(at, radius))
            if len(part.points) >= 3 and not (
                hole.box[0] <= x <= hole.box[2] and hole.box[1] <= y <= hole.box[3]
            ):
                inner.append(disk((x, y), 0))
    return Face(face.outer, tuple(inner), hole)


def cardinal_arc(previous, vertex):
    """Endpoints bind the CCW interval or its reversal. Return chord/tangent chains."""
    start, end = (F(str(vertex[k])) % 360 for k in ("start_angle", "end_angle"))
    if start % 90 or end % 90 or start == end:
        return None
    cx, cy = vertex["center"]
    r = vertex["radius"]
    n = 8
    unit = []
    for quarter in range(int((end - start) % 360) // 90):
        quadrant = (int(start) // 90 + quarter) % 4
        for i in range(n + 1):
            t = F(i, n)
            x, y = (1 - t * t) / (1 + t * t), 2 * t / (1 + t * t)
            for _ in range(quadrant):
                x, y = -y, x
            if not unit or (x, y) != unit[-1]:
                unit.append((x, y))

    def absolute(p):
        return cx + r * p[0], cy + r * p[1]

    inscribed = list(map(absolute, unit))
    start_at, end_at = tuple(previous), tuple(vertex["at"])
    if (start_at, end_at) == (inscribed[-1], inscribed[0]):
        unit.reverse()
        inscribed.reverse()
        ccw = False
    elif (start_at, end_at) == (inscribed[0], inscribed[-1]):
        ccw = True
    else:
        return None
    tangent = [inscribed[0]]
    for (x, y), (u, v) in zip(unit, unit[1:]):
        denom = 1 + x * u + y * v
        tangent.append(absolute(((x + u) / denom, (y + v) / denom)))
    tangent.append(inscribed[-1])
    return inscribed, tangent, ccw


def loop_geometry(loop, *, inward):
    parts = []
    uncertain = []
    for a, b in zip(loop, loop[1:]):
        if b["kind"] == "arc":
            paths = cardinal_arc(a["at"], b)
            if paths:
                parts.append(paths)
                continue
            # The true edge and chord can differ only in the circle's bounding box.
            cx, cy = b["center"]
            extent = max(b["radius"], *(abs(p[i] - (cx, cy)[i]) for p in (a["at"], b["at"]) for i in (0, 1)))
            uncertain.append(rectangle_solid((cx - extent, cy - extent, cx + extent, cy + extent)))
        line = [tuple(a["at"]), tuple(b["at"])]
        parts.append((line, line, True))
    signed = sum(x * v - y * u for ins, _, _ in parts for (x, y), (u, v) in zip(ins, ins[1:]))
    points = []
    for chord, tangent, ccw in parts:
        convex = ccw == (signed > 0)
        points.extend((chord if convex == inward else tangent)[:-1])
    return tuple(points), tuple(uncertain)


def simple_rings(outer, holes):
    rings = (outer, *holes)
    edges = []
    for ring in rings:
        require(
            len(ring) >= 3 and ring_orientation(ring) != 0,
            "UNSUPPORTED_GEOMETRY",
            "Degenerate contour envelope",
        )
        sides = list(zip(ring, ring[1:] + ring[:1]))
        for i, (a, b) in enumerate(sides):
            require(
                a != b and not collinear_overlap(a, b, *sides[i - 1]),
                "UNSUPPORTED_GEOMETRY",
                "Contour reverses along an edge",
            )
            for j in range(i - 1):
                if i == len(sides) - 1 and j == 0:
                    continue
                require(not intersects(a, b, *sides[j]), "UNSUPPORTED_GEOMETRY", "Self-intersecting contour")
        if edges:
            require(
                in_ring(ring[0], outer)
                and not any(intersects(a, b, c, d) for a, b in sides for c, d in edges),
                "UNSUPPORTED_GEOMETRY",
                "Hole outside or touching another boundary",
            )
        edges.extend(sides)
    for i, a in enumerate(holes):
        require(
            not any(in_ring(a[0], b) or in_ring(b[0], a) for b in holes[:i]),
            "UNSUPPORTED_GEOMETRY",
            "Nested holes need explicit island topology",
        )


def polygon_geometry(contours, *, inward=True):
    outer, uncertain = loop_geometry(contours["outer"], inward=inward)
    holes = []
    for h in contours["holes"]:
        points, extras = loop_geometry(h, inward=not inward)
        holes.append(points)
        uncertain += extras
    simple_rings(outer, holes)
    return Solid(outer, holes=tuple(holes)), uncertain


def contour_face(contours):
    base, extra = polygon_geometry(contours, inward=False)
    core, _ = polygon_geometry(contours, inward=True)
    return Face((base, *extra), () if extra else (core,))


def arc_face(arc):
    # Enclose each angular subinterval in its monotonic XY box. Break at
    # quadrants so no coordinate extremum can occur between the endpoints.
    start = F(str(arc["start_angle"])) % 360
    sweep = (F(str(arc["end_angle"])) - start) % 360 or 360
    stop = start + sweep
    cuts = [start, *range((start // 15 + 1) * 15, int(stop.__ceil__()), 15), stop]
    cx, cy = arc["center"]
    r, w = arc["radius"], half(arc["width"])
    samples = []
    for a in cuts:
        c, s, e = rotation(a)
        samples.append(((cx + r * c, cy + r * s), r * e))
    outer = []
    for ((x, y), e), ((u, v), f) in zip(samples, samples[1:]):
        box = (min(x - e, u - f), min(y - e, v - f), max(x + e, u + f), max(y + e, v + f))
        outer.append(Solid(rectangle_solid(box).points, w))
    inner = tuple(disk(p, w - 2 * e) for p, e in samples if w >= 2 * e)
    for (a, b), ((p, e), (q, f)) in zip(zip(cuts, cuts[1:]), zip(samples, samples[1:])):
        # Sagitta R*(1-cos(theta/2)) <= R*theta²/8; pi < 22/7.
        inset = r * ((b - a) * F(22, 7 * 180)) ** 2 / 8 + 2 * max(e, f)
        if w >= inset:
            inner += (stroke(p, q, w - inset),)
    return Face(tuple(outer), inner)
