"""Independent layout and PCB-row wire projections of in-memory Altium primitives."""

from collections import Counter
from copy import deepcopy
from itertools import count
from dataclasses import dataclass
import hashlib
import math
from html import escape
import ntpath
from pathlib import PureWindowsPath

from ..geometry import Solid, expand, half, near, point_segment, stroke, touches
from ..shapes import pad_face, contour_face
from .native_geometry import loop

from ..storage import canonical, strict_loads
from .document_files import DocumentFiles
import json
import re

from .abi import GEOMETRY
from .fake_wire import FakeCommandError


def layout_number(value):
    # altium_scripts/EdaAiUtils.pas:96-137, FloatToStr general format (15 significant digits).
    return json.loads(format(value, ".15g"))


def rows_angle(degrees):
    # altium_scripts/EdaAiRowsCore.pas:36-39, altium_scripts/EdaAiRowsPcb.pas:289-292.
    return round(degrees * 10000.0)


def size_on_layer(via, layer):
    # altium_scripts/EdaAiPCB.pas:3176-3194, altium_scripts/EdaAiRowsPadVia.pas:142-154,176-180.
    if layer == "BottomLayer":
        default = via["size_bottom"]
    elif layer.startswith("MidLayer"):
        default = via["size_mid"]
    else:
        default = via["size"]
    return via.get("layer_sizes", {}).get(layer, default)


def layout_primitive(kind, obj, layers):
    # altium_scripts/EdaAiPCB.pas:3127-3194. A child may have an empty net even
    # while its parent polygon names the net. Layout reports angles in degrees.
    out = dict(
        k=kind,
        layer=obj.get("layer", "MultiLayer"),
        net=obj["net"],
        comp=obj["designator"],
        keepout=obj["keepout"],
        in_polygon=obj["poured"],
        pour=obj.get("pour", ""),
        pour_net=obj.get("pour_net", ""),
    )
    if kind == "track":
        out["v"] = [obj[k] for k in ("x1", "y1", "x2", "y2", "width")]
    elif kind == "arc":
        out["v"] = [
            obj["cx"],
            obj["cy"],
            obj["radius"],
            layout_number(obj["start_angle"]),
            layout_number(obj["end_angle"]),
            obj["width"],
        ]
    else:
        low, high = obj["low_layer"], obj["high_layer"]
        ids = [l["id"] for l in sorted(layers, key=lambda l: l["order"])]
        sizes = []
        if low in ids and high in ids:
            a, b = sorted((ids.index(low), ids.index(high)))
            signals = {l["id"] for l in layers if l["kind"] == "signal"}
            sizes = [[layer, size_on_layer(obj, layer)] for layer in ids[a : b + 1] if layer in signals]
        out.update(
            v=[obj["x"], obj["y"], obj["size"], obj["hole"]],
            low=low,
            high=high,
            sizes=sizes,
            tent=obj.get("tent", [False, False]),
            from_hole=obj.get("from_hole", False),
            mask=obj.get("mask"),
        )
    return out


def layout_copper(sections, objects):
    # altium_scripts/EdaAiPCB.pas:3016-3040 walks these kinds across AllLayers.
    copper = list(sections.get("copper", []))
    for kind in ("track", "arc", "via"):
        copper.extend(
            layout_primitive(kind, obj, sections["board"]["layers"]) for obj in objects[kind].values()
        )
    return copper


def pcb_row(kind, obj):
    # altium_scripts/EdaAiRowsPcb.pas:201-223,279-292. Unlike LmCopperSection,
    # rows resolve polygon nets and quantize arc angles from the native Double.
    row = dict(obj)
    if kind in ("track", "arc") and obj["poured"] and not obj["net"]:
        row["net"] = obj.get("pour_net", "")
    if kind == "arc":
        for k in ("start_angle", "end_angle"):
            row[k] = rows_angle(obj[k])
    if kind == "via":
        row["size"] = size_on_layer(obj, "TopLayer")
        row["size_bottom"] = size_on_layer(obj, "BottomLayer")
    return row


def component_text(components):
    # altium_scripts/EdaAiRowsPcb.pas:23-30,306-348,915-933. Each component owns
    # a designator and a comment, including when the underlying value is empty.
    for comp in components:
        for i, (role, text, shown) in enumerate(
            (("designator", ".Designator", comp["ref"]), ("comment", ".Comment", comp["comment"]))
        ):
            x, y = comp["x"], comp["y"] + (i + 1) * 12000
            yield dict(
                role=role,
                designator=comp["ref"],
                owner="component",
                layer="BottomOverlay" if comp["layer"] == "BottomLayer" else "TopOverlay",
                text=text,
                shown=shown,
                left=x,
                bottom=y,
                right=x + 15000,
                top=y + 8000,
            )


