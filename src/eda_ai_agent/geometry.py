"""Finite-width collision, spatial lookup and certified copper contact for the fixture kernel."""

from __future__ import annotations
import math
from fractions import Fraction
from collections import defaultdict
from dataclasses import dataclass
from functools import cached_property
from itertools import combinations
from .errors import require


def half(value):
    return Fraction(value, 2) if value % 2 else value // 2


def squared_distance(a, b):
    return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2


def point_segment_squared(p, a, b):
    """Squared Euclidean distance. Clamp the dot product before dividing."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    dot = (p[0] - a[0]) * dx + (p[1] - a[1]) * dy
    if dot <= 0:
        return squared_distance(p, a)
    if dot >= length2:
        return squared_distance(p, b)
    return Fraction(cross(a, b, p) ** 2, length2)


def cross(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def intersects(a, b, c, d):
    for axis in (0, 1):
        if max(a[axis], b[axis]) < min(c[axis], d[axis]) or max(c[axis], d[axis]) < min(a[axis], b[axis]):
            return False
    return cross(a, b, c) * cross(a, b, d) <= 0 and cross(c, d, a) * cross(c, d, b) <= 0


def segment_distance_squared(a, b, c, d):
    if a[0] == b[0] and a[1] == b[1]:
        return point_segment_squared(a, c, d)
    if c[0] == d[0] and c[1] == d[1]:
        return point_segment_squared(c, a, b)
    if intersects(a, b, c, d):
        return 0
    return min(
        point_segment_squared(a, c, d),
        point_segment_squared(b, c, d),
        point_segment_squared(c, a, b),
        point_segment_squared(d, a, b),
    )


def inside(point, rect, margin=0):
    return (
        rect[0] + margin <= point[0] <= rect[2] - margin and rect[1] + margin <= point[1] <= rect[3] - margin
    )


def segment_rectangle_squared(a, b, rect):
    if inside(a, rect) or inside(b, rect):
        return 0
    x0, y0, x1, y1 = rect
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return min(segment_distance_squared(a, b, corners[i - 1], corners[i]) for i in range(4))


def point_segment(p, a, b):
    """Length for the native fake's circular arc model, including projected endpoints."""
    return math.sqrt(point_segment_squared(*[tuple(map(Fraction, pt)) for pt in (p, a, b)]))


def segment_distance(a, b, c, d):
    return math.sqrt(segment_distance_squared(a, b, c, d))


def segment_rectangle(a, b, rect):
    return math.sqrt(segment_rectangle_squared(a, b, rect))


def occupied_layers(item):
    return [item["layer"]] if "layer" in item else item["layers"]


def capsule(item):
    if "a" in item:
        return item["a"], item["b"], half(item["width"])
    return item["at"], item["at"], item["radius"]


def copper(board):
    return board["pads"] + board["tracks"] + board["vias"] + board.get("solids", [])


def same_net(left, right):
    return left != "" and left == right


@dataclass(frozen=True)
class Solid:
    """A point, segment or filled polygon (possibly with holes), plus a radial offset."""

    points: tuple
    radius: object = 0
    holes: tuple = ()

    @cached_property
    def box(self):
        xs, ys = zip(*self.points)
        r = self.radius
        return min(xs) - r, min(ys) - r, max(xs) + r, max(ys) + r

    @cached_property
    def edges(self):
        if len(self.points) <= 2:
            return ((self.points[0], self.points[-1]),)
        return tuple((ring[i - 1], p) for ring in (self.points, *self.holes) for i, p in enumerate(ring))

    def contains_core(self, p):
        return (
            len(self.points) >= 3
            and in_ring(p, self.points)
            and not any(in_ring(p, h) for h in self.holes)
            and not any(point_segment_squared(p, a, b) == 0 for a, b in self.edges)
        )


def in_ring(p, ring):
    """Even-odd ray crossing with integer orientation comparisons."""
    odd = False
    for i, b in enumerate(ring):
        a = ring[i - 1]
        if (a[1] > p[1]) != (b[1] > p[1]):
            if (cross(a, b, p) > 0) == (b[1] > a[1]):
                odd = not odd
    return odd


def stroke(a, b, radius=0):
    return Solid((tuple(a), tuple(b)), radius)


def rectangle_solid(box):
    x, y, u, v = box
    return Solid(((x, y), (u, y), (u, v), (x, v)))


def expand(box, r):
    return box[0] - r, box[1] - r, box[2] + r, box[3] + r


def boxes_meet(a, b):
    return a[0] <= b[2] and b[0] <= a[2] and a[1] <= b[3] and b[1] <= a[3]


