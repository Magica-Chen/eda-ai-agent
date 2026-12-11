"""Persisted connection plans, spatial reservations and bounded attempt history."""

from copy import deepcopy
from fractions import Fraction
from graphlib import TopologicalSorter

from .algorithms import prim_topology
from .contracts import structure
from .errors import EdaError, require
from .geometry import Face, Solid, face_on, inside, near, occupied_layers, rectangle_solid
from .model import find_pad, rectangle, stack_order, unique
from .shapes import simple_rings
from .storage import digest

FINISHED = {"verified", "skipped"}


def by_id(rows, identity):
    for row in rows:
        if row["id"] == identity:
            return row
    raise EdaError("NOT_FOUND", "Unknown plan resource", id=identity)


def plan_for(state, identity):
    require(identity in state.get("plans", {}), "NOT_FOUND", "Unknown plan", plan_id=identity)
    return validate_plan(state["board"], state["plans"][identity])


def connection_spec(c):
    return {k: c[k] for k in ("id", "net", "source", "target")}


def validate_plan(board, plan):
    structure("plan.v1", plan)
    require(
        plan["board_id"] == board["board_id"] and plan["units"] == board["units"],
        "WRONG_BOARD",
        "Plan identity or units differ from the board",
    )
    connections = plan["connections"]
    ids = [c["id"] for c in connections]
    unique(ids, "connection")
    require(sorted(ids) == sorted(plan["order"]), "INVALID_SCHEMA", "Order must cover each connection once")
    pairs = set()
    for c in connections:
        a, b = (find_pad(board, c[k]) for k in ("source", "target"))
        pair = tuple(sorted((a["id"], b["id"])))
        require(a != b and c["net"] == a["net"] == b["net"], "NET_MISMATCH", "Invalid plan endpoints")
        require(pair not in pairs, "INVALID_SCHEMA", "Repeated connection endpoints")
        pairs.add(pair)
    for field in ("authorizations", "reservations"):
        unique((r["id"] for r in plan[field]), field)
    require(
        all(
            r["owner"] in ids and r["id"] not in plan["released_reservation_ids"]
            for r in plan["reservations"]
        )
        and all(g["connection_id"] in ids for g in plan["authorizations"])
        and all(a in ids and b in ids for a, b in plan["ripped_by"]),
        "INVALID_SCHEMA",
        "Plan resource has an unknown owner or retired ID",
    )
    require(
        all(len(c["attempts"]) <= plan["budgets"]["max_attempts_per_connection"] for c in connections)
        and sum(len(c["attempts"]) for c in connections) <= plan["budgets"]["max_total_attempts"],
        "INVALID_SCHEMA",
        "Plan attempt counts exceed budgets",
    )
    return plan


def create(state, spec):
    structure("plan-create.v1", {"plan": spec})
    board = state["board"]
    plans = state.setdefault("plans", {})
    old = plans.get(spec["id"])
    if old:
        original = {
            **{k: old[k] for k in spec},
            "connections": [connection_spec(c) for c in old["connections"]],
        }
        require(original == spec, "IDEMPOTENCY_CONFLICT", "Plan ID already used")
        return old
    require(spec["base_fingerprint"] == digest(board), "STALE_SNAPSHOT", "Plan needs the current board")
    plan = dict(
        deepcopy(spec),
        schema="eda-ai-agent.plan.v1",
        reservations=[],
        authorizations=[],
        ripped_by=[],
        topology_suggestions=[],
        released_reservation_ids=[],
    )
    for c in plan["connections"]:
        c.update(status="pending", attempts=[], proposal_ids=[], receipt_ids=[])
    validate_plan(board, plan)
    for net in sorted({c["net"] for c in plan["connections"]}):
        pads = {c[k] for c in plan["connections"] if c["net"] == net for k in ("source", "target")}
        if len(pads) > 2:
            edges = prim_topology({p: find_pad(board, p)["at"] for p in pads})
            plan["topology_suggestions"].append(
                dict(
                    net=net,
                    label="non-electrical Prim suggestion",
                    edges=[{k: e[k] for k in ("source", "target", "weight_squared")} for e in edges],
                )
            )
    plans[plan["id"]] = plan
    return plan


def same_connection(c, task):
    return c["net"] == task["net"] and {c["source"], c["target"]} == {task["source"], task["target"]}