def primitive_counts(sections, objects):
    # altium_scripts/EdaAiPCB.pas:3561-3575 reads the counter, independently of paging.
    counts = Counter(obj["k"] for obj in sections.get("copper", []))
    counts.update({kind: len(objects[kind]) for kind in ("track", "arc", "via", "text")})
    counts.update(pad=len(sections["pads"]), component=len(sections["components"]["components"]))
    return [
        counts[k] for k in ("track", "arc", "via", "pad", "region", "fill", "polygon", "component", "text")
    ]


# altium_scripts/EdaAiUtils.pas:709-786,1013-1106. Canonical tokens precede stack and mechanical aliases.
CANONICAL_LAYERS = {
    token.upper(): token
    for token in (
        "TopLayer",
        "BottomLayer",
        "MultiLayer",
        "KeepOutLayer",
        "DrillGuide",
        "DrillDrawing",
        *(side + suffix for side in ("Top", "Bottom") for suffix in ("Overlay", "Paste", "Solder")),
        *("MidLayer" + str(i) for i in range(1, 31)),
        *("InternalPlane" + str(i) for i in range(1, 17)),
    )
}


def resolve_layer(board, name):
    key = name.strip().replace(" ", "").upper()
    if key in CANONICAL_LAYERS:
        return CANONICAL_LAYERS[key]
    mech = re.fullmatch(r"MECH(?:ANICAL)?([0-9]{1,4})", key)
    if mech and 1 <= int(mech[1]) <= 1024:
        return "Mechanical" + str(int(mech[1]))
    for layer in [*board["layers"], *board["mech_layers"]]:
        if layer["name"].strip().replace(" ", "").upper() == key:
            return layer["id"]
    return None


def layer_user_name(board, token):
    # altium_scripts/EdaAiRowsCore.pas:1065-1082 returns the stack layer name or empty on a missing entry.
    return next(
        (layer["name"] for layer in [*board["layers"], *board["mech_layers"]] if layer["id"] == token),
        "",
    )


def board_walk(peer, kind):
    # altium_scripts/EdaAiRowsPcb.pas:984-1018 traverses the board's First/NextPCBObject.
    # Dict iteration represents that opaque order, independent of live IDs.
    # altium_scripts/EdaAiRowsPadVia.pas:939-967,1098-1114 also suppresses repeated via addresses.
    seen = set()
    for key, obj in peer.rows[kind].items():
        if kind == "via":
            if obj["id"] in seen:
                continue
            seen.add(obj["id"])
        yield key, obj


def read_copper_rows(peer, kind, params, predicate):
    # altium_scripts/EdaAiRowsPcb.pas:720-752,1153-1165; altium_scripts/EdaAiRowsPadVia.pas:1198-1246.
    # Apply where and page offsets in walk order. Field order comes from the request.
    fields = params["fields"].split(",")
    offset, limit = params["offset"], params["limit"]
    rows = []
    scanned = matched = 0
    more = False
    for _, obj in board_walk(peer, kind):
        scanned += 1
        if kind != "via" and obj["poured"] and params.get("poured") != "include":
            continue
        row = pcb_row(kind, obj)
        if not predicate(row):
            continue
        matched += 1
        if matched <= offset:
            continue
        if len(rows) == limit:
            more = True
            break
        rows.append([row[k] for k in fields])
    if kind == "via":
        # The via collector runs to completion before its separate paging pass.
        scanned = len({obj["id"] for obj in peer.rows[kind].values()})
    return dict(
        doc="pcb",
        kind=kind,
        fields=fields,
        rows=rows,
        count=len(rows),
        offset=offset,
        more=more,
        units="coord",
        scanned=scanned,
    )


def place_vias(peer, payload, fault):
    # altium_scripts/EdaAiPCB.pas:1300-1376 checks each record independently; an unknown name skips it.
    lines = payload.split("|")
    placed, bad_layers, bad_nets = 0, [], []
    board = peer.sections["board"]
    for i, line in enumerate(lines):
        x, y, size, hole, low, high, net = line.split(",")
        low_id, high_id = resolve_layer(board, low), resolve_layer(board, high)
        if low_id is None or high_id is None:
            bad_layers.append(low + "/" + high)
        elif net not in peer.nets:
            bad_nets.append(net)
        elif fault != "partial" or i != len(lines) - 1:
            # altium_scripts/EdaAiUtils.pas:9-12 and altium_scripts/EdaAiPCB.pas:1300-1303,1350-1353 use Round(Double * 10000).
            dims = [round(float(v) * 10000) for v in (x, y, size, hole)]
            peer._put(
                "via",
                dict(zip(("x", "y", "size", "hole"), dims), low_layer=low_id, high_layer=high_id, net=net),
            )
            placed += 1
    return dict(
        placed=placed,
        failed=len(lines) - placed,
        unknown_nets=", ".join(dict.fromkeys(bad_nets)),
        unknown_layers=", ".join(dict.fromkeys(bad_layers)),
    )


