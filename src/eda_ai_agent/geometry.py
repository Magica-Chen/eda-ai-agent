"""Finite-width 2-D geometry for the explicitly supported fixture subset.

This is NOT Altium DRC. No impedance, creepage, drill/annular rules, polygon fills,
blind vias, pad stacks, teardrops, differential coupling, or SI/PI inference.
"""
from __future__ import annotations
import math
from fractions import Fraction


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
        if (max(a[axis], b[axis]) < min(c[axis], d[axis]) or
                max(c[axis], d[axis]) < min(a[axis], b[axis])):
            return False
    return cross(a, b, c) * cross(a, b, d) <= 0 and cross(c, d, a) * cross(c, d, b) <= 0


def segment_distance_squared(a, b, c, d):
    if a[0] == b[0] and a[1] == b[1]:
        return point_segment_squared(a, c, d)
    if c[0] == d[0] and c[1] == d[1]:
        return point_segment_squared(c, a, b)
    if intersects(a, b, c, d):
        return 0
    return min(point_segment_squared(a, c, d), point_segment_squared(b, c, d),
               point_segment_squared(c, a, b), point_segment_squared(d, a, b))


def inside(point, rect, margin=0):
    return (rect[0] + margin <= point[0] <= rect[2] - margin and
            rect[1] + margin <= point[1] <= rect[3] - margin)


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
    return board["pads"] + board["tracks"] + board["vias"]


def same_net(left, right):
    return left != "" and left == right


def check_capsule(board, a, b, radius, net, layer, ignore_ids=frozenset()):
    """Return blocker IDs; never infer clearance solely from occupied grid cells."""
    blocked = []
    o = board["outline"]
    margin = radius + board["rules"]["edge_clearance"]
    if any(not inside(p, o, margin) for p in (a, b)):
        blocked.append("board_edge")
    clearance = board["rules"]["clearance"]
    for item in copper(board):
        if item["id"] in ignore_ids or layer not in occupied_layers(item) or same_net(item["net"], net):
            continue
        c, d, other_radius = capsule(item)
        if segment_distance_squared(a, b, c, d) < (radius + other_radius + clearance) ** 2:
            blocked.append(item["id"])
    for item in board["keepouts"]:
        if layer in item["layers"] and segment_rectangle_squared(a, b, item["rect"]) < (radius + clearance) ** 2:
            blocked.append(item["id"])
    return blocked


def collisions(board):
    violations = []
    for item in copper(board):
        a, b, radius = capsule(item)
        for layer in occupied_layers(item):
            for blocker in check_capsule(board, a, b, radius, item["net"], layer, {item["id"]}):
                violations.append({"rule": "clearance_or_edge", "objects": sorted([item["id"], blocker]), "layer": layer})
    unique = {(v["rule"], tuple(v["objects"]), v["layer"]): v for v in violations}
    return list(unique.values())


def connected_pad_pairs(board):
    """Geometric copper contact, not just a shared net label."""
    items = copper(board)
    parent = list(range(len(items)))
    def root(i):
        while i != parent[i]:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i
    for i, first in enumerate(items):
        a, b, ra = capsule(first)
        for j in range(i):
            second = items[j]
            if not same_net(first["net"], second["net"]) or not set(occupied_layers(first)) & set(occupied_layers(second)):
                continue
            c, d, rb = capsule(second)
            if touches(a, b, ra, c, d, rb):
                parent[root(i)] = root(j)
    pads = {p["id"] for p in board["pads"]}
    indices = [i for i, p in enumerate(items) if p["id"] in pads]
    return {tuple(sorted((items[i]["id"], items[j]["id"]))) for i in indices for j in indices
            if i < j and root(i) == root(j)}


def connectivity_delta(before_pairs, after_pairs):
    return {
        "connect": [list(pair) for pair in sorted(after_pairs - before_pairs)],
        "disconnect": [list(pair) for pair in sorted(before_pairs - after_pairs)],
    }


def octilinear(a, b):
    dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
    return dx == 0 or dy == 0 or dx == dy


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