def choose(state, task, plan_id=None, connection_id=None):
    if plan_id is not None or connection_id is not None:
        plan = plan_for(state, plan_id)
        c = by_id(plan["connections"], connection_id)
        require(same_connection(c, task), "OUT_OF_SCOPE", "Task differs from the plan connection")
        return plan, c
    matches = [
        (plan, c)
        for plan in state.get("plans", {}).values()
        for c in plan["connections"]
        if same_connection(c, task)
    ]
    require(len(matches) <= 1, "OUT_OF_SCOPE", "Select the plan and connection explicitly")
    return matches[0] if matches else (None, None)


def reservation_solid(r):
    if "rect" in r:
        rectangle(r["rect"])
        return rectangle_solid(r["rect"])
    points = tuple(map(tuple, r["polygon"]))
    simple_rings(points, ())
    return Solid(points)


def active_reservations(plan):
    live = {c["id"] for c in plan["connections"] if c["status"] not in FINISHED}
    return [r for r in plan["reservations"] if r["owner"] in live]


def insert(rows, resource):
    old = next((r for r in rows if r["id"] == resource["id"]), None)
    if old is not None:
        require(old == resource, "IDEMPOTENCY_CONFLICT", "Resource ID already used", id=old["id"])
    else:
        require(len(rows) < 256, "BUDGET_EXCEEDED", "Plan resource capacity reached")
        rows.append(deepcopy(resource))


def release(board, plan, identity):
    if identity in plan["released_reservation_ids"]:
        return
    by_id(plan["reservations"], identity)
    plan["reservations"] = [r for r in plan["reservations"] if r["id"] != identity]
    plan["released_reservation_ids"].append(identity)


def reserve(board, plan, r):
    structure("plan-reserve.v1", dict(plan_id=plan["id"], reservation=r))
    require(r["id"] not in plan["released_reservation_ids"], "IDEMPOTENCY_CONFLICT", "Reservation ID retired")
    owner = by_id(plan["connections"], r["owner"])
    require(owner["status"] not in FINISHED, "OUT_OF_SCOPE", "Reservation owner already finished")
    require(set(r["layers"]) <= set(stack_order(board)), "INVALID_SCHEMA", "Unknown reservation layer")
    reservation_solid(r)
    insert(plan["reservations"], {**r, "expiry": "owner_verified_or_skipped"})


def authorize(board, plan, grant):
    structure("plan-authorize.v1", dict(plan_id=plan["id"], authorization=grant))
    by_id(plan["connections"], grant["connection_id"])
    require(
        grant["expires_on_fingerprint_change"] == digest(board), "STALE_SNAPSHOT", "Authorization expired"
    )
    rectangle(grant["region"])
    require(set(grant["layers"]) <= set(stack_order(board)), "INVALID_SCHEMA", "Unknown authorized layer")
    require(grant["object_ids"] or grant["nets"] or grant["reservation_ids"], "OUT_OF_SCOPE", "Empty grant")
    for identity in grant["reservation_ids"]:
        by_id(active_reservations(plan), identity)
    insert(plan["authorizations"], grant)


def grant_for(board, plan, c, identity):
    if identity is None:
        return None
    grant = by_id(plan["authorizations"], identity)
    require(
        grant["connection_id"] == c["id"]
        and c["status"] not in FINISHED
        and grant["expires_on_fingerprint_change"] == digest(board),
        "OUT_OF_SCOPE",
        "Authorization expired or belongs to another connection",
        authorization_id=identity,
    )
    return grant


def scope_task(board, task, grant):
    if grant:
        region = grant["region"]
        c = task["corridor"]
        layers = stack_order(board)
        needed = set(task["route_layers"])
        for a, b in task["via_spans"]:
            needed.update(layers[layers.index(a) : layers.index(b) + 1])
        require(
            inside(c[:2], region) and inside(c[2:], region) and needed <= set(grant["layers"]),
            "OUT_OF_SCOPE",
            "Task exceeds the authorized neighbourhood",
            needed_corridor=c,
            needed_layers=sorted(needed),
        )