def row_changes(kind, row):
    # altium_scripts/EdaAiRowsPcb.pas:565-601 and altium_scripts/EdaAiRowsCore.pas:36-43.
    result = {
        k: int(v) if k in GEOMETRY[kind] else v for k, v in row.items() if k != "id" and not k.startswith("?")
    }
    if kind == "arc":
        for k in result.keys() & {"start_angle", "end_angle"}:
            result[k] /= 10000
    return result


def create_copper_rows(peer, kind, rows, fault):
    # altium_scripts/EdaAiRowsCreate.pas:49-111 resolves the batch's nets and layers first.
    # altium_scripts/EdaAiRowsCore.pas:670,694-708,795-801 reindexes by string ID;
    # altium_scripts/EdaAiRowsCreate.pas:118-122,156-178 creates and emits addresses in that order.
    rows = sorted(rows, key=lambda row: row["id"].casefold())
    board = peer.sections["board"]
    nets = {net.upper(): net for net in peer.nets}
    if any(row["net"].upper() not in nets or resolve_layer(board, row["layer"]) is None for row in rows):
        raise FakeCommandError("ROWS_REFUSED", "Unknown net or layer; nothing was created")
    ids, notes, failed = [], [], 0
    for i, row in enumerate(rows):
        changes = row_changes(kind, row)
        changes["net"] = nets[row["net"].upper()]
        changes["layer"] = resolve_layer(board, row["layer"])
        last = i == len(rows) - 1
        # altium_scripts/EdaAiRowsCreate.pas:117-179. A failed setter still reaches AddPCBObject.
        if last and fault == "partial":
            ids.append("-")
            failed += 1
            notes.append("row " + row["id"] + ": raised;")
            continue
        if last and fault == "setter_failure":
            changes["width"] = 1
            failed += 1
            notes.append("row " + row["id"] + ": width was not written;")
        ids.append(peer._put(kind, changes))
    return dict(
        doc="pcb",
        kind=kind,
        rows=len(rows),
        created=len(rows) - failed,
        failed=failed,
        ids=ids,
        results=[],
        note="".join(notes),
    )


def delete_copper_rows(peer, kind, predicate, fault):
    # altium_scripts/EdaAiRowsCreate.pas:237-292 removes the collected list in walk order, then walks
    # again and returns only counts. This profile uses the board route (altium_scripts/EdaAiRowsPcb.pas:173-181).
    table = peer.rows[kind]

    def matching():
        return [
            key
            for key, obj in board_walk(peer, kind)
            if obj["owner"] == "free" and not obj["poured"] and predicate(pcb_row(kind, obj))
        ]

    matches = matching()
    for key in matches[: len(matches) - int(bool(matches) and fault == "partial")]:
        del table[key]
    left = len(matching())
    peer.modified |= len(matches) > left
    return dict(
        doc="pcb", kind=kind, matched=len(matches), removed=len(matches) - left, left=left, route="board"
    )


def write_copper_rows(peer, kind, rows, fault, matches):
    board = peer.sections["board"]
    requested = {row["id"]: row for row in rows}
    # altium_scripts/EdaAiRowsPcb.pas:1259-1283 preflights all setter layer names before the find walk.
    for address in sorted(requested):
        row = requested[address]
        if "layer" in row and resolve_layer(board, row["layer"]) is None:
            raise FakeCommandError(
                "BAD_VALUE", f'row {address}: no layer named "{row["layer"]}"; nothing was changed'
            )
    # altium_scripts/EdaAiRowsPcb.pas:166,645,702-715,1290-1312,1344-1352,1416 emits Found order.
    # altium_scripts/EdaAiRowsPadVia.pas:1334-1355,1381-1392,1417-1420 joins Matches to Ids the same way.
    found = {}
    repeats = 0
    for _, obj in board_walk(peer, kind):
        if kind != "via" and obj["poured"]:
            continue
        address = obj["id"]
        if address in requested:
            if address in found:
                repeats += 1
                continue
            found[address] = obj
            if len(found) == len(requested):
                break
    if found.keys() != requested.keys():
        raise FakeCommandError("ROWS_REFUSED", "Row address missing from scope; nothing was changed")
    for address, obj in found.items():
        row = requested[address]
        old = {k[1:]: v for k, v in row.items() if k.startswith("?")}
        current = pcb_row(kind, obj)
        if "layer" in old:
            old["layer"] = resolve_layer(board, old["layer"]) or ""
        # altium_scripts/EdaAiRowsPcb.pas:73-78,193-199 compares guards modulo a complete turn.
        for key in ("start_angle", "end_angle"):
            if key in old and key in current and (int(old[key]) - current[key]) % 3600000 == 0:
                old[key] = str(current[key])
        if not matches(current, old):
            raise FakeCommandError("ROWS_REFUSED", "Row address or old-value guard differs")
    results = []
    for i, (address, obj) in enumerate(found.items()):
        row = requested[address]
        changes = row_changes(kind, row)
        # altium_scripts/EdaAiRowsPcb.pas:1354-1420 attempts each setter, increments written even if verify fails.
        ok = fault not in ("partial", "setter_failure") or i != len(rows) - 1
        fields = list(changes)
        if not ok:
            changes.pop(fields[-1])
        if kind == "via":
            # altium_scripts/EdaAiRowsPadVia.pas:431-448 addresses the top/bottom cells on a full stack.
            if "layer_sizes" in obj:
                if "size" in changes:
                    obj["layer_sizes"]["TopLayer"] = changes.pop("size")
                if "size_bottom" in changes:
                    obj["layer_sizes"]["BottomLayer"] = changes["size_bottom"]
            elif "size" in changes:
                changes.setdefault("size_mid", changes["size"])
                changes.setdefault("size_bottom", changes["size"])
        if "layer" in changes:
            changes["layer"] = resolve_layer(board, changes["layer"])
            obj["layer_name"] = layer_user_name(board, changes["layer"])
        obj.update(changes)
        peer.modified |= bool(changes)
        observed = pcb_row(kind, obj)
        results.append(dict(id=row["id"], ok=ok, **{k: observed[k] for k in fields}))
    return dict(
        doc="pcb",
        kind=kind,
        rows=len(rows),
        written=len(results),
        failed=sum(not r["ok"] for r in results),
        results=results,
        repeats=repeats,
        note="",
    )


