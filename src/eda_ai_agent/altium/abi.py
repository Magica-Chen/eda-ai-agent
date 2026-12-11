"""Closed command vocabulary for the pinned bridge. Builders only accept logical arguments."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum, auto
from pathlib import PureWindowsPath
import ipaddress
import ntpath
import re
import socket
from typing import Callable

from ..errors import require


def valid(ok, message):
    require(ok, "INVALID_NATIVE_PARAMS", message)


def loopback_server(server):
    server = server.lower().rstrip(".")
    if server.split(".")[0] in ("localhost", socket.gethostname().lower().split(".")[0]):
        return True
    if server.endswith(".localhost"):
        return True
    # Windows UNC uses e.g. --1.ipv6-literal.net for ::1. Winsock also accepts
    # abbreviated IPv4 literals such as 127.1.
    if server.endswith(".ipv6-literal.net"):
        server = server.removesuffix(".ipv6-literal.net").replace("-", ":")
    try:
        if ":" in server:
            address = ipaddress.IPv6Address(server.strip("[]"))
            return address.is_loopback or bool(address.ipv4_mapped and address.ipv4_mapped.is_loopback)
        return socket.inet_aton(server)[0] == 127
    except (ValueError, OSError):
        return False


def board_path(value):
    valid(
        isinstance(value, str) and value and not re.search(r'[\x00-\x1f|<>"?*]', value),
        "Expected a Windows board filename",
    )
    path = PureWindowsPath(value)
    valid(
        path.is_absolute()
        and path.suffix.lower() == ".pcbdoc"
        and not path.drive.startswith(("\\\\.\\", "\\\\?\\"))
        and ":" not in str(path)[len(path.drive) :],
        "Expected an absolute .PcbDoc path",
    )
    # Application.pas:747-753 rejects a tilde followed by any decimal digit.
    valid(not re.search(r"~[0-9]", value), "Use the long Windows board path")
    if path.drive.startswith("\\\\"):
        server, share = path.drive[2:].lower().split("\\", 1)
        valid(
            not loopback_server(server)
            and not re.fullmatch(r"[a-z]\$|admin\$|ipc\$", share),
            "Use a local drive path or a remote non-administrative share",
        )
    return ntpath.normpath(value)


def same_path(a, b):
    return isinstance(a, str) and ntpath.normcase(ntpath.normpath(a)) == ntpath.normcase(ntpath.normpath(b))


def integer(n, minimum=-(2**31 - 1)):
    valid(type(n) is int and minimum <= n < 2**31, "Expected a native 32-bit integer")
    return n


def native_name(value):
    valid(
        isinstance(value, str) and value.strip() and not re.search(r"[\x00-\x1f]", value),
        "Expected a nonempty native name",
    )
    return value


def atom(value):
    valid(
        isinstance(value, str)
        and value.strip() == value
        and value
        and not re.search(r"[\x00-\x1f`~=|,;]", value),
        "Expected one undelimited native name",
    )
    return value


GEOMETRY = {
    "track": ("x1", "y1", "x2", "y2", "width"),
    "arc": ("cx", "cy", "radius", "start_angle", "end_angle", "width"),
    "via": ("x", "y", "size", "hole", "size_mid", "size_bottom"),
}
FLAGS = {"locked", "selected", "poured", "keepout"}
TEXT_BOUNDS = ("left", "bottom", "right", "top")
ROW_INTEGERS = {**GEOMETRY, "text": TEXT_BOUNDS}
ROW_IDENTITY = ("id", "net", "owner", "designator", "pattern", "selected")
COPPER_FLAGS = ("layer", "layer_name", "locked", "poured", "keepout")
FIELDS = {
    "text": ("id", "owner", "designator", "role", "layer", "text", "shown", *TEXT_BOUNDS, "locked"),
    "track": (*ROW_IDENTITY, *GEOMETRY["track"], *COPPER_FLAGS),
    "arc": (*ROW_IDENTITY, *GEOMETRY["arc"], *COPPER_FLAGS),
    "via": (*ROW_IDENTITY, *GEOMETRY["via"], "low_layer", "high_layer"),
}
WRITABLE = {
    "track": {*GEOMETRY["track"], "layer"},
    "arc": {*GEOMETRY["arc"], "layer"},
    "via": {"size", "hole", "size_mid", "size_bottom"},
}


def cell(kind, key, value):
    valid(key in FIELDS[kind], "Unsupported row field")
    if key in ROW_INTEGERS[kind]:
        return str(integer(value))
    if key in FLAGS:
        valid(type(value) is bool, "Expected a boolean row field")
        return str(value).lower()
    if key == "id":
        valid(isinstance(value, str) and re.fullmatch(r"-?[0-9]+", value), "Expected a live row address")
    return atom(value)


def predicate(kind, values):
    valid(isinstance(values, dict), "Expected a field-value predicate")
    return "`".join(f"{k}={cell(kind, k, v)}" for k, v in values.items())


def row_params(kind):
    valid(isinstance(kind, str) and kind in FIELDS, "Unsupported PCB row kind")
    return {"doc": "pcb", "kind": kind}


def read_rows(path, kind, where=None, offset=0, limit=1500, include_pours=False):
    params = row_params(kind)
    valid(
        type(include_pours) is bool and (not include_pours or kind in ("track", "arc")),
        "Invalid pour filter",
    )
    if kind == "text":
        valid(where is None or where == {}, "Text capture requires an unfiltered read")
    if include_pours:
        params["poured"] = "include"
    return {
        **params,
        "fields": ",".join(FIELDS[kind]),
        "where": predicate(kind, {} if where is None else where),
        "offset": integer(offset, 0),
        "limit": integer(limit, 1),
    }


def batch(rows):
    valid(
        isinstance(rows, list) and rows and all(isinstance(r, dict) for r in rows),
        "Expected a nonempty batch of records",
    )
    return rows


def create_rows(path, kind, rows):
    valid(kind in ("track", "arc"), "Only tracks and arcs support row creation")
    encoded = []
    records = batch(rows)
    # RowsCore.pas:941,1066-1072 sorts string IDs before RowsCreate.pas:1888-1948 emits addresses.
    width = len(str(len(records)))
    for i, row in enumerate(records, 1):
        valid(row.keys() == {*GEOMETRY[kind], "layer", "net"}, "Incomplete or unknown creation fields")
        encoded.append(predicate(kind, {"id": f"{i:0{width}d}", **row}))
    return {**row_params(kind), "rows": "~~".join(encoded)}


def write_rows(path, kind, rows):
    valid(isinstance(kind, str) and kind in WRITABLE, "Unsupported PCB write kind")
    params = row_params(kind)
    encoded = []
    for row in batch(rows):
        valid(
            row.keys() == {"id", "old", "changes"}
            and isinstance(row["old"], dict)
            and row["old"]
            and isinstance(row["changes"], dict)
            and row["changes"]
            and row["changes"].keys() <= WRITABLE[kind],
            "A row write requires an address, old-value guards and writable changes",
        )
        encoded.append(
            "`".join(
                [
                    f"id={cell(kind, 'id', row['id'])}",
                    *(f"?{k}={cell(kind, k, v)}" for k, v in row["old"].items()),
                    predicate(kind, row["changes"]),
                ]
            )
        )
    return {**params, "rows": "~~".join(encoded), "undo": True, "verify": True}


def delete_rows(path, kind, where):
    valid(
        kind in ("track", "arc")
        and isinstance(where, dict)
        and {"id", "net", "locked"} <= where.keys()
        and where["locked"] is False,
        "Deletion requires a live track or arc address, net and unlocked guard",
    )
    return {**row_params(kind), "where": predicate(kind, where)}


def mils(n):
    integer(n)
    whole, fraction = divmod(abs(n), 10000)
    return f"{'-' if n < 0 else ''}{whole}.{fraction:04d}"


def vias(path, rows):
    encoded = []
    keys = ("x", "y", "size", "hole_size", "low_layer", "high_layer", "net")
    for row in batch(rows):
        valid(set(keys) == row.keys(), "A via requires coordinates, dimensions, span and net")
        values = [mils(row[k]) for k in keys[:4]] + [atom(row[k]) for k in keys[4:]]
        valid(
            0 < row["hole_size"] < row["size"] and values[4].casefold() != values[5].casefold(),
            "Invalid via drill, diameter or span",
        )
        encoded.append(",".join(values))
    return {"board_path": path, "vias": "|".join(encoded)}


SECTIONS = {
    "board": "file origin outline layers mech_layers split_planes",
    "stamp": "file loop serial counts parts",
    "pads": "pads count offset more",
    "copper": "copper count offset more",
    "components": "components",
    "rules": "rules typed rooms",
    "classes": "net_classes diff_pairs",
}


def layout(path, section, offset=0, limit=1500):
    valid(section in SECTIONS, "Unknown layout-model section")
    return {"section": section, "offset": integer(offset, 0), "limit": integer(limit, 1)}


def dominant(path, object1, rule_name=None, rule_kind=None, object2=None):
    valid((rule_name is None) != (rule_kind is None), "Supply a rule name or a rule kind")
    params = {"object1": native_name(object1)}
    if object2 is not None:
        params["object2"] = native_name(object2)
    if rule_name is None:
        params["rule_kind"] = integer(rule_kind, 0)
    else:
        params["rule_name"] = native_name(rule_name)
    return params


def walk(path, component, pad):
    return {
        "object_type": "pad",
        "filter": f"Component={atom(component)}|Name={atom(pad)}",
        "include_objects": True,
        "select": False,
        "clear_selection": False,
        "max": 20000,
    }


def copy_as(path, destination):
    target = board_path(destination)
    valid(not same_path(target, path), "Copy destination equals the bound board")
    return {"board_path": path, "target_path": target, "backup_path": target + ".bak"}


class Reopen(Enum):
    OPEN = auto()
    ACTIVATE = auto()
    DISCARD_CLOSE = auto()
    CLAIM_NAMED = auto()
    RELEASE_NAMED = auto()


@dataclass(frozen=True)
class Verb:
    wire: str
    build: Callable
    response: str
    keys: str
    source: str
    upstream_only: str = ""
    target: str = "focused"
    effect: str = "read"
    units: str = "none"
    timeout: int = 30


def empty(path):
    return {}


def file(path):
    return {"file_path": path}


# Response field types are checked by the adapter. Inventory citations for each entry in docs/ADAPTER_ABI.md.
def entry(wire, response, build=empty, *, keys, source, **kwargs):
    return Verb(wire, build, response, keys, source, **kwargs)


_VERBS = [
    entry(
        "application.ping",
        "pong protocol_version script_version altium_version workspace_dir",
        target="session",
        keys="",
        source="Application.pas:7-69",
    ),
    entry(
        "application.get_open_documents", "[]", target="session", keys="", source="Application.pas:127-197"
    ),
    entry(
        "application.get_active_document",
        "",
        lambda path: {"front": True},
        target="session",
        keys="front",
        source="Application.pas:199-283, src/eda_agent/bridge/altium_bridge.py:862-866",
    ),  # {} when no editor document
    entry(
        "pcb.focus_board",
        "focused board",
        lambda p: {"board_path": p},
        target="loaded",
        effect="write",
        keys="board_path",
        source="PCB.pas:18691-18725",
    ),
    entry(
        "pcb.get_layout_model",
        "section units coord_per_mil",
        layout,
        units="coord",
        timeout=120,
        keys="section offset limit",
        upstream_only="kinds layer trace selected",
        source="PCB.pas:29986-30069",
    ),
    entry("pcb.get_design_rules", "rules count board_path", units="mixed", keys="", source="PCB.pas:533-638"),
    entry(
        "pcb.get_rule_properties",
        "name rule_kind enabled priority descriptor",
        lambda p, name: {"name": native_name(name)},
        units="mixed",
        keys="name",
        source="PCB.pas:1375-1438",
    ),
    entry(
        "pcb.find_dominant_rule",
        "found rule_kind",
        dominant,
        keys="object1 ?object2 ?rule_name ?rule_kind",
        source="PCB.pas:24158-24220",
    ),
    entry("pcb.get_drill_pairs", "pairs count", keys="", source="PCB.pas:24586-24611"),
    entry("pcb.get_differential_pairs", "pairs count", units="mil", keys="", source="PCB.pas:19466-19586"),
    entry("pcb.get_diff_pair_rules", "diff_pair_rules count", keys="", source="PCB.pas:13075-13121"),
    entry("pcb.get_room_rules", "room_rules count", units="mil", keys="", source="PCB.pas:15187-15257"),
    entry(
        "pcb.layer_info",
        "board_path library electrical_layers names",
        keys="",
        upstream_only="names used_layers",
        source="PCB.pas:8758-8869",
    ),
    entry(
        "pcb.get_layer_stackup",
        "layers layer_count board_name",
        units="mil",
        keys="",
        source="PCB.pas:7101-7177",
    ),
    entry(
        "rows.read_rows",
        "fields rows count offset more",
        read_rows,
        units="coord",
        keys="doc kind fields where offset limit ?units ?poured",
        upstream_only="net owner designator pattern layer bounds profile",
        source="Rows.pas:105-120, RowsPcb.pas:56-69,1191-1224, RowsPadVia.pas:1975-2010",
    ),
    entry(
        "rows.create_rows",
        "rows created failed ids",
        create_rows,
        effect="write",
        units="coord",
        keys="doc kind rows",
        upstream_only="rows_file table_file profile",
        source="Rows.pas:193-210, RowsCreate.pas:1781-1818, RowsCore.pas:734-740,1376-1389",
    ),
    entry(
        "rows.write_rows",
        "rows written failed results",
        write_rows,
        effect="write",
        units="coord",
        keys="doc kind rows undo verify ?units",
        upstream_only="net owner designator pattern poured layer bounds rows_file table_file profile",
        source="Rows.pas:134-178, RowsPcb.pas:1315-1350, RowsPadVia.pas:2118-2150, RowsCore.pas:734-740,1376-1389",
    ),
    entry(
        "rows.delete_rows",
        "matched removed left",
        delete_rows,
        effect="write",
        units="coord",
        keys="doc kind where",
        upstream_only="net owner designator pattern poured layer bounds all profile",
        source="Rows.pas:211-228, RowsCreate.pas:1957-2017",
    ),
    entry(
        "pcb.place_vias",
        "placed failed unknown_layers unknown_nets",
        vias,
        effect="write",
        units="mil text",
        keys="board_path vias",
        source="PCB.pas:6358-6366,10758-10927",
    ),
    entry(
        "pcb.run_drc",
        "mode board_path drc_triggered drc_confirmed batch_returned report_present report_path violation_count violations",
        lambda p: {"allow_modal": False},
        effect="write",
        timeout=120,
        keys="allow_modal",
        source="PCB.pas:3178-3249",
    ),
    entry(
        "pcb.get_unrouted_nets",
        "unrouted_nets net_count total_unrouted reanalyzed",
        lambda p: {"reanalyze": True},
        effect="write",
        keys="reanalyze",
        source="PCB.pas:13753-13838",
    ),
    entry(
        "pcb.connected_copper",
        "total capped nets objects",
        walk,
        units="mil",
        timeout=120,
        keys="object_type filter max include_objects select clear_selection",
        source="PCB.pas:14714-14755,14861-14892",
    ),
    entry(
        "application.get_edited_documents",
        "documents lost journal journal_write_failures",
        file,
        keys="file_path",
        upstream_only="project_path",
        source="Application.pas:2012-2048",
    ),
    entry(
        "application.save_document",
        "file_path saved was_modified reason",
        file,
        effect="write",
        timeout=60,
        keys="file_path",
        source="Application.pas:1286-1339",
    ),
    entry(
        "application.close_document",
        "file_path closed discarded project_may_hold_edit",
        lambda p: {**file(p), "discard": False},
        effect="write",
        timeout=120,
        keys="file_path discard",
        source="Application.pas:333-394",
    ),
    entry(
        "pcb.save_copy_as",
        "source target target_existed written backup open_board_path",
        copy_as,
        effect="write",
        timeout=120,
        keys="board_path target_path ?backup_path",
        upstream_only="check_only",
        source="PCB.pas:9686-9711,30115-30228",
    ),
    entry(
        "application.exit_active_command",
        "pcb_post_process sch_post_process dirty_before dirty_after",
        effect="write",
        keys="",
        source="Application.pas:1538-1581",
    ),
    entry(
        "application.document_owners",
        "documents session",
        target="session",
        keys="",
        source="Application.pas:1714-1747",
    ),
    entry(
        "application.claim_document",
        "document session previous_owner",
        file,
        effect="write",
        keys="file_path",
        source="Application.pas:1750-1771",
    ),
    entry(
        "application.release_document",
        "released session",
        file,
        effect="write",
        keys="file_path",
        source="Application.pas:1902-1950",
    ),
]
ABI = {v.wire: v for v in _VERBS}
# Enum keys have no string equivalent. Only reopen() issues these fixed calls.
ABI[Reopen.OPEN] = entry(
    "application.run_process",
    "success",
    lambda p: {
        "process_name": "WorkspaceManager:OpenObject",
        "parameters": f"ObjectKind=Document|FileName={p}",
    },
    target="closed",
    effect="write",
    keys="process_name parameters",
    source="Application.pas:396-442",
)
ABI[Reopen.ACTIVATE] = entry(
    "application.set_active_document",
    "success file_path",
    file,
    target="loaded",
    effect="write",
    keys="file_path",
    upstream_only="project_path",
    source="Application.pas:1004-1099",
)

# Private restore profile. Public close() cannot accept a discard flag.
ABI[Reopen.DISCARD_CLOSE] = entry(
    "application.close_document",
    "file_path closed discarded project_may_hold_edit",
    lambda p: {**file(p), "discard": True},
    effect="write",
    timeout=120,
    keys="file_path discard",
    source="Application.pas:333-394",
)

# Ownership is indexed by the supplied path even when the editor has closed
# it. These two fixed profiles cover the close/replace/open recovery window.
ABI[Reopen.CLAIM_NAMED] = replace(ABI["application.claim_document"], target="session")
ABI[Reopen.RELEASE_NAMED] = replace(ABI["application.release_document"], target="session")
