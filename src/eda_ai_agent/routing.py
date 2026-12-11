"""Budgeted local A*/Dijkstra with checked terminal access and authorized drill spans."""

from __future__ import annotations
import copy
import heapq
from collections import Counter, defaultdict
from functools import lru_cache
from itertools import pairwise
from typing import NamedTuple
from .access import access_layers, access_overlap_masks, grid_nodes, terminal
from .geometry import SpatialIndex, reduced_direction, stroke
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


class _State(NamedTuple):
    x: int
    y: int
    layer: str
    heading: int = -1
    vias_used: int = 0
    arrived_by_via: bool = False
    source_access: int = 0
    blocked_exits: int = 0
    last_bore: tuple = ()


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
    start_xy, goal_xy = terminal(task, "source", source), terminal(task, "target", target)
    start_layers, goal_layers = access_layers(task, "source", source), access_layers(task, "target", target)
    entries = grid_nodes(start_xy, step)
    exits = set(grid_nodes(goal_xy, step))
    source_bits, source_edges = access_overlap_masks(start_xy, entries, start_layers, step)
    target_bits, target_edges = access_overlap_masks(goal_xy, exits, goal_layers, step)
    index = SpatialIndex(work, step * 4)
    via_spans = sorted(
        task["via_spans"], key=lambda s: (work["layers"].index(s[1]) - work["layers"].index(s[0]), s)
    )
    chosen_spans = {}
    bore_spacing = task.get("via_drill", 0) + work["rules"].get("hole_clearance", 0)
    # For one span with sub-pitch spacing, every distinct grid site clears
    # the first bore and a second transition at the same site is dominated.
    remember_bore = bore_spacing > step or len(via_spans) > 1

    def delta_cost(at, end):
        dx, dy = (abs(at[i] - end[i]) for i in (0, 1))
        return AXIAL * abs(dx - dy) + DIAGONAL * min(dx, dy)

    headings = {v: i for i, v in enumerate(DIRECTIONS)}
    access_vectors = {reduced_direction(start_xy, p) for p in entries if p != start_xy}
    access_vectors.update(reduced_direction(p, goal_xy) for p in exits if p != goal_xy)
    for vector in sorted(access_vectors - headings.keys()):
        headings[vector] = len(headings)
    reverse = {i: headings.get((-dx, -dy)) for (dx, dy), i in headings.items()}

    def access_move(at, end):
        return headings[reduced_direction(at, end)], (delta_cost(at, end) + step - 1) // step

    # Number of inclusive grid centres in the closed rectangle on all route layers.
    nx, ny = (bounds[i + 2] // step + (-bounds[i]) // step + 1 for i in (0, 1))
    cells = nx * ny * len(layers)
    queue, costs, previous = [], {}, {}
    blockers = Counter()
    expanded = peak = 0
    region = None

    def remaining(state):
        return delta_cost(state, goal_xy) // step

    def fail(limit=None, pending=None):
        # Stale decrease-key entries occupy memory but cannot be a partial route.
        best = min((entry for entry in queue if entry[1] == costs[entry[2]]), default=None)
        if pending is not None and (best is None or pending < best):
            best = pending
        frontier = None
        if best is not None:
            f, g, state = best
            frontier = {
                "state": list(state[:5] + state.last_bore),
                "arrived_by_via": state.arrived_by_via,
                "g": g,
                "f": f,
                "remaining_cost": remaining(state),
            }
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

    def offer(state, g, parent=None, span=None):
        nonlocal peak
        if state in costs and g >= costs[state]:
            return
        h = remaining(state) + (via if state.layer not in goal_layers else 0) if algorithm == "astar" else 0
        entry = (g + h, g, state)
        if len(queue) >= limits["max_open_set"]:
            fail("max_open_set", entry)
        heapq.heappush(queue, entry)
        peak = max(peak, len(queue))
        costs[state] = g
        if parent is not None:
            previous[state] = parent
            if span is not None:
                chosen_spans[state] = span

    @lru_cache(maxsize=8192)
    def track_blockers(a, b, layer):
        if not inside(a, bounds, radius) or not inside(b, bounds, radius):
            return ["corridor"]
        failed = check_capsule(work, a, b, radius, net, layer, index=index)
        failed.extend(
            t["id"]
            for t, _ in index.query(layer, stroke(a, b).box)
            if "a" in t and t["net"] == net and collinear_overlap(a, b, t["a"], t["b"])
        )
        return failed

    @lru_cache(maxsize=4096)
    def via_blockers(at, span):
        vr = half(task["via_diameter"])
        if not inside(at, bounds, vr):
            return ["corridor"]
        return sorted(
            {
                blocker
                for lev in work["layers"][work["layers"].index(span[0]) : work["layers"].index(span[1]) + 1]
                for blocker in check_capsule(
                    work,
                    at,
                    at,
                    vr,
                    net,
                    lev,
                    index=index,
                    kind="via",
                    drill=stroke(at, at, half(task["via_drill"])),
                )
            }
        )

    if cells > limits["max_corridor_cells"]:
        fail("max_corridor_cells")
    for layer in start_layers:
        start = _State(*start_xy, layer)
        if all(v % step == 0 for v in start_xy):
            offer(start, 0)
            continue
        for node in entries:
            failures = track_blockers(start_xy, node, layer)
            if failures:
                blockers.update(failures)
                continue
            heading, cost = access_move(start_xy, node)
            # Any-angle access can overlap another access even when it cannot
            # overlap a grid edge. Account for those exit conflicts at seeding.
            blocked_exits = 0
            if target_bits and layer in goal_layers:
                blocked_exits = sum(
                    target_bits[layer, p] for p in exits if collinear_overlap(start_xy, node, p, goal_xy)
                )
            source_bit = source_bits[layer, node] if heading < len(DIRECTIONS) else 0
            offer(
                _State(*node, layer, heading, source_access=source_bit, blocked_exits=blocked_exits),
                cost,
                start,
            )
    while queue:
        entry = heapq.heappop(queue)
        _, g, state = entry
        if g != costs[state]:
            continue
        x, y, layer, heading, used, arrived_by_via, source_bit, blocked_exits, last_bore = state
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
            return path[::-1], evidence, chosen_spans
        if expanded == limits["max_expansions"]:
            fail("max_expansions", entry)
        expanded += 1
        if region is None:
            region = [x, y, x, y]
        else:
            region = [min(region[0], x), min(region[1], y), max(region[2], x), max(region[3], y)]
        # A reverse planar move overlaps the incoming copper for positive length.
        # A via carries the bend heading across layers but contributes no planar segment.
        backtrack = None if arrived_by_via else reverse.get(heading)
        if at in exits and at != goal_xy and layer in goal_layers:
            direction, cost = access_move(at, goal_xy)
            failures = track_blockers(at, goal_xy, layer)
            if failures:
                blockers.update(failures)
            elif blocked_exits & target_bits[layer, at]:
                blockers["target_access_overlap"] += 1
            else:
                turn = bend if heading not in (-1, direction) else 0
                offer(
                    _State(*goal_xy, layer, direction, used, False, source_bit, blocked_exits, last_bore),
                    g + cost + turn,
                    state,
                )
        for direction, (dx, dy) in enumerate(DIRECTIONS):
            if direction == backtrack:
                continue
            end = (x + dx * step, y + dy * step)
            edge = (min(at, end), max(at, end), layer)
            if source_bit and source_bit & source_edges.get(edge, 0):
                blockers["source_access_overlap"] += 1
                continue
            failures = track_blockers(*edge)
            if failures:
                blockers.update(failures)
                continue
            cost = DIAGONAL if dx and dy else AXIAL
            if heading not in (-1, direction):
                cost += bend
            forbidden = blocked_exits | target_edges.get(edge, 0)
            offer(
                _State(*end, layer, direction, used, False, source_bit, forbidden, last_bore), g + cost, state
            )
        if len(layers) > 1 and task["via_spans"] and used < task["max_vias"]:
            if last_bore and (x - last_bore[0]) ** 2 + (y - last_bore[1]) ** 2 < bore_spacing**2:
                blockers["prior_via_drill"] += 1
                continue
            remember = at if remember_bore and used + 1 < task["max_vias"] else ()
            for span in via_spans:
                span_layers = work["layers"][
                    work["layers"].index(span[0]) : work["layers"].index(span[1]) + 1
                ]
                if layer not in span_layers:
                    continue
                failures = via_blockers(at, tuple(span))
                if failures:
                    blockers.update(failures)
                    continue
                for other in layers:
                    if layer != other and other in span_layers:
                        offer(
                            _State(x, y, other, heading, used + 1, True, source_bit, blocked_exits, remember),
                            g + via,
                            state,
                            span,
                        )
    fail()


def _check_candidate_overlap(tracks, evidence):
    # Group by layer and exact supporting line. Ordered endpoints then give a
    # one-dimensional interval test for both grid tracks and arbitrary access angles.
    lines = defaultdict(list)
    for track in tracks:
        a, b = sorted((track["a"], track["b"]))
        dx, dy = reduced_direction(a, b)
        offset = dx * a[1] - dy * a[0]
        lines[track["layer"], dx, dy, offset].append((a, b, track["id"]))
    for (layer, _, _, _), intervals in lines.items():
        for (_, b, first), (c, d, second) in pairwise(sorted(intervals)):
            if c < b:
                raise EdaError(
                    "SELF_OVERLAPPING_CANDIDATE",
                    "Assembled tracks overlap on the same layer. This is not a proof of unroutability.",
                    layer=layer,
                    object_ids=[first, second],
                    overlap=[c, min(b, d)],
                    **evidence,
                )


def propose(
    board: dict,
    task: dict,
    algorithm: str = "astar",
    max_expansions: int = DEFAULT_EXPANSIONS,
    max_open_set: int = DEFAULT_OPEN_SET,
    max_corridor_cells: int = DEFAULT_CORRIDOR_CELLS,
    *, reservations=(),
) -> dict:
    validate_board(board)
    validate_task(board, task)
    check_proposal_args(task, algorithm, max_expansions, max_open_set, max_corridor_cells)
    work = kernel_board(board, task)
    work["keepouts"].extend(reservations)
    source, target = (find_pad(work, task[k]) for k in ("source", "target"))
    # Never erase arbitrary copper to make search easier.
    deletable = {t["id"]: t for t in work["tracks"] + work["vias"]}
    for identity in task.get("allow_delete_ids", []):
        require(
            identity in deletable and editable_copper(deletable[identity], task["net"]),
            "PROTECTED_OBJECT",
            "Deletion must name unlocked copper on the task net",
            object_id=identity,
        )
    delete = set(task.get("allow_delete_ids", []))
    remaining_board = with_copper_edits(work, delete, [], [])
    limits = dict(
        max_expansions=max_expansions, max_open_set=max_open_set, max_corridor_cells=max_corridor_cells
    )
    path, evidence, spans = _search(remaining_board, task, source, target, algorithm, limits)
    width = task["width"]
    op = digest(["pad-access-v1", digest(board), task, algorithm])
    tracks, vias, access_ids = [], [], []
    for before, after in zip(path, path[1:]):
        if before[2] != after[2]:
            vias.append(
                {
                    "id": f"{op}-v{len(vias)}",
                    "net": task["net"],
                    "at": list(before[:2]),
                    "diameter": task["via_diameter"],
                    "drill": task["via_drill"],
                    "span": spans[after],
                    "locked": False,
                }
            )
            continue
        segment = {
            "id": f"{op}-t{len(tracks)}",
            "net": task["net"],
            "layer": before[2],
            "a": list(before[:2]),
            "b": list(after[:2]),
            "width": width,
            "locked": False,
        }
        access = any(v % task["grid"] for p in (before, after) for v in p[:2])
        if access:
            access_ids.append(segment["id"])
        if (
            not access
            and tracks
            and tracks[-1]["id"] not in access_ids
            and tracks[-1]["layer"] == segment["layer"]
            and tracks[-1]["b"] == segment["a"]
        ):
            old = tracks[-1]
            u = (old["b"][0] - old["a"][0], old["b"][1] - old["a"][1])
            v = (segment["b"][0] - segment["a"][0], segment["b"][1] - segment["a"][1])
            if u[0] * v[1] == u[1] * v[0] and u[0] * v[0] + u[1] * v[1] > 0:
                old["b"] = segment["b"]
                continue
        tracks.append(segment)
    _check_candidate_overlap(tracks, evidence)
    lengths = {"axial": 0, "diagonal": 0}
    for track in tracks:
        dx, dy = (abs(a - b) for a, b in zip(track["a"], track["b"]))
        if dx and dy and dx != dy:
            lengths.setdefault("access_squared", []).append(dx * dx + dy * dy)
        else:
            lengths["diagonal" if dx and dy else "axial"] += max(dx, dy)
    if access_ids:
        evidence["access_tracks"] = access_ids
    deletions = [
        {"id": item["id"], "kind": kind, "old": {k: v for k, v in item.items() if k != "id"}}
        for kind in ("track", "via")
        for item in board[kind + "s"]
        if item["id"] in delete
    ]
    after = with_copper_edits(board, delete, tracks, vias)
    before_pairs = connected_pad_pairs(work)
    after_pairs = connected_pad_pairs(kernel_board(after, task))
    patch = {
        "schema": "eda-ai-agent.patch.v2",
        "operation_id": op,
        "units": dict(board["units"]),
        "base_fingerprint": digest(board),
        "constraint_fingerprint": digest(board["constraints"]),
        "board_id": board["board_id"],
        "task": copy.deepcopy(task),
        "deletions": deletions,
        "updates": [],
        "max_mutations": task.get("max_mutations", 288),
        "expected_connectivity_delta": connectivity_delta(before_pairs, after_pairs),
        "add_tracks": tracks,
        "add_arcs": [],
        "add_vias": vias,
        "evidence": {
            **evidence,
            "length": lengths,
            "via_count": len(vias),
            "native_drc": "NOT_RUN",
            "optimality_scope": "represented bounded search graph only",
        },
    }
    return validate_patch(board, patch)
