from fractions import Fraction
import random

from eda_ai_agent.geometry import Solid, board_contains, collisions, face_on, near, rectangle_solid, stroke
from eda_ai_agent.support import kernel_board


def test_pad_inscribed_in_board_cutout(board, task):
    cutout = [(2500, 2000), (3000, 2500), (2500, 3000), (2000, 2500), (2500, 2000)]
    board["outline"]["cutouts"] = [[dict(kind="line", at=list(p)) for p in cutout]]
    edge = next(r for r in board["constraints"]["rules"] if r["kind"] == "edge_clearance")
    edge["values"]["clearance"] = 0
    board["pads"][0].update(shape="rect", at=[2500, 2500], size_x=500, size_y=500)
    work = kernel_board(board, task)
    pad = work["pads"][0]
    assert not board_contains(work, face_on(pad, "Top").outer[0])
    assert any({pad["id"], "board_edge"} == set(row["objects"]) for row in collisions(work))


def test_zero_clearance_chord_split_at_hole_vertices():
    outer = rectangle_solid((-5, -5, 5, 5))
    diamond = ((-3, 0), (0, 3), (3, 0), (0, -3))
    land = Solid(outer.points, holes=(diamond,))
    assert near(land, stroke((-5, 0), (5, 0)))
    assert not near(land, stroke((-3, 0), (3, 0)))
    assert not near(land, Solid(diamond))
    assert near(land, Solid(diamond), contact=True)


def convex_reference(a, b):
    """Brute-force every edge normal and every vertex projection (convex separating axes).

    A separating or just-touching projection excludes strict overlap. A chord's
    projection on its own normal is a point, which must be inside the polygon's interval.
    """
    for vertices in (a, b):
        for i, (x, y) in enumerate(vertices):
            u, v = vertices[i - 1]
            nx, ny = v - y, x - u
            left, right = ([nx * p + ny * q for p, q in shape] for shape in (a, b))
            if max(left) <= min(right) or max(right) <= min(left):
                return False
    return True


def convex_polygon(rng):
    # Distinct samples on a strictly convex parabola, closed by the extreme chord.
    # Shear and translate to give the faces different orientations and extents.
    slope = rng.randrange(-3, 4)
    x, y = rng.randrange(-6, 7), rng.randrange(-20, 21)
    ts = sorted(rng.sample(range(-8, 9), rng.randrange(3, 10)))
    return tuple((x + t + slope * t * t, y + t * t) for t in ts)


def test_random_zero_clearance_against_brute_force_convex_overlap():
    rng = random.Random(80801)
    for _ in range(100):
        hull = convex_polygon(rng)
        mid = tuple(tuple(Fraction(p + q, 2) for p, q in zip(hull[i - 1], v)) for i, v in enumerate(hull))
        shift = max(x for x, _ in hull) - min(x for x, _ in hull)
        for points in (
            convex_polygon(rng),
            hull,
            mid,
            tuple(rng.sample(mid, 2)),
            hull[:2],
            tuple((x + shift, y) for x, y in hull),
        ):
            a, b = Solid(hull), Solid(points[::-1])
            expected = convex_reference(hull, points)
            assert near(a, b, 0) == expected, (a, b)
            assert near(b, a, 0) == expected, (b, a)
