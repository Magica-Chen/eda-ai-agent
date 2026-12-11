from fractions import Fraction
from itertools import combinations_with_replacement
import math
import random
from time import perf_counter

import pytest

from eda_ai_agent.errors import EdaError
from eda_ai_agent.geometry import (
    SpatialIndex,
    check_capsule,
    collisions,
    copper_components,
    near,
    stroke,
)
from eda_ai_agent.routing import propose
from eda_ai_agent.service import inspect_patch
from eda_ai_agent.shapes import arc_face, contour_face, pad_face
from eda_ai_agent.support import kernel_board


def loop(points):
    return [dict(kind="line", at=list(p)) for p in [*points, points[0]]]


def face(kind, x):
    if kind == "arc":
        return arc_face(dict(center=[x, 0], radius=8, width=4, start_angle=0, end_angle=360))
    if kind == "track":
        return (stroke((x, -5), (x, 5), 10),)
    if kind == "region":
        return contour_face(
            dict(
                outer=loop([(x - 10, -7), (x + 10, -7), (x + 10, 7), (x - 10, 7)]),
                holes=[loop([(x - 1, -1), (x + 1, -1), (x, 1)])],
            )
        )
    # Each fixture reaches x ± 10 and contains the extremal point at y=0.
    return pad_face([x, 0], 0, dict(shape=kind, size_x=20, size_y=20, corner_percent=40))


KINDS = ["round", "rect", "roundrect", "octagon", "region", "arc", "track"]


@pytest.mark.parametrize("a,b", list(combinations_with_replacement(KINDS, 2)))
def test_shape_pair_clearance_boundary(a, b):
    def solids(k, x):
        f = face(k, x)
        return f if isinstance(f, tuple) else f.outer

    for x, blocked in ((24, False), (23, True)):
        assert any(near(s, t, 4) for s in solids(a, 0) for t in solids(b, x)) == blocked


@pytest.mark.parametrize("angle", [30, 45, 90, 183.7])
def test_rotated_land_encloses_dense_independent_boundary(angle):
    rad = math.radians(angle)
    for shape in ("rect", "octagon", "roundrect", "round"):
        f = pad_face(
            (7, -11), angle, dict(shape=shape, size_x=53, size_y=21, corner_percent=27, offset=[3, 9])
        )
        # Parametric support points of the true local shape, transformed separately.
        for i in range(360):
            x, y = math.cos(math.radians(i)), math.sin(math.radians(i))
            r = {"rect": 0, "round": 10.5, "roundrect": 10.5 * 0.27, "octagon": 0}[shape]
            px = math.copysign(26.5 - r, x) + r * x
            py = math.copysign(10.5 - r, y) + r * y
            if shape == "octagon":
                if abs(x) > abs(y):
                    py -= math.copysign(5.25, y)
                else:
                    px -= math.copysign(5.25, x)
            px += 3
            py += 9
            p = (
                Fraction(7 + px * math.cos(rad) - py * math.sin(rad)),
                Fraction(-11 + px * math.sin(rad) + py * math.cos(rad)),
            )
            # 1e-12 test-probe radius bounds floating error in this independent reference.
            assert near(stroke(p, p, Fraction(1, 10**12)), f.outer[0], contact=True)


def test_arc_envelope_contains_true_stroke():
    a = dict(center=[-100, 17], radius=123, width=9, start_angle=318.7, end_angle=86.4)
    f = arc_face(a)
    for i in range(201):
        t = math.radians(318.7 + 127.7 * i / 200)
        for radius in (118.5, 127.5):
            p = (Fraction(-100 + radius * math.cos(t)), Fraction(17 + radius * math.sin(t)))
            assert any(near(stroke(p, p, Fraction(1, 10**12)), s, contact=True) for s in f.outer)


def test_region_hole_and_custom_contour(board, task):
    outer = loop([(3000, 2000), (9000, 2000), (9000, 7000), (3000, 7000)])
    hole = loop([(4000, 3000), (8000, 3000), (8000, 6000), (4000, 6000)])
    figure = dict(outer=outer, holes=[hole])
    board["keepouts"].clear()
    board["regions"] = [dict(id="pour-child", kind="copper", layer="Top", net="OTHER", contours=figure)]
    board["pads"][0].update(
        shape="custom",
        contour=dict(outer=loop([(800, 3900), (1300, 3900), (1200, 4200), (800, 4100)]), holes=[]),
    )
    work = kernel_board(board, task)
    for x, hit in ((4300, False), (4299, True)):
        assert ("pour-child" in check_capsule(work, (x, 3500), (x, 5000), 100, "SIGNAL", "Top")) == hit
    patch = propose(board, task)
    inspect_patch(board, patch)
    board["pads"][0].pop("contour")
    with pytest.raises(EdaError, match="supported subset"):
        propose(board, task)


