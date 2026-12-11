"""Compile a checked patch into closed, document-bound adapter operations."""

from collections import Counter
from fractions import Fraction

from ..errors import require
from ..model import validate_patch
from ..service import inspect_patch
from ..storage import digest
from ..support import editable_copper
from .abi import ABI, GEOMETRY, same_path
from .bridge import PIN
from .native_geometry import addressed_rows, layout_key, row_key
from .normalize import normalize_capture


def row_geometry(kind, item):
    if kind == "via":
        return dict(
            x=item["at"][0],
            y=item["at"][1],
            size=item["diameter"],
            hole_size=item["drill"],
            low_layer=item["span"][0],
            high_layer=item["span"][1],
            net=item["net"],
        )
    # Updates pass only changed patch fields. An untouched native angle can
    # have more precision than the row setter supports.
    row = {k: item[k] for k in ("net", "layer", "width", "radius") if k in item}
    points = {"a": ("x1", "y1"), "b": ("x2", "y2")} if kind == "track" else {"center": ("cx", "cy")}
    for field, axes in points.items():
        if field in item:
            row.update(zip(axes, item[field]))
    for field in ("start_angle", "end_angle"):
        if field in item:
            value = Fraction(str(item[field])) * 10000
            require(
                value.denominator == 1, "UNSUPPORTED_GEOMETRY", "Arc angle exceeds row precision", field=field
            )
            row[field] = int(value)
    return row


def check_step_identities(raw, steps):
    # A04 withholds addresses on either a layout collision or a row collision.
    # Include source-only records and use A04's quantized, modulo-turn join.
    layouts = Counter(
        layout_key(obj)
        for page in raw["sections"]["copper"]
        for obj in page["copper"]
        if obj["k"] in GEOMETRY
    )
    rows = Counter(
        row_key(kind, dict(zip(page["fields"], values)))
        for kind in GEOMETRY
        for page in raw["rows"][kind]
        for values in page["rows"]
    )
    occupied = layouts | rows
    for index, step in enumerate(steps):
        kind, args = step["kind"], step["arguments"]
        if step["verb"] == "rows.delete_rows":
            occupied[row_key(kind, args["where"])] -= 1
            continue
        for label, record in zip(step["targets"], args["rows"]):
            if step["verb"] == "rows.write_rows":
                occupied[row_key(kind, record["old"])] -= 1
                record = {**record["old"], **record["changes"]}
            elif kind == "via":
                record = {**record, "hole": record["hole_size"]}
            key = row_key(kind, record)
            require(
                occupied[key] == 0,
                "AMBIGUOUS_OBJECT",
                "Step would lose the unique layout-to-row match",
                step=index,
                object_id=label,
            )
            occupied[key] += 1


def check_session(observed, expected):
    for session in (observed, expected):
        instance = session.get("instance", {})
        require(
            all(session.get(k) == PIN[k] for k in ("commit", "protocol_version", "script_version"))
            and isinstance(instance, dict)
            and instance.get("running") is True
            and not instance.get("ambiguous")
            and type(instance.get("pid")) is int
            and instance["pid"] > 0,
            "NATIVE_SESSION_REQUIRED",
            "The pinned session and a live instance identity are required",
        )
    require(same_path(observed["board_path"], expected["board_path"]), "WRONG_DOCUMENT", "Document changed")
    require(
        observed["backend"] == expected["backend"]
        and observed["instance"]["pid"] == expected["instance"]["pid"],
        "STALE_SNAPSHOT",
        "Native instance changed",
    )


def check_target(kind, board, mutation, net, address=None):
    items = board[kind + "s"]
    item = next((x for x in items if x["id"] == mutation["id"]), None)
    if item is not None:
        require(
            editable_copper(item, net) and item["native"].get("address"),
            "PROTECTED_OBJECT",
            "Target is foreign, owned, locked or lacks edit evidence",
            object_id=item["id"],
        )
    if address is not None:
        # A04 suffixes duplicate content IDs and withholds both addresses.
        require(
            not any(x["id"].startswith(mutation["id"] + "#") for x in items),
            "PROTECTED_OBJECT",
            "Target identity became ambiguous",
        )
        live = next((x for x in items if x["native"].get("address") == address), None)
        if live is not None:
            require(editable_copper(live, net), "PROTECTED_OBJECT", "Live target is protected")
        require(item is not None and item is live, "STALE_OBJECT", "Target address or geometry changed")
    require(item is not None, "STALE_OBJECT", "Original object is missing", object_id=mutation["id"])
    require(
        all(k in item and item[k] == v for k, v in mutation["old"].items()),
        "STALE_OBJECT",
        "Guard differs from target",
        object_id=item["id"],
    )
    return item


