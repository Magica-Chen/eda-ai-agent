"""Validate the raw round-one IPC vocabulary independently of the logical argument builders."""

import re
from decimal import Decimal
from pathlib import PureWindowsPath

from .abi import ABI, Reopen, FIELDS, FLAGS, GEOMETRY, ROW_INTEGERS, SECTIONS, WRITABLE, same_path


class FakeCommandError(Exception):
    def __init__(self, code, message, **details):
        super().__init__(message)
        self.code, self.details = code, details


def check(ok, code, message):
    if not ok:
        raise FakeCommandError(code, message)


def cells(line):
    return dict(cell.split("=", 1) for cell in line.split("`") if cell)


def row_integer(value):
    # altium_scripts/EdaAiRowsCore.pas:6-24,296-307. Decimal syntax is checked before conversion.
    return re.fullmatch(r"0|-?[1-9][0-9]{0,9}", value) and abs(int(value)) <= 2147483647


def check_cells(kind, values, where=False):
    for key, value in values.items():
        name = key.removeprefix("?")
        check(
            name in FIELDS[kind] and (not where or key == name),
            "BAD_WHERE" if where else "BAD_FIELD",
            f"Unknown field {key}",
        )
        code = "BAD_WHERE" if where else "BAD_VALUE"
        if name in ROW_INTEGERS[kind]:
            check(row_integer(value), code, f"Invalid native integer for {name}")
        if name in FLAGS:
            check(value.lower() in ("false", "true"), code, f"Invalid boolean for {name}")


def check_rows(wire, p):
    kind = p["kind"]
    kinds = {"rows.read_rows": FIELDS, "rows.write_rows": WRITABLE}.get(wire, ("arc", "track"))
    check(p["doc"] == "pcb" and kind in kinds, "BAD_KIND", "Unsupported PCB row kind")
    if kind == "text":
        check(
            set(p) - {"target_document"} == {"doc", "kind", "fields", "where", "offset", "limit"}
            and p["fields"] == ",".join(FIELDS["text"])
            and p["where"] == "",
            "BAD_PARAM",
            "Invalid text capture projection",
        )
    if "units" in p:
        # altium_scripts/EdaAiUtils.pas:52-60; altium_scripts/EdaAiRowsPcb.pas:1092-1098,1206-1212.
        check(p["units"].strip().lower() in ("", "mil", "mils", "mm"), "BAD_UNITS", "Use mil or mm")
    if "poured" in p:
        check(
            wire == "rows.read_rows" and kind in ("track", "arc") and p["poured"] == "include",
            "BAD_SCOPE",
            "Unsupported pour filter",
        )
    if "fields" in p:
        check(all(k in FIELDS[kind] for k in p["fields"].split(",")), "BAD_FIELD", "Unknown projection")
    if "where" in p:
        check(all("=" in c for c in p["where"].split("`") if c), "BAD_WHERE", "Expected equality predicate")
        predicate = cells(p["where"])
        check_cells(kind, predicate, where=True)
        if wire == "rows.delete_rows":
            check(
                {"id", "net", "locked"} <= predicate.keys() and predicate["locked"].lower() == "false",
                "MISSING_PARAMS",
                "An addressed deletion with net and unlocked guards is required",
            )
    if "rows" not in p:
        return
    ids = set()
    for line in p["rows"].split("~~"):
        check(all("=" in cell for cell in line.split("`")), "BAD_ROWS", "Malformed row")
        row = cells(line)
        ident = row.get("id")
        check(ident and ident not in ids, "BAD_ROWS", "Missing or repeated row ID")
        ids.add(ident)
        check_cells(kind, row)
        if wire == "rows.create_rows":
            check(row.keys() == {"id", "net", "layer", *GEOMETRY[kind]}, "BAD_ROWS", "Incomplete PCB row")
        else:
            changes = {k for k in row if k != "id" and not k.startswith("?")}
            check(changes <= WRITABLE[kind], "READ_ONLY_FIELD", "Read-only row field")
            check(changes and any(k.startswith("?") for k in row), "BAD_ROWS", "Expected guarded changes")