class FakeDocumentFiles(DocumentFiles):
    """Contract peer's disk images include saved layout/rules and editor rows."""

    canonical_path = staticmethod(ntpath.normpath)  # Paths in the synthetic disk have no OS aliases.

    def __init__(self, peer):
        self.peer = peer
        self.fault_plan = None
        self.report_html = None
        self.report_revision = 0
        self.context = {}
        self.age = {}
        self.file_age_tick = count(1).__next__  # Each tick represents two seconds.
        self.destinations = {}
        self.store(peer.path, self.image())

    def report_metadata(self, workspace):
        if self.report_html is not None:
            return dict(mtime_ns=self.report_revision, size=len(self.report_html))
        return None

    def read_report(self, workspace):
        if self.report_html is None:
            raise FileNotFoundError("No contract batch report")
        return self.report_html

    def image(self):
        return deepcopy(dict(rows=self.peer.rows, sections=self.peer.sections, probes=self.peer.probes))

    def saved(self, path):
        key = ntpath.normcase(path)
        return {**self.context[key], "rows": self.peer.disk[key]}

    def store(self, path, image):
        key = ntpath.normcase(path)
        if key in self.destinations and self.fault_plan:
            self.fault_plan.checkpoint_write()
        self.peer.disk[key] = deepcopy(image["rows"])
        self.context[key] = deepcopy({k: image[k] for k in ("sections", "probes")})
        self.age[key] = self.file_age_tick() * 2
        if key in self.destinations:
            self.destinations[key].write_bytes(canonical(image))

    def wire_path(self, local):
        wire = str(PureWindowsPath("Z:/").joinpath(*local.parts[1:]))
        self.destinations[ntpath.normcase(wire)] = local
        return wire

    def disk(self, board):
        data = canonical(self.saved(board))
        return dict(
            size=len(data),
            sha256=hashlib.sha256(data).hexdigest(),
            mtime_ns=self.age[ntpath.normcase(board)] * 10**9,
        )

    def replace(self, board, checkpoint, backup, expected):
        with backup.open("xb") as dest:
            dest.write(canonical(self.saved(board)))
        data = checkpoint.read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("Changed checkpoint")
        self.store(board, strict_loads(data))


