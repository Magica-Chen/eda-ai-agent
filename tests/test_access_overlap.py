import random

import pytest

from eda_ai_agent.access import access_overlap_masks, grid_nodes
from eda_ai_agent.contracts import structure
from eda_ai_agent.errors import EdaError
from eda_ai_agent.geometry import collinear_overlap
from eda_ai_agent.routing import propose
from eda_ai_agent.service import inspect_patch


def small_tracks(board, task):
    for rule in board["constraints"]["rules"]:
        if rule["kind"] == "clearance":
            rule["values"]["clearance"] = 10
        elif rule["kind"] == "width":
            rule["values"]["min"] = 10
    task.update(grid=1000, width=10, corridor=[500, 500, 7500, 4500])
    for pad in board["pads"]:
        pad.update(size_x=40, size_y=40)


@pytest.mark.parametrize("algorithm", ["astar", "dijkstra"])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("bend_cost", [200, 1200])
def test_access_loop_must_route_around_keepouts(board, task, algorithm, reverse, bend_cost):
    small_tracks(board, task)
    task["bend_cost"] = bend_cost
    board["pads"][0]["at"], board["pads"][1]["at"] = [1200, 3000], [1400, 3000]
    if reverse:
        task["source"], task["target"] = task["target"], task["source"]
    rects = ([500, 3100, 1430, 4100], [1700, 2950, 5500, 3050], [1180, 2800, 5500, 2900])
    template = board["keepouts"][0]
    board["keepouts"] = [dict(template, id=f"K{i}", rect=rect) for i, rect in enumerate(rects)]
    candidate = propose(board, task, algorithm)
    inspect_patch(board, candidate)
    assert max(max(t["a"][0], t["b"][0]) for t in candidate["add_tracks"]) == 6000
    # With default costs the diagonals shorten the detour. With the larger bend
    # cost the six-track alternative around the same keepouts is cheaper.
    assert candidate["evidence"]["search_cost"] == {200: 13477, 1200: 19449}[bend_cost]
    if bend_cost == 1200:
        assert len(candidate["add_tracks"]) == 6


def test_assembled_overlap_returns_structured_failure(board, task, monkeypatch):
    small_tracks(board, task)
    board["keepouts"].clear()
    board["pads"][0]["at"], board["pads"][1]["at"] = [1200, 3000], [1400, 3000]
    # Inject the previously accepted loop after search to exercise the assembly guard.
    xy = [
        (1200, 3000),
        (1000, 3000),
        (1000, 2000),
        (1000, 1000),
        (2000, 1000),
        (1000, 2000),
        (1000, 3000),
        (1400, 3000),
    ]
    result = ([(x, y, "Top") for x, y in xy], dict(algorithm="astar", expansions=24, search_cost=7014), {})
    monkeypatch.setattr("eda_ai_agent.routing._search", lambda *args: result)
    with pytest.raises(EdaError, match="not a proof of unroutability") as exc:
        propose(board, task)
    structure("error.v1", exc.value.as_dict())
    error = exc.value.as_dict()["error"]
    assert error["code"] == "SELF_OVERLAPPING_CANDIDATE"
    details = error["details"]
    assert details["layer"] == "Top" and len(set(details["object_ids"])) == 2
    assert details["overlap"] in ([[1000, 3000], [1200, 3000]], [[1000, 2000], [1000, 3000]])
    assert details["search_cost"] == 7014


@pytest.mark.parametrize("terminal", [(0, 0), (14, 0), (0, -11), (-3, 3), (-4, -4), (4, 7)])
def test_access_grid_conflicts_match_exact_overlap(terminal):
    step = 10
    nodes = grid_nodes(terminal, step)
    layers = ("Top", "Bottom")
    bits, edges = access_overlap_masks(terminal, nodes, layers, step)
    # Enumerate every undirected grid edge in a box containing all access segments.
    for x in range(-40, 41, step):
        for y in range(-40, 41, step):
            a = (x, y)
            for dx, dy in ((0, 10), (10, -10), (10, 0), (10, 10)):
                b = (x + dx, y + dy)
                for layer in layers:
                    expected = sum(
                        bits[layer, n]
                        for n in nodes
                        if n != terminal and collinear_overlap(a, b, terminal, n)
                    )
                    assert edges.get((a, b, layer), 0) == expected


@pytest.mark.parametrize("algorithm", ["astar", "dijkstra"])
def test_seeded_offgrid_candidates_pass_inspection(board, task, algorithm):
    small_tracks(board, task)
    rng = random.Random(80802)
    template = board["keepouts"].pop()
    task.update(
        route_layers=["Top", "Bottom"],
        via_spans=[["Top", "Bottom"]],
        via_diameter=60,
        via_drill=10,
        max_vias=1,
    )
    # Mix exact axial and diagonal alignments with arbitrary access headings.
    for i in range(72):
        x, y = rng.choice((2000, 3000, 4000)), rng.choice((2000, 3000))
        u, v = rng.choice((x, 5000, 6000)), rng.choice((y, 2000, 3000))
        dx, dy = rng.sample(range(50, 500, 50), 2)
        source, target = [
            ((x + dx, y), (u + dy, y)),
            ((x, y + dx), (x, v + dy)),
            ((x + dx, y + dx), (u + dy, v + dy)),
            ((x + dx, y - dy), (u - dy, v + dx)),
        ][i % 4]
        for pad, at in zip(board["pads"], (source, target)):
            pad["at"] = list(at)
        board["pads"][1]["layers"] = ["Bottom"] if i % 5 == 0 else ["Top"]
        # Keep terminal lands clear and leave the outer grid lanes open.
        board["keepouts"] = [dict(template, rect=[3400, 1600, 3600, 1700])] if i % 3 else []
        candidate = propose(board, task, algorithm)
        inspect_patch(board, candidate)
