"""Assemble a local multi-net repair and replay its legs against the original board."""

from copy import deepcopy

from .contracts import check_report
from .errors import EdaError, require
from .geometry import (
    connected_pad_pairs,
    connectivity_delta,
    copper,
    face_on,
    inside,
    occupied_layers,
)
from .model import find_pad, validate_task, with_copper_edits
from .planning import scope_task, translate_failure
from .routing import propose
from .storage import digest
from .support import editable_copper, kernel_board


def topology(board, task):
    return connected_pad_pairs(kernel_board(board, task, full_geometry=True))


def leg_task(board, task, source, target):
    entries = {task[role]: p for role, p in task.get("pad_entries", {}).items()}
    sub = dict(
        task,
        net=find_pad(board, source)["net"],
        source=source,
        target=target,
        allow_delete_ids=[],
        pad_entries={
            role: entries[p] for role, p in (("source", source), ("target", target)) if p in entries
        },
    )
    for role in ("source", "target"):
        p = sub["pad_entries"].get(role, find_pad(board, sub[role])["at"])
        require(
            inside(p, sub["corridor"]),
            "OUT_OF_SCOPE",
            "Restoration needs a pad outside the repair corridor",
            needed_pad=sub[role],
            needed_point=p,
            region=sub["corridor"],
        )
    validate_task(board, sub)
    return sub


def remove_selected(board, task, grant, ids):
    scope_task(board, task, grant)
    require(
        ids and len(ids) == len(set(ids)) and len(ids) <= grant["max_deletions"],
        "OUT_OF_SCOPE",
        "Select concrete copper within the deletion budget",
        needed_ids=ids,
    )
    modeled = kernel_board(board, task, full_geometry=True)
    objects = {i["id"]: i for i in copper(modeled)}
    editable = {i["id"]: (kind, i) for kind in ("track", "via") for i in board[kind + "s"]}
    changes = []
    for identity in sorted(ids):
        require(
            identity in editable,
            "OUT_OF_SCOPE",
            "Repair needs an editable track or via",
            needed_ids=[identity],
        )
        kind, raw = editable[identity]
        require(
            identity in grant["object_ids"] or raw["net"] in grant["nets"],
            "OUT_OF_SCOPE",
            "Missing deletion authority",
            needed_ids=[identity],
            needed_net=raw["net"],
        )
        require(
            editable_copper(raw, raw["net"])
            and raw["net"] not in board["protected_nets"] + task.get("protected_nets", []),
            "PROTECTED_OBJECT",
            "Copper is protected",
            object_id=identity,
        )
        item = objects[identity]
        for layer in occupied_layers(item):
            box = face_on(item, layer).box
            require(
                layer in grant["layers"]
                and all(
                    inside(p, box_limit)
                    for box_limit in (grant["region"], task["corridor"])
                    for p in (box[:2], box[2:])
                ),
                "OUT_OF_SCOPE",
                "Entire deletion must be in the neighbourhood",
                needed_ids=[identity],
                needed_layer=layer,
            )
        changes.append(dict(id=identity, kind=kind, old={k: v for k, v in raw.items() if k != "id"}))
    return with_copper_edits(board, set(ids), [], []), changes


def affected_connections(plan, actor, lost, ids, ownership):
    affected = {ownership[i] for i in ids if i in ownership}
    for c in plan["connections"]:
        if tuple(sorted((c["source"], c["target"]))) in lost:
            affected.add(c["id"])
    return sorted(affected - {actor})


