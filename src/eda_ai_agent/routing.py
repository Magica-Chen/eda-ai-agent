"""Bounded local A*/Dijkstra. The host AI must choose endpoints and corridor.

Grid-aligned terminals, a rectangle corridor, straight octilinear tracks and
through vias only. Exhaustion is NOT proof of physical unroutability.
"""
from __future__ import annotations
import copy
import heapq
import itertools
import math
from collections import Counter
from .errors import require, EdaError
from .geometry import check_capsule, connected_pad_pairs, connectivity_delta, distance
from .model import check_task_fields, find_pad, validate_board, validate_patch, validate_task, with_copper_edits
from .storage import digest
from .support import editable_copper, kernel_board

DIRECTIONS = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))


def check_proposal_args(task, algorithm="astar", max_expansions=50000):
    check_task_fields(task)
    require(algorithm in ("astar", "dijkstra"), "UNSUPPORTED_ALGORITHM", "Use astar or dijkstra")
    require(type(max_expansions) is int and 1 <= max_expansions <= 200000,
            "BUDGET_EXCEEDED", "Invalid search budget")


def propose(board: dict, task: dict, algorithm: str = "astar", max_expansions: int = 50000) -> dict:
    validate_board(board); validate_task(board, task)
    check_proposal_args(task, algorithm, max_expansions)
    work = kernel_board(board, task)
    before_pairs = connected_pad_pairs(work)
    source, target = find_pad(board, task["source"]), find_pad(board, task["target"])
    step = task["grid"]
    require(all(v % step == 0 for p in (source, target) for v in p["at"]),
            "UNSUPPORTED_PAD_ACCESS", "This alpha requires grid-aligned pad centers; reduce grid or supply an explicit candidate")
    # Never erase arbitrary copper to make search easier.
    deletable = {t["id"]: t for t in work["tracks"] + work["vias"]}
    for identity in task.get("allow_delete_ids", []):
        require(identity in deletable and editable_copper(deletable[identity], task["net"]),
                "PROTECTED_OBJECT", "Deletion must name unlocked copper on the task net", object_id=identity)
    delete = set(task.get("allow_delete_ids", []))
    work = with_copper_edits(work, delete, [], [])
    layers, bounds = task["route_layers"], task["corridor"]
    width, radius = task["width"], task["width"] / 2
    goal_layers = set(target["layers"]) & set(layers)
    # State includes entry direction AND remaining via resource.
    # Two arrivals at the same xy/layer need not be equivalent.
    counter, queue, costs, previous = itertools.count(), [], {}, {}
    def heuristic(state):
        if algorithm == "dijkstra":
            return 0.0
        dx, dy = abs(state[0] - target["at"][0]), abs(state[1] - target["at"][1])
        return max(dx, dy) + (math.sqrt(2) - 1) * min(dx, dy)
    for layer in layers:
        if layer in source["layers"]:
            start = (*source["at"], layer, -1, 0)
            costs[start] = 0.0
            heapq.heappush(queue, (heuristic(start), next(counter), 0.0, start))
    blockers, expansions, final = Counter(), 0, None
    while queue:
        _, _, g, state = heapq.heappop(queue)
        if g != costs.get(state):
            continue
        if list(state[:2]) == target["at"] and state[2] in goal_layers:
            final = state; break
        expansions += 1
        if expansions > max_expansions:
            raise EdaError("SEARCH_BUDGET_EXHAUSTED", "Local search stopped; no claim of physical unroutability",
                           expanded=expansions, blockers=blockers.most_common(8))
        x, y, layer, heading, used = state
        moves = []
        for direction, (dx, dy) in enumerate(DIRECTIONS):
            end = (x + dx * step, y + dy * step)
            if not (bounds[0] + radius <= end[0] <= bounds[2] - radius and
                    bounds[1] + radius <= end[1] <= bounds[3] - radius):
                continue
            failures = check_capsule(work, (x, y), end, radius, task["net"], layer)
            if failures:
                blockers.update(failures); continue
            bend = step * 0.2 if heading not in (-1, direction) else 0.0
            moves.append(((*end, layer, direction, used), distance((x, y), end) + bend))
        if task["via_spans"] and used < task["max_vias"]:
            vr = task["via_diameter"] / 2
            if bounds[0] + vr <= x <= bounds[2] - vr and bounds[1] + vr <= y <= bounds[3] - vr:
                failures = [b for lev in work["layers"]
                            for b in check_capsule(work, (x, y), (x, y), vr, task["net"], lev)]
                if not failures:
                    moves += [((x, y, lev, heading, used + 1), step * 12.0)
                              for lev in layers if lev != layer]
                else:
                    blockers.update(failures)
        for nxt, cost in moves:
            tentative = g + cost
            if tentative + 1e-9 < costs.get(nxt, math.inf):
                costs[nxt] = tentative
                previous[nxt] = state
                heapq.heappush(queue, (tentative + heuristic(nxt), next(counter), tentative, nxt))
    require(final is not None, "NO_PATH_IN_SEARCH_GRAPH", "No route in this grid and corridor; not a physical impossibility proof",
            expanded=expansions, blockers=blockers.most_common(8))
    path, cursor = [final], final
    while cursor in previous:
        cursor = previous[cursor]; path.append(cursor)
    path.reverse()
    op = digest([digest(board), task, algorithm])
    tracks, vias = [], []
    for before, after in zip(path, path[1:]):
        if before[2] != after[2]:
            vias.append({"id": f"{op}-v{len(vias)}", "net": task["net"], "at": list(before[:2]),
                         "diameter": task["via_diameter"], "drill": task["via_drill"],
                         "span": [work["layers"][0], work["layers"][-1]], "locked": False})
            continue
        segment = {"id": f"{op}-t{len(tracks)}", "net": task["net"], "layer": before[2],
                   "a": list(before[:2]), "b": list(after[:2]), "width": width, "locked": False}
        if tracks and tracks[-1]["layer"] == segment["layer"] and tracks[-1]["b"] == segment["a"]:
            old = tracks[-1]
            u = (old["b"][0] - old["a"][0], old["b"][1] - old["a"][1])
            v = (segment["b"][0] - segment["a"][0], segment["b"][1] - segment["a"][1])
            if u[0] * v[1] == u[1] * v[0] and u[0] * v[0] + u[1] * v[1] > 0:
                old["b"] = segment["b"]; continue
        tracks.append(segment)
    lengths = {"axial": 0, "diagonal": 0}
    for track in tracks:
        dx, dy = (abs(a-b) for a,b in zip(track["a"], track["b"]))
        lengths["diagonal" if dx and dy else "axial"] += max(dx, dy)
    deletions = [{"id": item["id"], "kind": kind, "old": {k:v for k,v in item.items() if k != "id"}}
                 for kind in ("track", "via") for item in board[kind + "s"] if item["id"] in delete]
    after = with_copper_edits(board, delete, tracks, vias)
    after_pairs = connected_pad_pairs(kernel_board(after, task))
    patch = {"schema": "eda-ai-agent.patch.v2", "operation_id": op, "units": dict(board["units"]),
            "base_fingerprint": digest(board), "constraint_fingerprint": digest(board["constraints"]),
            "board_id": board["board_id"], "task": copy.deepcopy(task), "deletions": deletions, "updates": [],
            "max_mutations": task.get("max_mutations", 288),
            "expected_connectivity_delta": connectivity_delta(before_pairs, after_pairs),
            "add_tracks": tracks, "add_arcs": [], "add_vias": vias,
            "evidence": {"algorithm": algorithm, "expansions": expansions, "length": lengths,
                         "via_count": len(vias), "search_cost": costs[final] / step,
                         "native_drc": "NOT_RUN", "optimality_scope": "represented bounded search graph only"}}
    return validate_patch(board, patch)
