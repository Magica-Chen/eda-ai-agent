from fractions import Fraction
import math
import random

import pytest

from eda_ai_agent.geometry import (
    check_capsule,
    half,
    point_segment_squared,
    segment_distance_squared,
    segment_rectangle_squared,
    touches,
)


def samples(a, b, n):
    # Coordinates multiplied by n keep the reference grid and all sampled minima exact.
    return [(n * a[0] + i * (b[0] - a[0]), n * a[1] + i * (b[1] - a[1])) for i in range(n + 1)]


def test_random_predicates_against_sampled_shapes():
    rng = random.Random(170701)
    n = 192
    for _ in range(100):
        a, b, c, d = [tuple(rng.randint(-16, 16) for _ in range(2)) for _ in range(4)]
        ab, cd = samples(a, b, n), samples(c, d, n)
        # A continuous closest point is at most half a sample interval from a sample.
        err_ab, err_cd = math.dist(a, b) / (2 * n), math.dist(c, d) / (2 * n)
        seg = min((x - u) ** 2 + (y - v) ** 2 for x, y in ab for u, v in cd)
        point = min((x - n * c[0]) ** 2 + (y - n * c[1]) ** 2 for x, y in ab)
        x0, x1 = sorted((c[0], d[0]))
        y0, y1 = sorted((c[1], d[1]))
        rect = min(max(n * x0 - x, 0, x - n * x1) ** 2 + max(n * y0 - y, 0, y - n * y1) ** 2 for x, y in ab)
        for sampled, exact, error in (
            (point, point_segment_squared(c, a, b), err_ab),
            (seg, segment_distance_squared(a, b, c, d), err_ab + err_cd),
            (rect, segment_rectangle_squared(a, b, (x0, y0, x1, y1)), err_ab),
        ):
            assert exact * n * n <= sampled
            assert math.sqrt(sampled) / n <= math.sqrt(exact) + error + 1e-13
        ra, rb = half(rng.randrange(1, 10)), half(rng.randrange(1, 10))
        if math.sqrt(seg) / n > ra + rb + err_ab + err_cd:
            assert not touches(a, b, ra, c, d, rb)
        if seg <= ((ra + rb) * n) ** 2:
            assert touches(a, b, ra, c, d, rb)


@pytest.mark.parametrize("kind", ["track", "via", "pad", "keepout"])
def test_clearance_at_boundary_and_one_unit_inside(kind):
    base = 2**58
    a, b = (base, 2), (base + 100, 2)
    board = dict(
        outline=[base - 200, -200, base + 200, 200],
        rules={"edge_clearance": 0, "clearance": 3},
        tracks=[],
        vias=[],
        pads=[],
        keepouts=[],
    )
    for inset in (0, 1):
        at = (base + 10, 9 - inset)
        if kind == "keepout":
            # The candidate has integral radius here so the rectangle edge is an integer.
            board["keepouts"] = [dict(id="B", rect=[at[0], 7 - inset, at[0] + 10, 10], layers=["L"])]
            radius = 2
        elif kind == "track":
            board["tracks"] = [dict(id="B", a=at, b=(base + 70, at[1]), width=5, net="B", layer="L")]
            radius = half(3)
        else:
            board[kind + "s"] = [dict(id="B", at=at, radius=half(5), net="B", layers=["L"])]
            radius = half(3)
        assert check_capsule(board, a, b, radius, "A", "L") == (["B"] if inset else [])


def test_sub_epsilon_gap_and_exact_contact():
    n = 10**9
    assert point_segment_squared((0, 2), (0, 1), (n, 2)) == Fraction(n * n, n * n + 1)
    # A physical gap much smaller than 1e-7 is still a disconnected pair.
    assert not touches((0, 0), (n, 1), half(1), (n - 1, 2), (n - 1, 2), half(1))
    assert touches((0, 0), (n, 0), half(1), (n, 1), (n, 1), half(1))


def test_half_unit_board_edge_at_large_coordinate():
    x = 2**58
    board = dict(
        outline=[x, 0, x + 40, 40],
        rules={"edge_clearance": 2, "clearance": 0},
        pads=[],
        tracks=[],
        vias=[],
        keepouts=[],
    )
    for offset, expected in [(3, ["board_edge"]), (4, [])]:
        assert check_capsule(board, (x + offset, 10), (x + offset, 30), half(3), "A", "L") == expected


def test_diagonal_capsules_tangent_on_interior_projection():
    # A 3-4-5 normal places the centre five units from the interior of the line.
    a, b, c = (-4, 3), (4, -3), (3, 4)
    assert segment_distance_squared(a, b, c, c) == 25
    assert touches(a, b, half(3), c, c, half(7))