def edge_inside_core(edges, polygon):
    if len(polygon.points) < 3:
        return False
    for a, b in edges:
        lo, hi = sorted((a, b))
        # Proper crossings have already been handled. Remaining intersections
        # split this edge only at its endpoints or at vertices of a boundary ring.
        cuts = {lo, hi}
        for p, _ in polygon.edges:
            if lo < p < hi and cross(a, b, p) == 0:
                cuts.add(p)
        ordered = sorted(cuts)
        for p, q in zip(ordered, ordered[1:]):
            if polygon.contains_core((half(p[0] + q[0]), half(p[1] + q[1]))):
                return True
    return False


def near(a, b, gap=0, *, contact=False):
    if not boxes_meet(expand(a.box, gap), b.box):
        return False
    threshold = (a.radius + b.radius + gap) ** 2
    # A point strictly inside either polygon is sufficient even at zero clearance.
    if threshold == 0 and (
        any(a.contains_core(p) for p in b.points) or any(b.contains_core(p) for p in a.points)
    ):
        return True
    # Zero clearance still prohibits interpenetration of filled polygon interiors.
    if a.contains_core(b.points[0]) or b.contains_core(a.points[0]):
        return True
    boundary_contact = False
    for x, y in a.edges:
        for z, w in b.edges:
            d = segment_distance_squared(x, y, z, w)
            if d < threshold or (contact and d == threshold):
                return True
            if threshold == 0 and d == 0:
                boundary_contact = True
                if cross(x, y, z) * cross(x, y, w) < 0 and cross(z, w, x) * cross(z, w, y) < 0:
                    return True
    if not boundary_contact:
        return False
    if edge_inside_core(a.edges, b) or edge_inside_core(b.edges, a):
        return True
    if len(a.points) >= 3 and len(b.points) >= 3:
        # Collinear overlapping sides enclose common area only when their solid
        # interiors lie on the same side. Holes reverse the material side.
        for ar in (a.points, *a.holes):
            for br in (b.points, *b.holes):
                asign = ring_orientation(ar) * (1 if ar is a.points else -1)
                bsign = ring_orientation(br) * (1 if br is b.points else -1)
                for i, q in enumerate(ar):
                    p = ar[i - 1]
                    for j, t in enumerate(br):
                        s = br[j - 1]
                        if collinear_overlap(p, q, s, t):
                            dot = (q[0] - p[0]) * (t[0] - s[0]) + (q[1] - p[1]) * (t[1] - s[1])
                            if dot * asign * bsign > 0:
                                return True
    return False


def ring_orientation(ring):
    area = sum(ring[i - 1][0] * p[1] - ring[i - 1][1] * p[0] for i, p in enumerate(ring))
    return (area > 0) - (area < 0)


@dataclass(frozen=True)
class Face:
    outer: tuple
    inner: tuple
    drill: Solid | None = None

    @cached_property
    def box(self):
        boxes = [s.box for s in self.outer]
        if self.drill:
            boxes.append(self.drill.box)
        return tuple(f(b[i] for b in boxes) for i, f in enumerate((min, min, max, max)))


def face_on(item, layer):
    if "faces" in item:
        return item["faces"][layer]
    if "rect" in item:
        shape = rectangle_solid(item["rect"])
    else:
        shape = stroke(*capsule(item))
    return Face((shape,), (shape,))