def reservation_remainder(shape, region):
    """Closed pieces of a simple polygon outside the rectangular grant, in exact board units."""
    x0, y0, x1, y1 = region
    left, bottom, right, top = shape.box
    if x1 <= left or x0 >= right or y1 <= bottom or y0 >= top:
        return (shape,)
    if x0 <= left and right <= x1 and y0 <= bottom and top <= y1:
        return ()

    # Between consecutive cuts the polygon edges and both horizontal grant
    # boundaries keep their vertical order. Each inside interval is a trapezoid
    # (possibly triangular at an endpoint), even for disconnected concave slices.
    cuts = {x for x, _ in shape.points} | {max(x0, left), min(x1, right)}
    edges = []
    for a, b in shape.edges:
        if a[0] == b[0]:
            continue
        a, b = sorted((a, b))
        edges.append((a, b))
        for y in (y0, y1):
            if min(a[1], b[1]) < y < max(a[1], b[1]):
                x = a[0] + Fraction((b[0] - a[0]) * (y - a[1]), b[1] - a[1])
                if x0 < x < x1:
                    cuts.add(x)

    def height(edge, x):
        a, b = edge
        if a[1] == b[1]:
            return a[1]
        return a[1] + Fraction((b[1] - a[1]) * (x - a[0]), b[0] - a[0])

    pieces = []
    ordered = sorted(cuts)
    for left, right in zip(ordered, ordered[1:]):
        mid = Fraction(left + right, 2)
        active = sorted((e for e in edges if e[0][0] < mid < e[1][0]), key=lambda e: height(e, mid))
        for lower, upper in zip(active[::2], active[1::2]):
            lo = [height(lower, x) for x in (left, right)]
            hi = [height(upper, x) for x in (left, right)]
            intervals = [(lo, hi)]
            if x0 < mid < x1:
                intervals = [(lo, [min(y, y0) for y in hi]), ([max(y, y1) for y in lo], hi)]
            for (bottom_l, bottom_r), (top_l, top_r) in intervals:
                if bottom_l + bottom_r < top_l + top_r:
                    points = ((left, bottom_l), (right, bottom_r), (right, top_r), (left, top_l))
                    pieces.append(Solid(tuple(dict.fromkeys(points))))
    return tuple(pieces)


def obstacles(state, plan=None, c=None, grant=None):
    result = []
    for other in state.get("plans", {}).values():
        for r in active_reservations(other):
            if plan is other and c and r["owner"] == c["id"]:
                continue
            shape = reservation_solid(r)
            face = Face((shape,), (shape,))
            faces = dict.fromkeys(r["layers"], face)
            if plan is other and grant and r["id"] in grant["reservation_ids"]:
                parts = reservation_remainder(shape, grant["region"])
                remainder = Face(parts, parts) if parts else None
                for layer in set(r["layers"]).intersection(grant["layers"]):
                    if remainder:
                        faces[layer] = remainder
                    else:
                        del faces[layer]
            if not faces:
                continue
            result.append(
                dict(
                    id="reservation:" + digest([other["id"], r["id"]]),
                    reservation_id=r["id"],
                    plan_id=other["id"],
                    owner=r["owner"],
                    boundary=shape.points,
                    layers=sorted(faces),
                    restrictions=["copper"],
                    faces=faces,
                )
            )
    return result


def repair_reservations(state, plan, grant):
    def for_pair(a, b):
        owner = next((c for c in plan["connections"] if {a, b} == {c["source"], c["target"]}), None)
        # Grants belong to the repair. Each leg independently claims only its own reservation.
        return obstacles(state, plan, owner, grant)

    return for_pair


def inspect_reservations(modeled, changed, obstacles):
    for item in changed:
        for ob in obstacles:
            for layer in set(occupied_layers(item)).intersection(ob["layers"]):
                face = face_on(item, layer)
                parts = face.outer + ((face.drill,) if face.drill else ())
                if any(
                    near(s, region, modeled["rules"]["clearance"])
                    for s in parts
                    for region in ob["faces"][layer].outer
                ):
                    raise EdaError(
                        "RESERVATION_CONFLICT",
                        "Copper enters a reserved corridor",
                        reservation_ids=[ob["reservation_id"]],
                        plan_id=ob["plan_id"],
                        object_id=item["id"],
                        layer=layer,
                    )


def translate_failure(exc, obstacles):
    blocked = {k for k, _ in exc.details.get("blockers", [])}
    ids = sorted({o["reservation_id"] for o in obstacles if o["id"] in blocked})
    if ids and exc.code == "NO_PATH_IN_SEARCH_GRAPH":
        return EdaError(
            "RESERVATION_CONFLICT",
            "Reserved corridors blocked search transitions",
            reservation_ids=ids,
            **exc.details,
        )
    return exc