def document_command(peer, wire, p):
    path, files = peer.path, peer.document_files
    if wire == "application.get_edited_documents":
        # altium_scripts/EdaAiApplication.pas:924-954,973-1009. Journal contains E and lost entries.
        age = files.age[ntpath.normcase(path)]
        entry = dict(
            file_path=path,
            projects=[],
            last_edit="contract",
            last_command="contract",
            session="fake",
            file_age_then=age,
            file_age_now=age,
            open=peer.loaded,
            note="",
        )
        return dict(
            documents=[entry] if peer.modified else [],
            lost=[],
            journal="contract",
            journal_write_failures=0,
        )
    if wire == "application.save_document":
        # altium_scripts/EdaAiApplication.pas:692-745. Saved requires a strictly newer FileAge.
        was, old = peer.modified, files.age[ntpath.normcase(path)]
        files.store(path, files.image())
        saved = files.age[ntpath.normcase(path)] > old
        peer.modified = was and not saved
        return dict(
            file_path=path,
            saved=saved,
            was_modified=was,
            reason="" if saved else "File did not get newer",
        )
    if wire == "application.close_document":
        # altium_scripts/EdaAiApplication.pas:292-353. KeptByProject is a SchDoc-only exception.
        if peer.modified and not p["discard"]:
            raise FakeCommandError("MODIFIED", "Document has unsaved changes")
        discarded = p["discard"] and peer.modified
        peer.loaded, peer.focus, peer.modified = False, "", False
        return dict(file_path=path, closed=True, discarded=discarded, project_may_hold_edit=False)
    if wire == "application.run_process":
        # adapter.py reopen; altium_scripts/EdaAiApplication.pas:355-375. Reload from disk.
        image = deepcopy(files.saved(path))
        peer.sections, peer.probes = image["sections"], image["probes"]
        peer.rows = {kind: {} for kind in image["rows"]}
        for kind, rows in image["rows"].items():
            for row in rows.values():
                peer._put(kind, row)
        peer.modified, peer.loaded = False, True
        return {"success": True}
    if wire == "application.set_active_document":
        # altium_scripts/EdaAiApplication.pas:595-690, adapter.py reopen.
        peer.focus = path
        return dict(success=True, file_path=path)
    if wire == "pcb.save_copy_as":
        # altium_scripts/EdaAiPCB.pas:3732-3845. Save under a temporary filename, restore live
        # filename and dirty flag, compare FileAge and report an actual backup.
        target = p["target_path"]
        key = ntpath.normcase(target)
        existed, old = peer.file_exists(target), files.age.get(key, -1)
        backup = p.get("backup_path", "") if existed else ""
        if backup:
            files.store(backup, files.saved(target))
        files.store(target, files.image())
        return dict(
            source=path,
            target=target,
            target_existed=existed,
            written=files.age[key] != old,
            backup=backup,
            open_board_path=path,
        )
    if wire == "application.document_owners":
        # altium_scripts/EdaAiApplication.pas:792-825; altium_scripts/EdaAiMain.pas. A fresh claim is held for ten minutes.
        owners = (
            [
                dict(
                    document=path.upper(),
                    session=peer.owner,
                    held=True,
                    yours=peer.owner == "fake",
                    last_command="claimed",
                    seconds_since_write=0,
                )
            ]
            if peer.owner
            else []
        )
        return dict(documents=owners, session="fake", idle_release_seconds=600)
    if wire == "application.claim_document":
        # altium_scripts/EdaAiApplication.pas:827-848. Claim replaces any previous owner.
        old, peer.owner = peer.owner, "fake"
        return dict(document=path, session="fake", previous_owner=old)
    if wire == "application.release_document":
        # altium_scripts/EdaAiApplication.pas:874-922. A foreign owner's claim stays intact.
        if peer.owner and peer.owner != "fake":
            raise FakeCommandError("NOT_YOURS", "Document belongs to another session")
        old, peer.owner = peer.owner, ""
        return dict(released=[path.upper()] if old else [], session="fake")
    if wire == "application.exit_active_command":
        # altium_scripts/EdaAiApplication.pas:747-790. PostProcess unwinds the editor, without saving.
        return dict(
            pcb_post_process=True,
            sch_post_process=True,
            dirty_before=int(peer.modified),
            dirty_after=int(peer.modified),
        )
    return None


FAKE_WORKSPACE = r"C:\contract"


def batch_drc(peer):
    # altium_scripts/EdaAiPCB.pas:583-689,781-803. The shared HTML can survive a failed deletion.
    # The simulator emits the summary and rule tables read by the batch report parser.
    spec = peer.drc_runs.popleft() if peer.drc_runs else {}
    files = peer.document_files
    markers = spec.get("violations", [])
    sheet = peer.sections["rules"]["rules"]
    checked = spec.get("checked", [r["name"] for r in sheet if r["enabled"]])
    if not spec.get("stale"):
        if not spec.get("confirmed", True):
            files.report_html = None
        else:

            def row(prefix, k, v):
                return (
                    f'<tr><td class="{prefix}1">{escape(k)}</td><td class="{prefix}2"></td>'
                    f'<td class="{prefix}3">{escape(str(v))}</td></tr>'
                )

            page = [
                '<html><head><meta name="eda-ai-agent-backend" content="contract_fake"></head><table>',
                row("front_matter_column", "Filename:", spec.get("board_path", peer.path)),
                "</table><table>",
                row("DRC_summary_header_col", "Warnings:", spec.get("warnings", 0)),
                row("DRC_summary_header_col", "Rule Violations:", len(markers)),
            ]
            if "waived" in spec:
                page.append(row("DRC_summary_header_col", "Waived Violations:", spec["waived"]))
            page.append(
                '</table><table><tr><th class="column1">Rule Violations</th><th class="column2">Count</th></tr>'
            )
            counts = Counter(m.get("rule") for m in markers)
            rows = [(r["descriptor"], counts[r["name"]]) for r in sheet if r["name"] in checked]
            for name, value in [*rows, ("Total", sum(n for _, n in rows))]:
                page.append(
                    f'<tr><td class="column1">{escape(name)}</td><td class="column2">{value}</td></tr>'
                )
            page.append("</table>")
            if "limit" in spec:
                page.append(f"More than {spec['limit']} violations detected, DRC was stopped")
            page.append("</html>")
            files.report_revision += 1
            files.report_html = spec.get("html", "".join(page).encode())
    present = files.report_html is not None
    return dict(
        mode="batch",
        board_path=peer.path,
        drc_triggered=True,
        drc_confirmed=present,
        batch_returned=spec.get("batch_returned", present and not spec.get("stale")),
        report_present=present,
        report_path=ntpath.join(FAKE_WORKSPACE, "eda_ai_drc_batch_report.html"),
        violation_count=len(markers),
        violations=markers[:100],
    )


