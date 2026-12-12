"""Prove the observed edit and compare the rest of the normalized document."""

from collections import Counter
from copy import deepcopy

from ..errors import require
from ..model import GROUPS
from ..storage import digest
from .native_geometry import addressed_rows, copper_base, identified_records, pad_base, layout_key, row_key
from .native_edits import geometry_fields


def proven(condition, message, **details):
    require(condition, "READBACK_MISMATCH", message, **details)


def observation(capture, kind, item):
    raw = capture["raw_geometry"]
    address = item["native"].get("address")
    proven(address, "Object has no unique row address")
    matches = addressed_rows(raw, kind, address)
    proven(len(matches) == 1, "Live row address must match exactly once")
    row = matches[0]
    layouts = [
        obj for p in raw["sections"]["copper"] for obj in p["copper"] if layout_key(obj) == row_key(kind, row)
    ]
    proven(len(layouts) == 1, "Row must match exactly one layout object")
    return row, layouts[0]


def protected_board(capture, groups):
    board = deepcopy(capture["board"])
    setup = board["native_setup"]
    ids = set()
    proven(len(setup["primitive_counts"]) == 9, "Missing native primitive counts on readback")
    for kind, targets in groups.items():
        targets = list(targets)
        removed = {x["id"] for x in targets}
        ids.update(removed)
        board[kind + "s"] = [x for x in board[kind + "s"] if x["id"] not in removed]
        for obj in targets:
            row, layout = observation(capture, kind, obj)
            setup["copper_records"].remove(digest(layout))
            setup["row_records"].remove(
                digest([kind, {k: v for k, v in row.items() if k not in ("id", "selected")}])
            )
            setup["primitive_counts"][("track", "arc", "via").index(kind)] -= 1
    board["coverage"]["identity"] = [i for i in board["coverage"]["identity"] if i["id"] not in ids]
    return board


def source_changes(cap, setup, other):
    """Identify records retained only in this side of the protected projection."""
    raw = cap["raw_geometry"]
    ids = set()
    for key, group in (("pad_records", "pads"), ("copper_records", "copper")):
        changed = Counter(setup[key]) - Counter(other[key])
        if changed:
            records = [o for page in raw["sections"][group] for o in page[group]]
            for ident, obj, _ in identified_records(records, pad_base if group == "pads" else copper_base):
                if digest(obj) in changed:
                    ids.add(ident)
    changed = Counter(setup["row_records"]) - Counter(other["row_records"])
    if changed:
        for kind, pages in raw["rows"].items():
            for page in pages:
                for values in page["rows"]:
                    row = dict(zip(page["fields"], values))
                    if (
                        digest([kind, {k: v for k, v in row.items() if k not in ("id", "selected")}])
                        in changed
                    ):
                        ids.add(f"{kind}@{row['id']}")
    other_components = {digest(c) for c in other["components"]}
    ids.update(c["ref"] for c in setup["components"] if digest(c) not in other_components)
    return ids


def protected_diff(before, old_targets, after, new_targets):
    old, new = protected_board(before, old_targets), protected_board(after, new_targets)
    a, b = digest(old), digest(new)
    changed = []
    if a != b:
        for group in GROUPS:
            lhs, rhs = ({o["id"]: o for o in board[group]} for board in (old, new))
            changed.extend(sorted(i for i in lhs.keys() | rhs.keys() if lhs.get(i) != rhs.get(i)))
        if old["native_setup"] != new["native_setup"]:
            changed.extend(source_changes(before, old["native_setup"], new["native_setup"]))
            changed.extend(source_changes(after, new["native_setup"], old["native_setup"]))
    return dict(
        status="PASS" if a == b else "FAIL",
        changed_ids=sorted(set(changed)),
        board_fields=sorted(k for k in old if k not in GROUPS and old[k] != new.get(k)),
        before_digest=a,
        after_digest=b,
    )


def verify_step(before, after, step, desired, raw):
    kind, verb = step["kind"], step["verb"]
    existing = before["board"][kind + "s"]
    live = after["board"][kind + "s"]
    previous = (
        {x["id"]: x for x in existing if x["id"] in step["targets"]}
        if verb in ("rows.write_rows", "rows.delete_rows")
        else {}
    )
    found = []
    if verb == "rows.delete_rows":
        address = step["arguments"]["where"]["id"]
        proven(
            len(previous) == 1
            and all(x["native"].get("address") != address and x["id"] not in previous for x in live),
            "Deleted object still present",
        )
    else:
        for i, label in enumerate(step["targets"]):
            expected = desired[label]
            matches = [x for x in live if all(x[k] == expected[k] for k in geometry_fields(kind))]
            proven(len(matches) == 1, "Expected geometry must occur once", object_id=label)
            obj = matches[0]
            row, layout = observation(after, kind, obj)
            proven(
                row["owner"] == "free"
                and not layout["keepout"]
                and not layout["in_polygon"]
                and not layout["comp"],
                "New copper ownership differs",
            )
            if kind == "via":
                proven(
                    obj.get("stack")
                    and all(s["diameter"] == expected["diameter"] for s in obj["stack"])
                    and row["size"] == expected["diameter"]
                    and row["size_bottom"] == expected["diameter"],
                    "Via annulus does not match the requested through geometry",
                )
            else:
                proven(obj["native"]["editable"] and not obj["locked"], "Readback copper is protected")
            if verb == "rows.create_rows" and raw is not None:
                proven(row["id"] == raw["ids"][i], "Created address differs from acknowledgement")
            if verb == "rows.write_rows":
                old_row, old_layout = observation(before, kind, previous[label])
                changes = step["arguments"]["rows"][i]["changes"]
                expected_row = {**old_row, **changes}
                if "layer" in changes:
                    expected_row["layer_name"] = row["layer_name"]
                # altium_scripts/EdaAiRowsPcb.pas:551,1421-1424. Selection can change on redraw.
                proven(
                    all(row[k] == v for k, v in expected_row.items() if k != "selected"),
                    "Update changed additional row fields",
                )
                proven(
                    {k: v for k, v in layout.items() if k not in ("v", "layer")}
                    == {k: v for k, v in old_layout.items() if k not in ("v", "layer")},
                    "Update changed additional layout properties",
                )
            else:
                proven(
                    all(x["native"].get("address") != row["id"] for x in existing),
                    "Creation did not produce a new live address",
                )
            found.append(obj)
    difference = protected_diff(before, {kind: previous.values()}, after, {kind: found})
    proven(
        difference["status"] == "PASS",
        "Non-target document geometry, identity or constraints changed",
        protected_geometry=difference,
        fingerprint=after["fingerprint"],
    )
    return [x["native"]["address"] for x in found]