# The adapter fixes these switches. The same-named Pascal handlers also expose
# modes outside round one, such as modal DRC, discarding edits or selecting copper.
SWITCHES = {
    "front": True,
    "undo": True,
    "verify": True,
    "discard": False,
    "allow_modal": False,
    "reanalyze": True,
    "select": False,
    "clear_selection": False,
    "include_objects": True,
}


def check_wire(verb, params, path):
    """Reject unrecognized keys before fault injection or any modeled side effect."""
    tokens = verb.keys.split()
    allowed = {k.lstrip("?") for k in tokens}
    required = {k for k in tokens if not k.startswith("?")}
    if verb.target in ("loaded", "focused"):
        allowed.add("target_document")
    outside = params.keys() & set(verb.upstream_only.split())
    check(not outside, "BAD_PARAM", f"Outside the round-one {verb.wire} profile: {sorted(outside)}")
    extra = params.keys() - allowed
    missing = required - params.keys()
    check(not extra, "BAD_PARAM", f"Unexpected {verb.wire} wire keys: {sorted(extra)}")
    check(not missing, "MISSING_PARAM", f"Missing {verb.wire} wire keys: {sorted(missing)}")
    for key, value in params.items():
        if key in SWITCHES:
            expected = True if key == "discard" and verb is ABI[Reopen.DISCARD_CLOSE] else SWITCHES[key]
            check(value is expected, "BAD_PARAM", f"Unexpected {key} switch")
        elif key in ("offset", "limit", "max", "rule_kind"):
            minimum = 1 if key in ("max", "limit") else 0
            check(type(value) is int and minimum <= value <= 2147483647, "BAD_VALUE", f"Invalid {key}")
        else:
            check(isinstance(value, str), "BAD_PARAM", f"{key} requires text")
    for key in ("file_path", "board_path", "target_document"):
        if key in params:
            check(same_path(params[key], path), "WRONG_DOCUMENT", f"Unexpected {key}")
    wire = verb.wire
    if wire.startswith("rows."):
        check_rows(wire, params)
    elif wire == "pcb.get_layout_model":
        check(params["section"] in SECTIONS, "BAD_SECTION", "Unknown layout section")
    elif wire == "pcb.get_rule_properties":
        check(params["name"], "MISSING_PARAM", "Rule name required")
    elif wire == "pcb.find_dominant_rule":
        check(
            bool(params.get("rule_name")) != ("rule_kind" in params),
            "MISSING_PARAM",
            "Expected a rule selector",
        )
        check(params["object1"], "NO_OBJECT", "Expected a rule object")
    elif wire == "pcb.connected_copper":
        check(
            params["max"] == 20000
            and params["object_type"] == "pad"
            and re.fullmatch(r"Component=[^|=]+\|Name=[^|=]+", params["filter"]),
            "BAD_PARAM",
            "Expected one component/pad seed",
        )
    elif wire == "pcb.place_vias":
        for line in params["vias"].split("|"):
            values = line.split(",")
            check(len(values) == 7 and all(values), "BAD_PARAM", "Incomplete via")
            check(
                all(re.fullmatch(r"-?[0-9]+\.[0-9]{4}", v) for v in values[:4]),
                "BAD_VALUE",
                "Expected exact mil text",
            )
            check(
                Decimal(values[2]) > Decimal(values[3]) > 0 and values[4].casefold() != values[5].casefold(),
                "BAD_VALUE",
                "Invalid via dimensions or span",
            )
    elif wire == "pcb.save_copy_as":
        target = PureWindowsPath(params["target_path"])
        check(target.is_absolute() and target.suffix.lower() == ".pcbdoc", "BAD_PARAM", "Invalid copy name")
        check(not same_path(str(target), path), "SAME_PATH", "Cannot copy over the bound document")
        if "backup_path" in params:
            check(same_path(params["backup_path"], str(target) + ".bak"), "BAD_PARAM", "Invalid backup name")
    elif wire == "application.run_process":
        check(
            params["process_name"] == "WorkspaceManager:OpenObject"
            and params["parameters"] == "ObjectKind=Document|FileName=" + path,
            "BAD_PARAM",
            "Invalid reopen",
        )
