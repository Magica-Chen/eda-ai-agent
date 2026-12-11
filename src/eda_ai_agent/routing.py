"""Bounded local A*/Dijkstra. The host AI must choose endpoints and corridor.

Grid-aligned terminals, a rectangle corridor, straight octilinear tracks and
through vias only. Exhaustion is NOT proof of physical unroutability.
"""

from __future__ import annotations
import copy
import heapq
from collections import Counter
from functools import lru_cache
from .errors import require, EdaError
from .geometry import check_capsule, connected_pad_pairs, connectivity_delta, collinear_overlap, half, inside
from .model import (
    check_task_fields,
    find_pad,
    validate_board,
    validate_patch,
    validate_task,
    with_copper_edits,
)
from .storage import digest
from .support import editable_copper, kernel_board

DIRECTIONS = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))
AXIAL, DIAGONAL = 1000, 1414
DEFAULT_EXPANSIONS, DEFAULT_OPEN_SET, DEFAULT_CORRIDOR_CELLS = 50000, 100000, 250000


def check_proposal_args(
    task,
    algorithm="astar",
    max_expansions=DEFAULT_EXPANSIONS,
    max_open_set=DEFAULT_OPEN_SET,
    max_corridor_cells=DEFAULT_CORRIDOR_CELLS,
):
    check_task_fields(task)
    require(algorithm in ("astar", "dijkstra"), "UNSUPPORTED_ALGORITHM", "Use astar or dijkstra")
    for name, value, cap in (
        ("max_expansions", max_expansions, 200000),
        ("max_open_set", max_open_set, 400000),
        ("max_corridor_cells", max_corridor_cells, 1000000),
    ):
        require(
            type(value) is int and 1 <= value <= cap,
            "BUDGET_EXCEEDED",
            "Invalid search budget",
            budget=name,
            maximum=cap,
        )