class SpatialIndex:
    """Broad phase only. Oversize boxes use a per-layer spill list."""

    def __init__(self, board, cell=None):
        self.cell = max(1, cell or (board["outline"][2] - board["outline"][0]) // 64)
        self.rows = defaultdict(list)
        self.buckets = defaultdict(list)
        self.spill = defaultdict(list)
        for item in copper(board) + board["keepouts"]:
            for layer in occupied_layers(item):
                face = face_on(item, layer)
                i = len(self.rows[layer])
                self.rows[layer].append((item, face))
                cells = self.cells(face.box)
                if cells is None:
                    self.spill[layer].append(i)
                else:
                    for xy in cells:
                        self.buckets[layer, xy].append(i)

    def cells(self, box):
        x, y, u, v = (n // self.cell for n in box)
        if (u - x + 1) * (v - y + 1) > 256:
            return None
        return ((i, j) for i in range(x, u + 1) for j in range(y, v + 1))

    def query(self, layer, box):
        cells = self.cells(box)
        rows = self.rows[layer]
        if cells is None:
            candidates = rows
        else:
            indices = set(self.spill[layer])
            for xy in cells:
                indices.update(self.buckets.get((layer, xy), ()))
            candidates = (rows[i] for i in sorted(indices))
        return ((item, face) for item, face in candidates if boxes_meet(face.box, box))


def board_contains(board, s):
    gap = board["rules"]["edge_clearance"]
    if not all(inside(p, board["outline"], s.radius + gap) for p in s.points):
        return False
    return not any(near(s, obstacle, gap) for obstacle in board.get("outside", ()))


def solid_blockers(board, s, net, layer, ignore_ids, index, kind, drill=None):
    blocked = []
    if not board_contains(board, s):
        blocked.append("board_edge")
    gap = board["rules"]["clearance"]
    hole_gap = board["rules"].get("hole_clearance", 0)
    query_box = expand(s.box, max(gap, hole_gap))
    candidates = (
        index.query(layer, query_box)
        if index is not None
        else (
            (o, face_on(o, layer)) for o in copper(board) + board["keepouts"] if layer in occupied_layers(o)
        )
    )
    for item, face in candidates:
        if item["id"] in ignore_ids:
            continue
        if "restrictions" in item or ("rect" in item and "net" not in item):
            restrictions = item.get("restrictions", ["copper"])
            if kind not in restrictions and "copper" not in restrictions:
                continue
        elif same_net(item["net"], net):
            # Plated copper can terminate on or pass through its own net's annulus.
            # A second bore still has to clear the drill, including on the same net.
            if drill and face.drill and near(drill, face.drill, hole_gap):
                blocked.append(item["id"])
            elif (
                face.drill
                and (
                    not item.get("plated", True)
                    or not any(near(s, land, contact=True) for land in face.inner)
                )
                and near(s, face.drill)
            ):
                blocked.append(item["id"])
            continue
        if (
            any(near(s, other, gap) for other in face.outer)
            or face.drill
            and near(s, face.drill, gap)
            or drill
            and face.drill
            and near(drill, face.drill, hole_gap)
        ):
            blocked.append(item["id"])
    return blocked


def check_capsule(
    board, a, b, radius, net, layer, ignore_ids=frozenset(), *, index=None, kind="track", drill=None
):
    return solid_blockers(board, stroke(a, b, radius), net, layer, ignore_ids, index, kind, drill)


def collisions(board):
    index = SpatialIndex(board)
    violations = {}
    for item in copper(board):
        for layer in occupied_layers(item):
            face = face_on(item, layer)
            kind = item.get("primitive", "track" if "a" in item else "via" if "span" in item else "smd_pad")
            parts = list(face.outer)
            if face.drill:
                parts.append(face.drill)
            for s in parts:
                for blocker in solid_blockers(
                    board, s, item["net"], layer, {item["id"]}, index, kind, face.drill
                ):
                    pair = tuple(sorted((item["id"], blocker)))
                    violations[pair, layer] = dict(rule="clearance_or_edge", objects=list(pair), layer=layer)
    return list(violations.values())


def copper_components(board):
    index = SpatialIndex(board)
    parent = {i["id"]: i["id"] for i in copper(board)}
    uncertain = set()

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for layer, rows in index.rows.items():
        for item, face in rows:
            if not item.get("net") or "restrictions" in item or item.get("boundary_only"):
                continue
            ident = item["id"]
            for other, of in index.query(layer, face.box):
                oid = other["id"]
                if (
                    oid >= ident
                    or other.get("net") != item["net"]
                    or "restrictions" in other
                    or other.get("boundary_only")
                ):
                    continue
                if root(oid) == root(ident):
                    continue
                if any(near(s, t, contact=True) for s in face.inner for t in of.inner):
                    parent[root(oid)] = root(ident)
                elif any(near(s, t, contact=True) for s in face.outer for t in of.outer):
                    uncertain.add((oid, ident))
    for a, b in sorted(uncertain):
        require(
            root(a) == root(b),
            "UNSUPPORTED_GEOMETRY",
            "Copper contact is inside an approximation band",
            object_ids=[a, b],
        )
    return {i: root(i) for i in parent}


def connected_pad_pairs(board):
    groups = defaultdict(list)
    components = copper_components(board)
    for p in board["pads"]:
        groups[components[p["id"]]].append(p["id"])
    return {pair for ids in groups.values() for pair in combinations(sorted(ids), 2)}


def connectivity_delta(before_pairs, after_pairs):
    return {
        "connect": [list(pair) for pair in sorted(after_pairs - before_pairs)],
        "disconnect": [list(pair) for pair in sorted(before_pairs - after_pairs)],
    }


def octilinear(a, b):
    dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
    return dx == 0 or dy == 0 or dx == dy


def reduced_direction(a, b):
    """Integer direction of a nonzero segment in lowest terms."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    divisor = math.gcd(dx, dy)
    return dx // divisor, dy // divisor


def touches(a, b, ra, c, d, rb):
    return segment_distance_squared(a, b, c, d) <= (ra + rb) ** 2


def collinear_overlap(a, b, c, d):
    """Positive common length, excluding a single endpoint contact."""
    if cross(a, b, c) or cross(a, b, d):
        return False
    axis = 0 if a[0] != b[0] else 1
    lo, hi = sorted((a[axis], b[axis]))
    other_lo, other_hi = sorted((c[axis], d[axis]))
    return max(lo, other_lo) < min(hi, other_hi)