def stalled(plan, reason):
    return EdaError(
        "PLAN_STALLED",
        reason,
        plan_id=plan["id"],
        failures=[
            dict(connection_id=c["id"], attempts=len(c["attempts"]), last_failure=c.get("last_failure"))
            for c in plan["connections"]
            if c["status"] not in FINISHED
        ],
    )


def check_open(plan):
    cycle = next(
        (
            c.get("last_failure")
            for c in plan["connections"]
            if c["status"] == "blocked" and c.get("last_failure", {}).get("code") == "REPAIR_CYCLE"
        ),
        None,
    )
    if cycle:
        raise EdaError(cycle["code"], cycle["message"], **cycle["details"])


def attempt_key(board, plan, connection, task, options, grant, obstacles, deletion_ids):
    constraints = {
        k: v for k, v in task.items() if k not in ("task_id", "decision_summary", "constraint_sources")
    }
    for field, default in (("bend_cost", 200), ("via_cost", 12000), ("max_mutations", 288)):
        constraints.setdefault(field, default)
    if not task["max_vias"] or not task["via_spans"]:
        for field in ("via_diameter", "via_drill", "via_cost"):
            constraints.pop(field, None)
    for field in ("route_layers", "via_spans", "protected_nets", "allow_delete_ids"):
        constraints[field] = sorted(task.get(field, []))
    constraints["excluded_rules"] = sorted(rule["name"] for rule in task.get("excluded_rules", []))
    constraints["pad_entries"] = {
        role: task.get("pad_entries", {}).get(role, find_pad(board, task[role])["at"])
        for role in ("source", "target")
    }

    authority = None
    if grant:
        authority = {k: v for k, v in grant.items() if k not in ("id", "operator_approval")}
        for field in ("layers", "object_ids", "nets", "reservation_ids"):
            authority[field] = sorted(grant[field])

    def boundary(points):
        # A ring may start at any vertex and run in either direction.
        start = points.index(min(points))
        ring = points[start:] + points[:start]
        reverse = (ring[0], *reversed(ring[1:]))
        return min(ring, reverse)

    # The original boundary and grant determine every clipped piece. Hash the
    # integer inputs once, including which layers still contain an obstacle.
    reservations = sorted((ob["id"], ob["owner"], ob["layers"], boundary(ob["boundary"])) for ob in obstacles)
    return digest(
        [
            plan["id"],
            connection["id"],
            digest(board),
            constraints,
            options,
            authority,
            reservations,
            deletion_ids,
        ]
    )


def begin_attempt(plan, c, key):
    check_open(plan)
    require(
        key not in c["attempts"],
        "REPEATED_ATTEMPT",
        "This board and request were already tried",
        attempt_key=key,
    )
    require(
        c["status"] not in FINISHED | {"blocked", "applied"},
        "OUT_OF_SCOPE",
        "Connection is not open",
        status=c["status"],
    )
    budget = plan["budgets"]
    if (
        len(c["attempts"]) >= budget["max_attempts_per_connection"]
        or sum(len(x["attempts"]) for x in plan["connections"]) >= budget["max_total_attempts"]
    ):
        c["status"] = "blocked"
        raise stalled(plan, "Routing attempt budget exhausted")
    c["attempts"].append(key)


def check_cycle(plan, actor, victims):
    edges = plan["ripped_by"]
    graph = {c["id"]: set() for c in plan["connections"]}
    for a, b in edges:
        graph[a].add(b)

    def closure(start, graph):
        seen, stack = set(), [start]
        while stack:
            n = stack.pop()
            if n not in seen:
                seen.add(n)
                stack.extend(graph[n] - seen)
        return seen

    graph[actor].update(victims)
    reverse = {n: set() for n in graph}
    for a, ends in graph.items():
        for b in ends:
            reverse[b].add(a)
    cycle = closure(actor, graph) & closure(actor, reverse)
    if len(cycle) > 1:
        failure = EdaError("REPAIR_CYCLE", "Repair would close a rip-up cycle", connection_ids=sorted(cycle))
        for identity in cycle:
            by_id(plan["connections"], identity)["status"] = "blocked"
            by_id(plan["connections"], identity)["last_failure"] = failure.as_dict()["error"]
        raise failure
    if victims:
        depth = {}
        for node in TopologicalSorter(graph).static_order():
            depth[node] = max((depth[v] + 1 for v in graph[node]), default=0)
        if max(depth.values()) > plan["budgets"]["max_repair_depth"]:
            raise stalled(plan, "Displacement chain exceeds repair depth")
