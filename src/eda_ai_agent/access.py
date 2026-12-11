"""Terminal access shared by path generation and independent patch inspection."""

from .geometry import face_on, near, octilinear, stroke
from .errors import require


def terminal(task, role, pad):
    return tuple(task.get("pad_entries", {}).get(role, pad["at"]))


def grid_nodes(at, step):
    if all(n % step == 0 for n in at):
        return [at]
    x, y = (v // step for v in at)
    nodes = ((i * step, j * step) for i in range(x - 1, x + 3) for j in range(y - 1, y + 3))
    return sorted(nodes, key=lambda p: ((p[0] - at[0]) ** 2 + (p[1] - at[1]) ** 2, p))[:8]


def access_overlap_masks(terminal_xy, nodes, layers, step):
    """Identify each access by a bit and index the grid edges sharing positive length with it."""
    accesses, edges = {}, {}
    for node in sorted(nodes):
        if node == terminal_xy:
            continue
        for layer in layers:
            bit = 1 << len(accesses)
            accesses[layer, node] = bit
            if not octilinear(node, terminal_xy):
                continue
            dx, dy = terminal_xy[0] - node[0], terminal_xy[1] - node[1]
            length = max(abs(dx), abs(dy))
            stride = (step * dx // length, step * dy // length)
            # Every collinear grid edge starts on this grid line. Walk toward the
            # terminal, including the last partially covered edge in both directions.
            p = node
            for _ in range(0, length, step):
                q = (p[0] + stride[0], p[1] + stride[1])
                key = (min(p, q), max(p, q), layer)
                edges[key] = edges.get(key, 0) | bit
                p = q
    return accesses, edges


def access_layers(task, role, pad):
    at = terminal(task, role, pad)
    point = stroke(at, at)
    layers = []
    for l in sorted(set(task["route_layers"]) & set(pad["layers"])):
        f = face_on(pad, l)
        if f.drill and near(point, f.drill, contact=True):
            continue
        if any(near(point, s, contact=True) for s in f.inner):
            layers.append(l)
    require(
        layers,
        "UNSUPPORTED_PAD_ACCESS",
        "Entry needs certified pad copper outside its drill",
        object_ids=[pad["id"]],
        entry=list(at),
    )
    return layers


def is_access_track(track, task, board):
    for role in ("source", "target"):
        pad = next(p for p in board["pads"] if p["id"] == task[role])
        at = terminal(task, role, pad)
        a, b = tuple(track["a"]), tuple(track["b"])
        if at in (a, b) and (a if at == b else b) in grid_nodes(at, task["grid"]):
            return track["layer"] in access_layers(task, role, pad)
    return False
