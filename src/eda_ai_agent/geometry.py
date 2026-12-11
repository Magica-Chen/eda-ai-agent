"""Finite-width 2-D geometry for the explicitly supported fixture subset.

This is NOT Altium DRC. No impedance, creepage, drill/annular rules, polygon fills,
blind vias, pad stacks, teardrops, differential coupling, or SI/PI inference.
"""
from __future__ import annotations
import math
from .errors import require

EPS = 1e-7


def distance(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


def point_segment(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    if dx == dy == 0:
        return distance(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
    return distance(p, (a[0] + t * dx, a[1] + t * dy))


def cross(a, b, p):
    return (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0])


def intersects(a, b, c, d):
    ca, cb, cc, cd = cross(a, b, c), cross(a, b, d), cross(c, d, a), cross(c, d, b)
    if ((ca > EPS and cb < -EPS) or (ca < -EPS and cb > EPS)) and \
       ((cc > EPS and cd < -EPS) or (cc < -EPS and cd > EPS)):
        return True
    return any(abs(v) <= EPS and point_segment(p, x, y) <= EPS
               for v, p, x, y in ((ca, c, a, b), (cb, d, a, b), (cc, a, c, d), (cd, b, c, d)))


def segment_distance(a, b, c, d):
    if intersects(a, b, c, d):
        return 0.0
    return min(point_segment(a, c, d), point_segment(b, c, d),
               point_segment(c, a, b), point_segment(d, a, b))


def segment_rectangle(a, b, rect):
    x0, y0, x1, y1 = rect
    if any(x0 <= p[0] <= x1 and y0 <= p[1] <= y1 for p in (a, b)):
        return 0.0
    corners = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return min(segment_distance(a, b, corners[i], corners[(i + 1) % 4]) for i in range(4))


def occupied_layers(item):
    return [item["layer"]] if "layer" in item else item["layers"]


def capsule(item):
    if "a" in item:
        return item["a"], item["b"], item["width"] / 2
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
    if any(not (o[0] + margin <= p[0] <= o[2] - margin and
                o[1] + margin <= p[1] <= o[3] - margin) for p in (a, b)):
        blocked.append("board_edge")
    clearance = board["rules"]["clearance"]
    for item in copper(board):
        if item["id"] in ignore_ids or layer not in occupied_layers(item) or same_net(item["net"], net):
            continue
        c, d, other_radius = capsule(item)
        if segment_distance(a, b, c, d) + EPS < radius + other_radius + clearance:
            blocked.append(item["id"])
    for item in board["keepouts"]:
        if layer in item["layers"] and segment_rectangle(a, b, item["rect"]) + EPS < radius + clearance:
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
            if segment_distance(a, b, c, d) <= ra + rb + EPS:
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


def overlap_length(first, second):
    a, b, c, d = first["a"], first["b"], second["a"], second["b"]
    if abs(cross(a, b, c)) > EPS or abs(cross(a, b, d)) > EPS:
        return 0.0
    length = distance(a, b)
    if length <= EPS:
        return 0.0
    unit = ((b[0] - a[0]) / length, (b[1] - a[1]) / length)
    project = lambda p: (p[0] - a[0]) * unit[0] + (p[1] - a[1]) * unit[1]
    lo, hi = sorted((project(c), project(d)))
    return max(0.0, min(length, hi) - max(0.0, lo))
