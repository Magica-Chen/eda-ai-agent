"""Independent classic graph algorithms; no EDA engine or model weights.

A*/Dijkstra on the local PCB graph live in routing.py. These generic helpers
are useful for small topology/alternative-plan graphs, not board-level autorouting.
"""
from __future__ import annotations
import heapq
import itertools
import math
from .errors import require


def dijkstra(graph: dict, start: str, goal: str, banned_edges=frozenset(), banned_nodes=frozenset()):
    counter = itertools.count()
    queue = [(0.0, next(counter), start, (start,))]
    costs = {start: 0.0}
    if start in banned_nodes or goal in banned_nodes:
        return None
    while queue:
        cost, _, node, path = heapq.heappop(queue)
        if cost != costs.get(node):
            continue
        if node == goal:
            return cost, list(path)
        for other, weight in graph.get(node, {}).items():
            require(math.isfinite(weight) and weight >= 0, "INVALID_GRAPH", "Nonnegative finite weights required")
            if other in banned_nodes or (node, other) in banned_edges:
                continue
            updated = cost + weight
            if updated < costs.get(other, math.inf):
                costs[other] = updated
                heapq.heappush(queue, (updated, next(counter), other, path + (other,)))
    return None


def yen_k_paths(graph: dict, start: str, goal: str, k: int = 3):
    """Yen's K shortest loopless paths for a small directed weighted graph."""
    require(1 <= k <= 32, "BUDGET_EXCEEDED", "k must be 1..32")
    first = dijkstra(graph, start, goal)
    if first is None:
        return []
    accepted = [first]
    candidates, queued = [], set()
    for _ in range(1, k):
        previous = accepted[-1][1]
        for i in range(len(previous) - 1):
            root = previous[:i + 1]
            banned = {(p[i], p[i + 1]) for _, p in accepted if len(p) > i + 1 and p[:i + 1] == root}
            spur = dijkstra(graph, root[-1], goal, banned, frozenset(root[:-1]))
            if spur is None:
                continue
            path = root[:-1] + spur[1]
            key = tuple(path)
            if key in queued or any(path == p for _, p in accepted):
                continue
            cost = sum(graph[a][b] for a, b in zip(path, path[1:]))
            heapq.heappush(candidates, (cost, key)); queued.add(key)
        if not candidates:
            break
        cost, path = heapq.heappop(candidates)
        accepted.append((cost, list(path)))
    return accepted


def prim_topology(points: dict[str, list[int]]):
    """Euclidean MST proposal, NOT obstacle-aware/Steiner/electrical topology."""
    if not points:
        return []
    done = {sorted(points)[0]}
    result = []
    while len(done) < len(points):
        cost, a, b = min((math.dist(points[a], points[b]), a, b)
                         for a in done for b in points if b not in done)
        result.append({"source": a, "target": b, "distance_um": cost})
        done.add(b)
    return result