def test_arced_outline_and_polygon_cutout(board, task):
    # A straight sided board with a rounded upper right corner, in both traversals.
    vertices = loop([(0, 0), (12000, 0), (12000, 6000), (10000, 8000), (0, 8000)])
    vertices[3].update(kind="arc", center=[10000, 6000], radius=2000, start_angle=0, end_angle=90)
    board["outline"].update(vertices=vertices, cutouts=[loop([(5200, 3700), (5800, 3700), (5500, 4350)])])
    board["keepouts"].clear()
    work = kernel_board(board, task)
    assert "board_edge" in check_capsule(work, (5500, 3900), (5600, 3900), 25, "SIGNAL", "Top")
    assert "board_edge" in check_capsule(work, (11600, 7600), (11550, 7650), 50, "SIGNAL", "Top")
    assert "board_edge" not in check_capsule(work, (9000, 7000), (9500, 7000), 50, "SIGNAL", "Top")
    inspect_patch(board, propose(board, task))


def test_slot_and_layer_land_offset(board, task):
    pad = board["pads"][0]
    pad.update(
        rotation=90,
        layers=["Top", "Bottom"],
        plated=True,
        hole=dict(shape="slot", size=60, width=101),
        stack=[
            dict(layer="Top", shape="rect", size_x=601, size_y=501, offset=[0, 55]),
            dict(layer="Bottom", shape="round", size_x=550, size_y=550, removed=True),
        ],
    )
    work = kernel_board(board, task)
    assert pad["id"] in check_capsule(work, (1000, 4000), (1000, 4010), 25, pad["net"], "Bottom")
    assert pad["id"] not in check_capsule(work, (1000, 4500), (1100, 4500), 25, "OTHER", "Bottom")
    with pytest.raises(EdaError, match="Entry"):
        propose(board, task)
    task["pad_entries"] = {"source": [850, 4000]}
    inspect_patch(board, propose(board, task))


def test_offgrid_rotated_terminal_both_ends(board, task):
    for pad, angle, dxy in zip(board["pads"], [30, 45], [(13, 7), (-11, 3)]):
        pad.update(
            shape="rect", size_x=901, size_y=251, rotation=angle, at=[v + d for v, d in zip(pad["at"], dxy)]
        )
    # Entry along the long axis of the 45-degree land, beyond its inscribed disk.
    task["pad_entries"] = {"target": [board["pads"][1]["at"][0] + 177, board["pads"][1]["at"][1] + 177]}
    for algo in ["astar", "dijkstra"]:
        p = propose(board, task, algo)
        inspect_patch(board, p)
        assert p["add_tracks"][0]["a"] == board["pads"][0]["at"]
        assert p["add_tracks"][-1]["b"] == task["pad_entries"]["target"]
        assert len(p["evidence"]["access_tracks"]) == 2
        if algo == "astar":
            cost = p["evidence"]["search_cost"]
        else:
            assert p["evidence"]["search_cost"] == cost


def test_blind_spans_and_hole_clearance(board, task):
    board["layers"][1]["order"] = 2
    board["layers"].append(dict(id="Mid", name="Mid", order=1, kind="signal"))
    board["keepouts"].clear()
    board["pads"][1]["layers"] = ["Mid"]
    task.update(
        route_layers=["Top", "Mid"], via_spans=[["Top", "Mid"]], max_vias=1, via_diameter=301, via_drill=151
    )
    p = propose(board, task)
    assert p["add_vias"][0]["span"] == ["Top", "Mid"]
    inspect_patch(board, p)
    via = dict(p["add_vias"][0], at=[5000, 4000])
    board["vias"] = [via, {**via, "id": "v2", "at": [5301, 4000]}]
    board["constraints"]["rules"].append(
        dict(
            board["constraints"]["rules"][0], name="Drills", kind="hole_clearance", values={"clearance": 150}
        )
    )
    work = kernel_board(board, task)
    assert not check_capsule(work, (5000, 4000), (5000, 4000), 100, "GND", "Bottom")
    assert not collisions(work)
    board["vias"][1]["at"][0] -= 1
    assert collisions(kernel_board(board, task))