def unrouted_nets(peer):
    # altium_scripts/EdaAiPCB.pas:1427-1548. Only nets with existing connection objects enter reanalysis.
    rows = []
    for net in list(peer.ratsnest):
        if peer.ratsnest[net]:
            seen = set()
            islands = 0
            for p in peer.sections["pads"]:
                if p["net"] != net:
                    continue
                seed = f"Component={p['comp']}|Name={p['name']}"
                walk = copper_walk(peer, dict(filter=seed, max=20000))
                if walk["capped"]:
                    raise FakeCommandError("UNSUPPORTED_MODEL", "Incomplete contract ratsnest model")
                first = tuple(walk["objects"][0].items())
                if first not in seen:
                    islands += 1
                    seen.update(tuple(o.items()) for o in walk["objects"] if o["kind"] == "pad")
            peer.ratsnest[net] = max(0, islands - 1)
            if peer.ratsnest[net]:
                rows.append(dict(net=net, unrouted_connections=peer.ratsnest[net]))
    return dict(
        unrouted_nets=rows,
        net_count=len(rows),
        total_unrouted=sum(r["unrouted_connections"] for r in rows),
        reanalyzed=True,
    )


@dataclass
class Stroke:
    """Round-ended line or circular arc in the synthetic solid-copper model."""

    kind: str
    layer: str
    net: str
    ends: tuple
    half_width: float
    seed: str = ""
    arc: dict | None = None
    mask_margin: float = 0

    land: Solid | None = None

    def at(self, angle):
        a = math.radians(angle)
        return (
            self.arc["cx"] + self.arc["radius"] * math.cos(a),
            self.arc["cy"] + self.arc["radius"] * math.sin(a),
        )

    def includes(self, angle):
        start = self.arc["start_angle"]
        sweep = (self.arc["end_angle"] - start) % 360
        return not sweep or (angle - start) % 360 <= sweep

    def angle(self, point):
        return math.degrees(math.atan2(point[1] - self.arc["cy"], point[0] - self.arc["cx"]))

    def distance(self, point):
        if not self.arc:
            return point_segment(point, *self.ends)
        if self.includes(self.angle(point)):
            return abs(math.dist(point, (self.arc["cx"], self.arc["cy"])) - self.arc["radius"])
        return min(math.dist(point, p) for p in self.ends)

    def row(self):
        points = list(self.ends)
        if self.arc:
            points.extend(self.at(a) for a in (0, 90, 180, 270) if self.includes(a))
        xs, ys = zip(*points)
        # altium_scripts/EdaAiPCB.pas:1709-1714 emits BoundingRectangle, including the mask on pads/vias
        # (altium_scripts/EdaAiUtils.pas). PrimPrimDistance uses copper (altium_scripts/EdaAiPCB.pas:1563-1568).
        w = self.half_width + self.mask_margin
        bounds = (min(xs) - w, min(ys) - w, max(xs) + w, max(ys) + w)
        if self.land:
            bounds = expand(self.land.box,self.mask_margin)
        return dict(
            kind=self.kind,
            layer=self.layer,
            net=self.net or "(no net)",
            **dict(
                zip(("left", "bottom", "right", "top"), [layout_number(round(v) / 10000) for v in bounds])
            ),
        )


