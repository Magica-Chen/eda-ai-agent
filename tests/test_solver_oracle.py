"""Replay any board by its pytest seed. Dijkstra uses the same legal graph and h=0."""

import json
import random

import pytest

from eda_ai_agent.errors import EdaError
from eda_ai_agent.routing import propose
from eda_ai_agent.service import inspect_patch


def small_board(board, task, seed):
    rng = random.Random(seed)
    grid = rng.choice([200, 250, 300])
    width, height = rng.randint(4, 7), rng.randint(3, 5)
    x, y = 3 * grid, 2 * grid
    left, right = [x, y + rng.randrange(height) * grid], [x + width * grid, y + rng.randrange(height) * grid]
    task.update(
        grid=grid,
        width=rng.randrange(31, 82),
        corridor=[x - grid // 2, y - grid // 2, right[0] + grid // 2, y + (height - 1) * grid + grid // 2],
        bend_cost=rng.choice([0, 1, 200, 1700]),
        via_cost=rng.choice([0, 251, 12000]),
    )
    for rule in board["constraints"]["rules"]:
        if rule["kind"] == "width":
            rule["values"] = {"min": 1}
        else:
            rule["values"] = {"clearance": rng.randrange(1, 12)}
    for pad, at in zip(board["pads"], [left, right]):
        pad.update(at=at, size_x=85, size_y=85)
    variant = seed % 10
    if variant in (1, 2, 3, 4, 5):
        task.update(
            route_layers=["Top", "Bottom"],
            max_vias=2,
            via_spans=[["Top", "Bottom"]],
            via_diameter=91,
            via_drill=41,
        )
    if variant == 2:
        board["pads"][1]["layers"] = ["Bottom"]
    # Obstacles occupy interior columns so neither terminal has a baseline violation.
    mid = x + grid * rng.randrange(1, width)
    obstacle = board["keepouts"].pop()
    if variant <= 1:
        obstacle.update(
            rect=[mid - 10, 0, mid + 10, 8000], layers=["Top"] if variant == 1 else ["Top", "Bottom"]
        )
        board["keepouts"].append(obstacle)
    elif variant in (2, 3, 6, 7):
        for j in range(rng.randint(1, 4)):
            px = x + grid * rng.randrange(1, width)
            py = y + grid * rng.randrange(height)
            board["keepouts"].append(
                dict(
                    obstacle,
                    id=f"K{j}",
                    layers=[rng.choice(task["route_layers"])],
                    rect=[px - 20, py - 40, px + 50, py + 10],
                )
            )
    elif variant in (4, 8):
        board["tracks"].append(
            dict(
                id="foreign",
                net="B",
                layer="Top",
                a=[mid, y],
                b=[mid + 91, y + grid * (height - 2)],
                width=75,
                locked=True,
            )
        )
    else:
        board["vias"].append(
            dict(
                id="post",
                net="B",
                span=["Top", "Bottom"],
                diameter=101,
                drill=37,
                at=[mid, y + grid * rng.randrange(height)],
                locked=True,
            )
        )


def outcome(board, task, algorithm):
    try:
        return propose(board, task, algorithm)
    except EdaError as exc:
        assert exc.code == "NO_PATH_IN_SEARCH_GRAPH"
        return exc.as_dict()


def independent_cost(patch):
    task = patch["task"]
    total = task["via_cost"] * len(patch["add_vias"])
    previous = None
    for t in patch["add_tracks"]:
        dx, dy = (b - a for a, b in zip(t["a"], t["b"]))
        direction = ((dx > 0) - (dx < 0), (dy > 0) - (dy < 0))
        steps, remainder = divmod(max(abs(dx), abs(dy)), task["grid"])
        assert remainder == 0
        total += steps * (1414 if dx and dy else 1000)
        if previous is not None and direction != previous:
            total += task["bend_cost"]
        previous = direction
    return total


@pytest.mark.parametrize("seed", range(240))
def test_seeded_board_oracle(board, task, seed):
    small_board(board, task, seed)
    results = []
    for algorithm in ("astar", "dijkstra"):
        result = outcome(board, task, algorithm)
        assert json.dumps(result) == json.dumps(outcome(board, task, algorithm))
        results.append(result)
    astar, dijkstra = results
    assert ("error" in astar) == ("error" in dijkstra)
    if "error" in astar:
        assert seed % 10 == 0  # Only the 24 full-stack walls are unreachable.
        assert astar["error"]["details"]["blockers"]
        return
    assert seed % 10 != 0
    if seed % 10 == 1:
        assert len(astar["add_vias"]) == 2
    for patch in results:
        inspect_patch(board, patch)
        assert type(patch["evidence"]["search_cost"]) is int
        assert patch["evidence"]["search_cost"] == independent_cost(patch)
    assert astar["evidence"]["search_cost"] == dijkstra["evidence"]["search_cost"]
    assert astar["evidence"]["expansions"] <= dijkstra["evidence"]["expansions"]