def _search(work, task, source, target, algorithm, limits):
    step, bounds = task["grid"], task["corridor"]
    layers, net = sorted(task["route_layers"]), task["net"]
    radius = half(task["width"])
    bend, via = task.get("bend_cost", 200), task.get("via_cost", 12000)
    goal_xy, goal_layers = tuple(target["at"]), set(target["layers"])
    # Number of inclusive grid centres in the closed rectangle on all route layers.
    nx, ny = (bounds[i + 2] // step + (-bounds[i]) // step + 1 for i in (0, 1))
    cells = nx * ny * len(layers)
    queue, costs, previous = [], {}, {}
    blockers = Counter()
    expanded = peak = 0
    region = None

    def remaining(state):
        dx, dy = (abs(state[i] - goal_xy[i]) // step for i in (0, 1))
        return AXIAL * abs(dx - dy) + DIAGONAL * min(dx, dy)

    def fail(limit=None, pending=None):
        # Stale decrease-key entries occupy memory but cannot be a partial route.
        best = min((entry for entry in queue if entry[1] == costs[entry[2]]), default=None)
        if pending is not None and (best is None or pending < best):
            best = pending
        frontier = None
        if best is not None:
            f, g, state = best
            frontier = {"state": list(state), "g": g, "f": f, "remaining_cost": remaining(state)}
        closest = min((remaining(state) for state in costs), default=None)
        actions = [
            "Consider widening the corridor within board bounds",
            "Review authorization for another layer",
            "Consider authorizing a through via",
            "Review deletion of named editable same-net copper",
        ]
        if limit == "max_corridor_cells":
            actions = ["Narrow the corridor or coarsen the grid while preserving pad access"]
        elif limit:
            actions.insert(0, f"Review {limit} before retrying")
        raise EdaError(
            "SEARCH_BUDGET_EXHAUSTED" if limit else "NO_PATH_IN_SEARCH_GRAPH",
            "Local search stopped; not a proof of unroutability",
            budget_status=limit or "graph_exhausted",
            limits=limits,
            expanded=expanded,
            peak_open_set=peak,
            corridor_cells=cells,
            expanded_bounds=region,
            blockers=sorted(blockers.items(), key=lambda item: (-item[1], item[0])),
            cheapest_frontier=frontier,
            closest_reached_cost=closest,
            suggested_actions=actions,
        )

    def offer(state, g, parent=None):
        nonlocal peak
        if state in costs and g >= costs[state]:
            return
        entry = (g + (remaining(state) if algorithm == "astar" else 0), g, state)
        if len(queue) >= limits["max_open_set"]:
            fail("max_open_set", entry)
        heapq.heappush(queue, entry)
        peak = max(peak, len(queue))
        costs[state] = g
        if parent is not None:
            previous[state] = parent

    @lru_cache(maxsize=8192)
    def track_blockers(a, b, layer):
        if not inside(a, bounds, radius) or not inside(b, bounds, radius):
            return ["corridor"]
        failed = check_capsule(work, a, b, radius, net, layer)
        failed.extend(
            t["id"]
            for t in work["tracks"]
            if t["net"] == net and t["layer"] == layer and collinear_overlap(a, b, t["a"], t["b"])
        )
        return failed

    @lru_cache(maxsize=4096)
    def via_blockers(at):
        vr = half(task["via_diameter"])
        if not inside(at, bounds, vr):
            return ["corridor"]
        return sorted(
            {blocker for lev in work["layers"] for blocker in check_capsule(work, at, at, vr, net, lev)}
        )

    if cells > limits["max_corridor_cells"]:
        fail("max_corridor_cells")
    for layer in sorted(set(layers) & set(source["layers"])):
        offer((*source["at"], layer, -1, 0), 0)
    while queue:
        entry = heapq.heappop(queue)
        _, g, state = entry
        if g != costs[state]:
            continue
        x, y, layer, heading, used = state
        at = (x, y)
        if at == goal_xy and layer in goal_layers:
            path = [state]
            while path[-1] in previous:
                path.append(previous[path[-1]])
            evidence = {
                "algorithm": algorithm,
                "expansions": expanded,
                "search_cost": g,
                "cost_model": {"axial": AXIAL, "diagonal": DIAGONAL, "bend": bend, "via": via},
            }
            return path[::-1], evidence
        if expanded == limits["max_expansions"]:
            fail("max_expansions", entry)
        expanded += 1
        if region is None:
            region = [x, y, x, y]
        else:
            region = [min(region[0], x), min(region[1], y), max(region[2], x), max(region[3], y)]
        for direction, (dx, dy) in enumerate(DIRECTIONS):
            end = (x + dx * step, y + dy * step)
            failures = track_blockers(min(at, end), max(at, end), layer)
            if failures:
                blockers.update(failures)
                continue
            cost = DIAGONAL if dx and dy else AXIAL
            if heading not in (-1, direction):
                cost += bend
            offer((*end, layer, direction, used), g + cost, state)
        if len(layers) > 1 and task["via_spans"] and used < task["max_vias"]:
            failures = via_blockers(at)
            if failures:
                blockers.update(failures)
            else:
                for other in layers:
                    if layer != other:
                        offer((x, y, other, heading, used + 1), g + via, state)
    fail()


def propose(board: dict, task: dict, algorithm: str = "astar", max_expansions: int = DEFAULT_EXPANSIONS,
            max_open_set: int = DEFAULT_OPEN_SET, max_corridor_cells: int = DEFAULT_CORRIDOR_CELLS) -> dict:
    validate_board(board); validate_task(board, task)
    check_proposal_args(task, algorithm, max_expansions, max_open_set, max_corridor_cells)
    work = kernel_board(board, task)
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
    remaining_board = with_copper_edits(work, delete, [], [])
    limits = dict(max_expansions=max_expansions, max_open_set=max_open_set, max_corridor_cells=max_corridor_cells)
    path, evidence = _search(remaining_board, task, source, target, algorithm, limits)
    width = task["width"]
    op = digest(["integer-octile-v1", digest(board), task, algorithm])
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
    before_pairs = connected_pad_pairs(work)
    after_pairs = connected_pad_pairs(kernel_board(after, task))
    patch = {"schema": "eda-ai-agent.patch.v2", "operation_id": op, "units": dict(board["units"]),
            "base_fingerprint": digest(board), "constraint_fingerprint": digest(board["constraints"]),
            "board_id": board["board_id"], "task": copy.deepcopy(task), "deletions": deletions, "updates": [],
            "max_mutations": task.get("max_mutations", 288),
            "expected_connectivity_delta": connectivity_delta(before_pairs, after_pairs),
            "add_tracks": tracks, "add_arcs": [], "add_vias": vias,
            "evidence": {**evidence, "length": lengths,
                         "via_count": len(vias),
                         "native_drc": "NOT_RUN", "optimality_scope": "represented bounded search graph only"}}
    return validate_patch(board, patch)
