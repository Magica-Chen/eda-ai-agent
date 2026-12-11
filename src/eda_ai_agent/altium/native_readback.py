"""Prove the observed edit and compare the rest of the normalized document."""

from copy import deepcopy

from ..errors import require
from ..storage import digest
from .native_geometry import addressed_rows, layout_key, row_key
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


def remainder(capture, kind, targets):
    board = deepcopy(capture["board"])
    setup = board["native_setup"]
    ids = {x["id"] for x in targets}
    board[kind + "s"] = [x for x in board[kind + "s"] if x["id"] not in ids]
    proven(len(setup["primitive_counts"]) == 9, "Missing native primitive counts on readback")
    for obj in targets:
        row, layout = observation(capture, kind, obj)
        setup["copper_records"].remove(digest(layout))
        setup["row_records"].remove(
            digest([kind, {k: v for k, v in row.items() if k not in ("id", "selected")}])
        )
        setup["primitive_counts"][("track", "arc", "via").index(kind)] -= 1
    board["coverage"]["identity"] = [i for i in board["coverage"]["identity"] if i["id"] not in ids]
    return digest(board)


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
                # RowsPcb.pas:637,1532-1535. Selection can change on redraw.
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
    proven(
        remainder(before, kind, previous.values()) == remainder(after, kind, found),
        "Non-target document geometry, identity or constraints changed",
    )
    return [x["native"]["address"] for x in found]