def compile_patch(patch, capture, session=None, *, inspection=None):
    return compile_with_after(patch, capture, session, inspection=inspection)[0]


def compile_with_after(patch, capture, session=None, *, inspection=None):
    require(
        isinstance(capture, dict) and isinstance(capture.get("raw_geometry"), dict),
        "CAPTURE_INCOMPLETE",
        "Native edit requires a complete A04 capture",
    )
    verified = normalize_capture(capture["raw_geometry"])
    require(
        digest(verified) == digest(capture),
        "CAPTURE_INCONSISTENT",
        "Published capture differs from raw evidence",
    )
    observed = verified["raw_geometry"]["session"]
    check_session(observed, session if session is not None else observed)
    board = verified["board"]
    validate_patch(board, patch)
    steps = []

    def emit(verb, primitive, members, **arguments):
        # Exercise the exact ABI encoder now, including integer bounds and atom delimiters.
        ABI[verb].build(verified["board_path"], **arguments)
        steps.append(dict(verb=verb, kind=primitive, targets=members, arguments=arguments))

    for phase in ("deletions", "updates"):
        for mutation in sorted(patch[phase], key=lambda x: x["id"]):
            kind = mutation["kind"]
            item = check_target(kind, board, mutation, patch["task"]["net"])
            require(
                kind in ("track", "arc"), "UNSUPPORTED_VIA", "Existing via mutations require lock evidence"
            )
            address = item["native"]["address"]
            (observed_row,) = addressed_rows(verified["raw_geometry"], kind, address)
            guard = {
                key: observed_row[key]
                for key in (*GEOMETRY[kind], "layer", "net", "locked", "owner", "poured", "keepout")
            }

            if phase == "deletions":
                emit("rows.delete_rows", kind, [item["id"]], kind=kind, where={"id": address, **guard})
            else:
                allowed = {"width", "layer"} | (
                    {"a", "b"} if kind == "track" else {"center", "radius", "start_angle", "end_angle"}
                )
                require(mutation["new"].keys() <= allowed, "UNSUPPORTED_PATCH_FIELD", "Field is not writable")
                changed = {k: v for k, v in mutation["new"].items() if v != item[k]}
                changes = {
                    k: v
                    for k, v in row_geometry(kind, changed).items()
                    if k in ("start_angle", "end_angle") or v != guard[k]
                }
                require(changes, "EMPTY_PATCH", "Update has no changed field")
                emit(
                    "rows.write_rows",
                    kind,
                    [item["id"]],
                    kind=kind,
                    rows=[dict(id=address, old=guard, changes=changes)],
                )

    for kind in ("track", "arc", "via"):
        additions = sorted(patch["add_" + kind + "s"], key=lambda x: x["id"])
        if additions:
            for obj in additions:
                require(
                    not (obj.keys() & {"native", "owner", "parent_polygon", "stack"})
                    and not obj.get("locked"),
                    "OUT_OF_SCOPE",
                    "New primitive must be free, with standard geometry",
                )
            verb = "pcb.place_vias" if kind == "via" else "rows.create_rows"
            params = {"rows": [row_geometry(kind, x) for x in additions]}
            if kind != "via":
                params["kind"] = kind
            emit(verb, kind, [x["id"] for x in additions], **params)
    # A04's published fingerprint excludes addresses. Fixture-generated patches
    # bind the complete board including addresses. Accept only these two exact bases.
    require(
        patch["base_fingerprint"] in (verified["fingerprint"], digest(board)),
        "STALE_SNAPSHOT",
        "Patch does not match the captured board",
    )
    after, _ = inspect_patch(board, {**patch, "base_fingerprint": digest(board)}, native=True, **(inspection or {}))
    for via in patch["add_vias"]:
        require(
            sum(other["at"] == via["at"] for other in after["vias"]) == 1,
            "OVERLAPPING_COPPER",
            "A through via already occupies this position",
        )
    check_step_identities(verified["raw_geometry"], steps)
    return dict(
        operation_id=patch["operation_id"],
        backend=verified["backend"],
        board_path=verified["board_path"],
        base_fingerprint=patch["base_fingerprint"],
        constraint_fingerprint=patch["constraint_fingerprint"],
        session_instance=observed["instance"],
        steps=steps,
        native_drc="NOT_RUN",
    ), after


def geometry_fields(kind):
    return {
        "track": ("a", "b", "width", "net", "layer"),
        "arc": ("center", "radius", "start_angle", "end_angle", "width", "net", "layer"),
        "via": ("at", "diameter", "drill", "span", "net"),
    }[kind]