def generate(board, task, plan, connection, grant, working, deletions, before, lost, for_pair):
    legs, tracks, vias = [], [], []
    for i, (a, b) in enumerate([(task["source"], task["target"]), *sorted(lost)]):
        if i and (a, b) in topology(working, task):
            continue
        require(
            len(legs) <= plan["budgets"]["max_repair_depth"],
            "PLAN_STALLED",
            "Neighbour restoration depth exhausted",
            needed_pair=[a, b],
        )
        sub = leg_task(working, task, a, b)
        obstacles = for_pair(a, b)
        try:
            piece = propose(working, sub, reservations=obstacles)
        except EdaError as exc:
            failure = translate_failure(exc, obstacles)
            if failure.code == "NO_PATH_IN_SEARCH_GRAPH":
                raise EdaError(
                    "OUT_OF_SCOPE",
                    "Scoped search exhausted for this repair leg",
                    needed_pair=[a, b],
                    region=grant["region"],
                    blockers=exc.details.get("blockers", []),
                    search_failure=exc.as_dict()["error"],
                ) from exc
            raise failure
        additions = piece["add_tracks"] + piece["add_vias"]
        legs.append(dict(source=a, target=b, object_ids=[x["id"] for x in additions]))
        tracks.extend(piece["add_tracks"])
        vias.extend(piece["add_vias"])
        require(
            len(deletions) + len(tracks) + len(vias)
            <= min(task.get("max_mutations", 288), grant["max_mutations"])
            and len(vias) <= task["max_vias"],
            "OUT_OF_SCOPE",
            "Repair exceeds the authorized mutation or via budget",
            needed_mutations=len(deletions) + len(tracks) + len(vias),
            needed_vias=len(vias),
        )
        working = with_copper_edits(working, set(), piece["add_tracks"], piece["add_vias"])
    meta = dict(plan_id=plan["id"], connection_id=connection["id"], authorization_id=grant["id"], legs=legs)
    return dict(
        schema="eda-ai-agent.patch.v2",
        operation_id=digest([digest(board), task, meta, deletions]),
        units=board["units"],
        board_id=board["board_id"],
        base_fingerprint=digest(board),
        constraint_fingerprint=digest(board["constraints"]),
        task=deepcopy(task),
        repair=meta,
        add_tracks=tracks,
        add_arcs=[],
        add_vias=vias,
        deletions=deletions,
        updates=[],
        max_mutations=min(task.get("max_mutations", 288), grant["max_mutations"]),
        expected_connectivity_delta=connectivity_delta(before, topology(working, task)),
    )


def inspect_repair(board, patch, plan, c, grant, for_pair):
    from .service import inspect_patch

    meta, task = patch["repair"], patch["task"]
    require(
        grant
        and (meta["plan_id"], meta["connection_id"], meta["authorization_id"])
        == (plan["id"], c["id"], grant["id"]),
        "OUT_OF_SCOPE",
        "Repair requires its recorded grant",
    )
    require(
        not patch["add_arcs"]
        and not patch["updates"]
        and patch["max_mutations"] <= grant["max_mutations"]
        and len(meta["legs"]) - 1 <= plan["budgets"]["max_repair_depth"]
        and len(patch["add_vias"]) <= task["max_vias"],
        "OUT_OF_SCOPE",
        "Repair exceeds its grant",
    )
    before = topology(board, task)
    working, guards = remove_selected(board, task, grant, [d["id"] for d in patch["deletions"]])
    require(guards == patch["deletions"], "STALE_OBJECT", "Repair deletion guards differ")
    used = set()
    for index, leg in enumerate(meta["legs"]):
        a, b = leg["source"], leg["target"]
        baseline = topology(working, task)
        pair = tuple(sorted((a, b)))
        require(
            (a, b) == (task["source"], task["target"]) if index == 0 else pair in before - baseline,
            "OUT_OF_SCOPE",
            "Leg must restore a previously connected pair",
            pair=list(pair),
        )
        ids = set(leg["object_ids"])
        tracks = [t for t in patch["add_tracks"] if t["id"] in ids]
        vias = [v for v in patch["add_vias"] if v["id"] in ids]
        require(
            not used & ids and len(tracks) + len(vias) == len(ids),
            "OUT_OF_SCOPE",
            "Invalid repair leg membership",
        )
        used.update(ids)
        sub = leg_task(working, task, a, b)
        after = with_copper_edits(working, set(), tracks, vias)
        piece = {k: v for k, v in patch.items() if k not in ("repair", "plan_ref", "evidence")}
        piece.update(
            task=sub,
            base_fingerprint=digest(working),
            deletions=[],
            add_tracks=tracks,
            add_vias=vias,
            expected_connectivity_delta=connectivity_delta(baseline, topology(after, task)),
        )
        inspect_patch(working, piece, reservations=for_pair(a, b))
        working = after
    require(
        len(used) == len(patch["add_tracks"]) + len(patch["add_vias"]),
        "STRAY_COPPER",
        "Unassigned repair copper",
    )
    final = topology(working, task)
    require(
        before <= final,
        "CONNECTIVITY_REGRESSION",
        "Repair lost existing connectivity",
        lost=sorted(before - final),
    )
    require(
        connectivity_delta(before, final) == patch["expected_connectivity_delta"],
        "CONNECTIVITY_DELTA_MISMATCH",
        "Repair delta differs",
    )
    working = {**working, "revision": board["revision"] + 1}
    return working, check_report(
        dict(geometry="PASS", target_connectivity="PASS", existing_connectivity="PASS", native_drc="NOT_RUN"),
        digest(working),
    )