def strokes_touch(a, b):
    if a.layer != b.layer and "MultiLayer" not in (a.layer, b.layer):
        return False
    if a.land or b.land:
        # altium_scripts/EdaAiPCB.pas:1563-1568 uses PrimPrimDistance on copper, independent of mask.
        if a.arc or b.arc:
            raise FakeCommandError(
                "UNSUPPORTED_MODEL", "Supply walk observations for arc-to-shaped-pad contact"
            )
        return near(
            a.land or stroke(*a.ends, a.half_width), b.land or stroke(*b.ends, b.half_width), contact=True
        )
    margin = a.half_width + b.half_width
    if not a.arc and not b.arc:
        return touches(*a.ends, a.half_width, *b.ends, b.half_width)
    if not a.arc:
        a, b = b, a
    if any(a.distance(p) <= margin for p in b.ends) or any(b.distance(p) <= margin for p in a.ends):
        return True
    center = (a.arc["cx"], a.arc["cy"])
    radius = a.arc["radius"]
    if b.arc:
        # Interior minima lie on the line of centres or at an intersection of the two circles.
        other = (b.arc["cx"], b.arc["cy"])
        angle = a.angle(other)
        angles = [angle, angle + 180]
        d = math.dist(center, other)
        if d:
            cosine = (radius**2 + d**2 - b.arc["radius"] ** 2) / (2 * radius * d)
            if abs(cosine) <= 1:
                offset = math.degrees(math.acos(cosine))
                angles.extend((angle - offset, angle + offset))
    else:
        # Interior extrema have radial direction normal to the line. Also test its circle crossings.
        (x, y), (x1, y1) = b.ends
        dx, dy = x1 - x, y1 - y
        length = math.hypot(dx, dy)
        if not length:
            return False
        normal = math.degrees(math.atan2(dy, dx)) + 90
        angles = [normal, normal + 180]
        dist = ((center[0] - x) * dy - (center[1] - y) * dx) / length
        if abs(dist) <= radius:
            foot_x, foot_y = center[0] - dy * dist / length, center[1] + dx * dist / length
            h = math.sqrt(max(0, radius**2 - dist**2))
            angles.extend(
                a.angle((foot_x + sign * h * dx / length, foot_y + sign * h * dy / length))
                for sign in (-1, 1)
            )
    return any(a.includes(angle) and b.distance(a.at(angle)) <= margin + 1e-7 for angle in angles)


def rule_mask_expansion(peer, kind):
    # altium_scripts/EdaAiPCB.pas: signed radial expansion and unary scope. The pinned
    # layout/rules.py:60-61,338,418-424,442-449 gives priority and the 4 mil default.
    for r in sorted(peer.sections["rules"]["rules"], key=lambda r: r["priority"]):
        desc = r["descriptor"].casefold()
        if not r["enabled"] or not desc.startswith("solder mask expansion"):
            continue
        scope = r["scope1"].strip().casefold()
        if scope not in ("all", "isvia", "ispad"):
            raise FakeCommandError("UNSUPPORTED_MODEL", "Supply a walk observation for this mask rule scope")
        if scope not in ("all", "is" + kind):
            continue
        value = re.search(r"\bexpansion\s*=\s*(-?\d*\.?\d+)\s*(mil|mm)\s*\)", desc)
        if value is None:
            raise FakeCommandError("UNSUPPORTED_MODEL", "Unreadable solder mask expansion")
        mils = float(value[1]) if value[2] == "mil" else float(value[1]) / 0.0254
        return round(mils * 10000)
    return 40000


def mask_margin(peer, kind, obj, diameter, layers):
    # altium_scripts/EdaAiPCB.pas:2669-2694 exports tenting per face, manual expansion per face or
    # null for a rule, and the hole-edge switch. layout/drc.py:500-540 describes
    # the corresponding openings. Bound the union of copper and exposed openings.
    manual = obj.get("mask")
    tent = obj.get("tent", [False, False])
    base = obj["hole"] if obj.get("from_hole") and obj["hole"] > 0 else diameter
    margin = 0
    for side, layer in enumerate(("TopLayer", "BottomLayer")):
        if layer in layers and not tent[side]:
            expansion = manual[side] if manual is not None else rule_mask_expansion(peer, kind)
            margin = max(margin, half(base - diameter) + expansion)
    return margin


