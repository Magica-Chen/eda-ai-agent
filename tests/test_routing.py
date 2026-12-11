from eda_ai_agent.support import kernel_board
import copy
import math
import pytest
from eda_ai_agent.errors import EdaError
from eda_ai_agent.geometry import segment_distance, segment_rectangle, check_capsule, connected_pad_pairs
from eda_ai_agent.algorithms import dijkstra, yen_k_paths, prim_topology
from eda_ai_agent.routing import propose
from eda_ai_agent.service import inspect_patch
from eda_ai_agent.model import validate_board


def test_finite_width_collision(board):
    # Centerline is outside the keepout; the real copper edge is too close.
    assert "KEEP1" in check_capsule(kernel_board(board), (4200, 1000), (4200, 7000), 150, "SIGNAL", "Top")

@pytest.mark.parametrize("a,b,c,d,expected", [
    ((0,0),(2,2),(0,2),(2,0),0),
    ((0,0),(1,0),(2,0),(3,0),1),
    ((0,0),(1,0),(1,0),(2,0),0),
    ((0,0),(0,0),(1,0),(2,0),1),
])
def test_segment_distances(a,b,c,d,expected):
    assert segment_distance(a,b,c,d) == pytest.approx(expected)


def test_rectangle_crossing():
    assert segment_rectangle((-1,1),(3,1),[0,0,2,2]) == 0


def test_a_star_and_dijkstra_agree(board, task):
    a = propose(board, task, "astar")
    d = propose(board, task, "dijkstra")
    assert a["evidence"]["search_cost"] == pytest.approx(d["evidence"]["search_cost"])
    assert a["evidence"]["expansions"] <= d["evidence"]["expansions"]
    length = a["evidence"]["length"]
    assert length["axial"] + math.sqrt(2) * length["diagonal"] > 10000
    after, report = inspect_patch(board, a)
    assert ("J1.1", "U1.1") in connected_pad_pairs(kernel_board(after))
    assert any(c["name"] == "native_drc" and c["status"] == "NOT_RUN" for c in report["checks"])


def test_search_budget(board, task):
    with pytest.raises(EdaError, match="Local search stopped") as e:
        propose(board, task, max_expansions=1)
    assert e.value.code == "SEARCH_BUDGET_EXHAUSTED"


def test_off_grid_access_starts_at_the_actual_center(board,task):
    board["pads"][0]["at"][0]+=1
    candidate=propose(board,task)
    assert candidate["add_tracks"][0]["a"]==board["pads"][0]["at"]
    assert candidate["add_tracks"][0]["id"] in candidate["evidence"]["access_tracks"]
    inspect_patch(board,candidate)


def test_no_path_is_not_physical_impossibility(board, task):
    board["keepouts"][0]["rect"] = [4500, 0, 6500, 8000]
    with pytest.raises(EdaError) as e: propose(board, task)
    assert e.value.code == "NO_PATH_IN_SEARCH_GRAPH"


def test_through_vias_route_when_top_blocked(board, task):
    board["keepouts"][0]["rect"] = [4500,0,6500,8000]
    board["keepouts"][0]["layers"] = ["Top"]
    task.update(route_layers=["Top", "Bottom"], via_spans=[["Top","Bottom"]], max_vias=2, via_diameter=600, via_drill=300)
    p = propose(board, task)
    assert len(p["add_vias"]) == 2
    inspect_patch(board, p)


def test_protected_copper_not_deleted_in_search(board, task):
    board["tracks"] = [{"id":"fixed", "net":"SIGNAL", "layer":"Top", "a":[1000,4000], "b":[1500,4000], "width":250, "locked":True}]
    task["allow_delete_ids"] = ["fixed"]
    with pytest.raises(EdaError) as e: propose(board, task)
    assert e.value.code == "PROTECTED_OBJECT"


@pytest.mark.parametrize("constraint", [["diff_pair"], ["length_matching"], ["return_path"]])
def test_unsupported_signal_intent_refused(board, task, constraint, tmp_path):
    from eda_ai_agent.service import Service
    board["constraints"]["rules"].append({**board["constraints"]["rules"][0], "name":"electrical",
                                         "kind":constraint[0], "values":{}, "nets":["SIGNAL"]})
    svc = Service(tmp_path)
    svc.init(board)
    with pytest.raises(EdaError) as e: svc.propose(task)
    assert e.value.code == "UNSUPPORTED_CONSTRAINT"


def test_unknown_geometry_not_silently_discarded(board):
    board["unmodeled_obstacles"] = []
    with pytest.raises(EdaError) as e: validate_board(board)
    assert e.value.code == "UNSUPPORTED_MODEL_FIELD"


def test_noninteger_unit_refused(board):
    board["pads"][0]["at"][0] = 1000.5
    with pytest.raises(EdaError): validate_board(board)


def test_graph_algorithms():
    graph = {"a":{"b":1,"c":3},"b":{"c":1,"d":4},"c":{"d":1},"d":{}}
    assert dijkstra(graph,"a","d") == (3,["a","b","c","d"])
    paths = yen_k_paths(graph,"a","d",4)
    assert [cost for cost,_ in paths] == [3,4,5]
    assert len({tuple(p) for _,p in paths}) == len(paths)
    assert all(len(p)==len(set(p)) for _,p in paths)
    tree = prim_topology({"a":[0,0],"b":[1,0],"c":[2,0]})
    assert len(tree)==2 and sum(e["distance_um"] for e in tree)==2


def test_negative_graph_edge_refused():
    with pytest.raises(EdaError): dijkstra({"a":{"b":-1}},"a","b")