def test_index_matches_brute_force_with_large_and_negative_boxes(board, task):
    rng = random.Random(808)
    for k in range(80):
        x, y = (rng.randrange(-3000, 13000) for _ in range(2))
        board["fills"].append(
            dict(
                id=f"F{k}",
                net="GND",
                rect=[x, y, x + 181, y + 125],
                rotation=rng.choice([0, 30, 45, 90]),
                layer=rng.choice(["Top", "Bottom"]),
            )
        )
    board["tracks"].append(
        dict(id="huge", net="OTHER", layer="Bottom", a=[-100000, -100000], b=[300000, 300000], width=39)
    )
    work = kernel_board(board)
    idx = SpatialIndex(work, 100)
    for _ in range(240):
        p = tuple(rng.randrange(-1000, 12500) for _ in range(2))
        q = tuple(v + rng.randrange(-500, 500) for v in p)
        args = (work, p, q, 137, "SIGNAL", rng.choice(work["layers"]))
        assert check_capsule(*args, index=idx) == check_capsule(*args)


@pytest.mark.parametrize("detour", [False, True])
def test_2000_obstacles_50mm(board, task, detour):
    for vertex in board["outline"]["vertices"]:
        x, y = vertex["at"]
        vertex["at"] = [x * 5, y * 3]
    task.update(corridor=[0, 0, 60000, 24000], grid=500)
    board["pads"][0]["at"] = [5000, 12000]
    board["pads"][1]["at"] = [55000, 12000]
    board["keepouts"].clear()
    for i in range(2000):
        x, y = 1250 + (i % 100) * 550, 1250 + (i // 100) * 1000
        if y > 11000:
            y += 2000
        board["tracks"].append(
            dict(id=f"obs{i}", a=[x, y], b=[x + 75, y + 100], width=30, net="GND", layer="Top")
        )
    if detour:
        board["tracks"][0].update(a=[30000, 11500], b=[30000, 12500])
    start = perf_counter()
    candidate = propose(board, task)
    assert (candidate["evidence"]["length"]["diagonal"] > 0) == detour
    inspect_patch(board, candidate)
    assert perf_counter() - start < 15


def test_random_rotated_rectangle_vs_independent_sampled_segment():
    rng = random.Random(8801)
    for _ in range(180):
        w, h = rng.randint(3, 40), rng.randint(3, 40)
        angle = rng.choice([30, 45, 90, 117.75])
        a, b = [tuple(rng.randrange(-40, 41) for _ in range(2)) for _ in range(2)]
        shape = pad_face((0, 0), angle, dict(shape="rect", size_x=w, size_y=h)).outer[0]
        reach = rng.randint(1, 7)
        observed = near(stroke(a, b, reach), shape)
        c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        # Sample 513 points in the rectangle's own frame. Distance to a set
        # is 1-Lipschitz, so the nearest sample is within half an interval.
        distances = []
        for i in range(513):
            x, y = (p + (q - p) * i / 512 for p, q in zip(a, b))
            dx = max(0, abs(x * c + y * s) - w / 2)
            dy = max(0, abs(y * c - x * s) - h / 2)
            distances.append(math.hypot(dx, dy))
        sample = min(distances)
        if sample < reach - 1e-7:
            assert observed
        if sample > reach + math.dist(a, b) / 1024 + 1e-6:
            assert not observed


def test_two_new_bores_respect_spacing_on_overlapping_spans(board, task):
    board["layers"][1]["order"] = 2
    board["layers"].append(dict(id="Mid", name="Mid", order=1, kind="signal"))
    board["pads"][1]["layers"] = ["Bottom"]
    board["keepouts"].clear()
    task.update(
        grid=1000,
        route_layers=["Top", "Mid", "Bottom"],
        max_vias=2,
        via_spans=[["Top", "Mid"], ["Mid", "Bottom"]],
        via_drill=200,
        via_diameter=400,
    )
    board["constraints"]["rules"].append(
        dict(
            board["constraints"]["rules"][0],
            name="Hole spacing",
            kind="hole_clearance",
            values={"clearance": 2800},
        )
    )
    for algo in ("astar", "dijkstra"):
        p = propose(board, task, algo)
        inspect_patch(board, p)
        a, b = p["add_vias"]
        assert math.dist(a["at"], b["at"]) >= 3000


def test_blocked_nearest_grid_node_uses_another_checked_entry(board, task):
    board["pads"][0]["at"] = [1111, 3991]
    task["corridor"][0] = 970
    p = propose(board, task)
    entry = p["add_tracks"][0]
    assert entry["a"] == [1111, 3991] and entry["b"] != [1000, 4000]
    assert entry["b"][0] >= 1250
    inspect_patch(board, p)


def test_arced_cutout_clearance_at_tangent_and_one_unit_inside(board, task):
    # A semicircular cutout with a west-facing diameter. Its east tangent is x=6500.
    cut = loop([(5500, 3000), (5500, 5000)])
    cut[1].update(kind="arc", center=[5500, 4000], radius=1000, start_angle=270, end_angle=90)
    board["outline"]["cutouts"] = [cut]
    work = kernel_board(board, task)
    for x, blocked in ((6850, False), (6849, True)):
        assert (
            "board_edge" in check_capsule(work, (x, 4000), (x + 10, 4000), 100, "SIGNAL", "Top")
        ) == blocked


def test_offcentre_round_drilled_pad_and_integer_edge_witness(board, task):
    p = board["pads"][0]
    p.update(
        hole=dict(shape="round", size=61),
        plated=True,
        rotation=90,
        stack=[dict(layer="Top", shape="round", offset=[0, 20], size_x=600, size_y=600)],
    )
    task["pad_entries"] = {"source": [820, 4000]}
    inspect_patch(board, propose(board, task))


@pytest.mark.parametrize("algorithm", ["astar", "dijkstra"])
def test_offgrid_access_cannot_double_back(board, task, algorithm):
    board["keepouts"].clear()
    task.update(grid=1000, corridor=[600, 1600, 3400, 4400])
    for pad, x in zip(board["pads"], (1050, 1450)):
        pad.update(at=[x, 3000], size_x=100, size_y=100)
    candidate = propose(board, task, algorithm)
    inspect_patch(board, candidate)


def test_offgrid_tied_exits_agree_between_algorithms(board, task):
    task.update(grid=1000, bend_cost=439)
    board["pads"][0]["at"] = [2000, 1000]
    board["pads"][1]["at"] = [3250, 3500]
    board["keepouts"][0]["rect"] = [2950, 1950, 3050, 2050]
    candidates = [propose(board, task, algo) for algo in ("astar", "dijkstra")]
    for candidate in candidates:
        inspect_patch(board, candidate)
        assert candidate["evidence"]["search_cost"] == 3896
    astar, dijkstra = ([(t["a"], t["b"], t["layer"]) for t in c["add_tracks"]] for c in candidates)
    assert astar == dijkstra


@pytest.fixture
def arc_and_stub(board):
    board["pads"].clear()
    board["arcs"] = [
        dict(
            id="b_arc",
            net="GND",
            layer="Top",
            center=[0, 0],
            radius=100,
            width=2,
            start_angle=0,
            end_angle=90,
        )
    ]
    board["tracks"] = [dict(id="a_stub", net="GND", layer="Top", a=[100, 24], b=[110, 24], width=2)]
    return board


@pytest.mark.parametrize("bridge_id", ["0_bridge", "z_bridge", None])
def test_approximate_contact_resolved_by_proven_bridge(arc_and_stub, bridge_id):
    board = arc_and_stub
    stub = board["tracks"][0]
    if bridge_id:
        board["tracks"].append(dict(stub, id=bridge_id, a=[100, 0], b=[100, 24]))
    work = kernel_board(board)
    if bridge_id:
        components = copper_components(work)
        assert components["a_stub"] == components["b_arc"] == components[bridge_id]
    else:
        with pytest.raises(EdaError, match="approximation band"):
            copper_components(work)


@pytest.mark.parametrize("first_layer", ["Top", "Bottom"])
def test_approximate_contact_resolved_on_another_layer(arc_and_stub, first_layer):
    board = arc_and_stub
    stub = board["tracks"][0]
    bottom = dict(stub, id="bridge", layer="Bottom", a=[100, 0], b=[110, 24])
    board["tracks"] = [stub, bottom] if first_layer == "Top" else [bottom, stub]
    board["vias"] = [
        dict(id=ident, net="GND", span=["Top", "Bottom"], at=at, diameter=8, drill=2)
        for ident, at in (("v_arc", [100, -4]), ("v_stub", [114, 24]))
    ]
    work = kernel_board(board)
    assert next(iter(SpatialIndex(work).rows)) == first_layer
    assert len(set(copper_components(work).values())) == 1


def test_offgrid_access_can_reverse_across_via(board, task):
    # Only one grid point fits the corridor. Both pads approach it from the east.
    board["keepouts"].clear()
    for pad, x, layer in zip(board["pads"], (1050, 1450), ("Top", "Bottom")):
        pad.update(at=[x, 3000], size_x=100, size_y=100, layers=[layer])
    task.update(
        grid=1000,
        corridor=[600, 2600, 1800, 3400],
        route_layers=["Top", "Bottom"],
        via_spans=[["Top", "Bottom"]],
        max_vias=1,
        via_diameter=300,
        via_drill=150,
    )
    candidate = propose(board, task)
    assert [t["layer"] for t in candidate["add_tracks"]] == ["Top", "Bottom"]
    assert [v["at"] for v in candidate["add_vias"]] == [[1000, 3000]]
    inspect_patch(board, candidate)