def walk_shapes(peer):
    layers = {s["id"] for s in peer.sections["board"]["layers"] if s["kind"] == "signal"}
    for p in peer.sections["pads"]:
        point = (p["x"], p["y"])
        shape, sx, sy = p["top"] if p["layer"] != "BottomLayer" else p["bot"]
        if (
            not p["simple"]
            or len(p["copper"]) != 1
            or p["hole"]
            or shape not in ("round", "rect", "roundrect", "octagon")
            or p["rotation"] % 90
            and not (shape == "round" and sx == sy and not any(p["copper"][0][5:7]))
        ):
            raise FakeCommandError("UNSUPPORTED_MODEL", "Supply a wire observation for this pad stack")
        # altium_scripts/EdaAiPCB.pas:2757-2780 publishes [layer,shape,sx,sy,corner,ox,oy].
        cell = p["copper"][0]
        if cell[1:4] != [shape, sx, sy] or (len(cell) > 7 and cell[7]):
            raise FakeCommandError("UNSUPPORTED_MODEL", "Supply a wire observation for effective copper")
        land = pad_face(
            point,
            p["rotation"],
            dict(shape=shape, size_x=sx, size_y=sy, corner_percent=cell[4], offset=cell[5:7]),
        ).outer[0]
        yield Stroke(
            "pad",
            p["layer"],
            p["net"],
            (point, point),
            half(sx),
            f"Component={p['comp']}|Name={p['name']}",
            land=None if shape == "round" and sx == sy and not any(cell[5:7]) else land,
            mask_margin=mask_margin(peer, "pad", p, sx, {c[0] for c in p["copper"]}),
        )
    for t in peer.rows["track"].values():
        if t["layer"] in layers:
            yield Stroke(
                "track", t["layer"], t["net"], ((t["x1"], t["y1"]), (t["x2"], t["y2"])), half(t["width"])
            )
    for arc in peer.rows["arc"].values():
        if arc["layer"] in layers:
            stroke = Stroke("arc", arc["layer"], arc["net"], (), half(arc["width"]), arc=arc)
            stroke.ends = tuple(stroke.at(arc[k]) for k in ("start_angle", "end_angle"))
            yield stroke
    for v in peer.rows["via"].values():
        p = (v["x"], v["y"])
        # altium_scripts/EdaAiPCB.pas:1563-1568, altium_scripts/EdaAiLibrary.pas:213-216. The script checks no
        # via endpoints here; the editor supplies PrimPrimDistance. A partial
        # span needs an observed walk rather than a synthetic all-layer disc.
        if set((v["low_layer"], v["high_layer"])) != {"TopLayer", "BottomLayer"}:
            raise FakeCommandError("UNSUPPORTED_MODEL", "Supply an observed walk for a blind or buried via")
        if any(size_on_layer(v, l) != v["size"] for l in layers):
            raise FakeCommandError("UNSUPPORTED_MODEL", "Supply a wire observation for this via stack")
        yield Stroke(
            "via",
            "MultiLayer",
            v["net"],
            (p, p),
            half(v["size"]),
            mask_margin=mask_margin(peer, "via", v, v["size"], {v["low_layer"], v["high_layer"]}),
        )
    for raw in peer.sections["copper"]:
        # altium_scripts/EdaAiLibrary.pas:201-211 and altium_scripts/EdaAiPCB.pas:1550-1560 filter keepouts,
        # artwork and non-copper regions. Polygon parents are absent from
        # the walk iterator (altium_scripts/EdaAiPCB.pas:1658); the poured children are present.
        kind = raw["k"]
        if raw["keepout"] or raw["layer"] not in layers or kind == "polygon":
            continue
        if kind == "region":
            if not raw["copper"] or raw["cutout"]:
                continue
            if raw.get("shape") or any(len(p) != 2 for ring in (raw["pts"], *raw["holes"]) for p in ring):
                raise FakeCommandError(
                    "UNSUPPORTED_MODEL", "Supply a wire observation for curved region copper"
                )
            land = contour_face(dict(outer=loop(raw["pts"]), holes=[loop(h) for h in raw["holes"]])).outer[0]
        elif kind == "fill" and raw["v"][4] % 90 == 0:
            # altium_scripts/EdaAiPCB.pas:3200-3211 emits two corners and rotation; the pinned
            # layout/read_altium.py:365-372 rotates around their midpoint.
            x, y, u, v, angle = raw["v"]
            land = pad_face(
                (half(x + u), half(y + v)), angle, dict(shape="rect", size_x=abs(u - x), size_y=abs(v - y))
            ).outer[0]
        else:
            raise FakeCommandError("UNSUPPORTED_MODEL", "Supply a wire observation for this copper")
        yield Stroke(kind, raw["layer"], raw["net"], (land.points[0],) * 2, 0, land=land)


def copper_walk(peer, params):
    # altium_scripts/EdaAiPCB.pas:1550-1759. First matched pad, native zero-distance touch independent of net,
    # MultiLayer/via spans, breadth-first order; bounding rectangles in mils, no address.
    shapes = list(walk_shapes(peer))
    seed = next((i for i, s in enumerate(shapes) if s.seed == params["filter"]), None)
    if seed is None:
        raise FakeCommandError("NOT_FOUND", "The seed matched nothing")
    queue, seen, capped = [seed], {seed}, False
    cap = min(peer.walk_cap, params["max"])
    for i in queue:
        for j, other in enumerate(shapes):
            if j in seen or not strokes_touch(shapes[i], other):
                continue
            if len(queue) >= cap:
                capped = True
                break
            seen.add(j)
            queue.append(j)
        if capped:
            break
    objects = [shapes[i].row() for i in queue]
    counts = Counter(row["kind"] for row in objects)
    return dict(
        total=len(objects),
        capped=capped,
        objects=objects,
        nets=sorted({row["net"] for row in objects}),
        ms=0,
        **{k + "s": counts[k] for k in ("pad", "track", "arc", "via", "fill", "region")},
    )
