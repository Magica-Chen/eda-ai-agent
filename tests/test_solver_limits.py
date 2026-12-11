import pytest

from eda_ai_agent.algorithms import dijkstra, prim_topology, yen_k_paths
from eda_ai_agent.errors import EdaError
from eda_ai_agent.routing import propose
from eda_ai_agent.service import inspect_patch


@pytest.mark.parametrize("name", ["max_expansions", "max_open_set", "max_corridor_cells"])
def test_refusal_evidence(board, task, name):
    with pytest.raises(EdaError, match="not a proof of unroutability") as exc:
        propose(board, task, **{name: 1})
    assert exc.value.code == "SEARCH_BUDGET_EXHAUSTED"
    d = exc.value.details
    assert d["budget_status"] == name and d["limits"][name] == 1
    assert d["corridor_cells"] == 45 * 29 and d["suggested_actions"]
    if name == "max_corridor_cells":
        assert d["expanded"] == d["peak_open_set"] == 0
        assert d["expanded_bounds"] is d["cheapest_frontier"] is None
    else:
        assert d["expanded"] == 1
        assert d["expanded_bounds"] == [1000, 4000, 1000, 4000]
        x, y, *_ = d["cheapest_frontier"]["state"]
        dx, dy = abs(x - 11000) // 250, abs(y - 4000) // 250
        frontier = d["cheapest_frontier"]
        assert frontier["remaining_cost"] == 1000 * abs(dx - dy) + 1414 * min(dx, dy)
        assert frontier["f"] == frontier["g"] + frontier["remaining_cost"]
        if name == "max_open_set":
            assert d["peak_open_set"] == 1


def test_graph_exhaustion_evidence(board, task):
    board["keepouts"][0]["rect"] = [4500, 0, 6500, 8000]
    with pytest.raises(EdaError, match="not a proof of unroutability") as exc:
        propose(board, task)
    assert exc.value.code == "NO_PATH_IN_SEARCH_GRAPH"
    d = exc.value.details
    assert d["budget_status"] == "graph_exhausted" and d["cheapest_frontier"] is None
    assert dict(d["blockers"])["KEEP1"] > 0
    assert 0 < d["closest_reached_cost"] < 40000
    assert d["expanded_bounds"][2] < 4500


def test_corridor_budget_counts_negative_and_nonaligned_bounds(board, task):
    # Translate all relevant geometry through zero and authorize two route layers.
    for p in board["pads"] + board["outline"]["vertices"]:
        p["at"] = [x - 6000 for x in p["at"]]
    task.update(corridor=[-5499, -5499, 5499, 1499], route_layers=["Top", "Bottom"])
    with pytest.raises(EdaError) as exc:
        propose(board, task, max_corridor_cells=1)
    assert exc.value.details["corridor_cells"] == 2 * 43 * 27


def test_corridor_rejects_source_track_overhang(board, task):
    task["corridor"][0] = board["pads"][0]["at"][0]
    with pytest.raises(EdaError) as exc:
        propose(board, task)
    assert exc.value.code == "NO_PATH_IN_SEARCH_GRAPH"
    assert dict(exc.value.details["blockers"]) == {"corridor": 8}


def test_existing_same_net_overlap_is_a_blocked_transition(board, task):
    board["tracks"].append(
        dict(
            id="fixed",
            net=task["net"],
            layer="Top",
            a=[1000, 4000],
            b=[2000, 4000],
            width=task["width"],
            locked=True,
        )
    )
    board["keepouts"].clear()
    patch = propose(board, task)
    inspect_patch(board, patch)
    assert patch["evidence"]["search_cost"] > 40000


@pytest.mark.parametrize("bad", [-1, 0.5, True])
def test_graph_weight_and_task_cost_contract(board, task, bad):
    with pytest.raises(EdaError):
        dijkstra({"a": {"b": 1}, "z": {"x": bad}}, "a", "b")
    with pytest.raises(EdaError):
        propose(board, {**task, "bend_cost": bad})


def test_large_integer_graph_ties_and_prim_order():
    n = 2**54
    graph = {"a": {"b": n + 1, "c": n}, "c": {"d": 0}, "b": {"d": 0}}
    assert yen_k_paths(graph, "a", "d") == [(n, ["a", "c", "d"]), (n + 1, ["a", "b", "d"])]
    tree = prim_topology({"a": [0, 0], "b": [n, 1], "c": [n, 0]})
    assert tree[0]["target"] == "c" and tree[0]["weight_squared"] == n * n
