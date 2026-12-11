"""In-memory wire peer for ABI contracts. All its observations are synthetic."""

from __future__ import annotations

from collections import defaultdict, deque
from copy import deepcopy
from decimal import Decimal
import ntpath

from .abi import GEOMETRY, same_path
from .bridge import PIN, WireReply
from .fake_boards import NUMBERS, clearance_cells, design, observations
from .fake_encoders import component_text, layout_copper, pcb_row, primitive_counts
from .fake_wire import FakeCommandError, cells, check_wire


def matches(row, where):
    return all(str(row.get(k)).casefold() == v.casefold() for k, v in where.items())


class FakeAltiumTransport:
    backend = "contract_fake"

    def __init__(self, path, *, sections=None, probes=None, free_document=False, scenario="simple"):
        self.path = self.focus = path
        self.free_document = free_document
        self.loaded, self.modified, self.owner = True, False, ""
        self.protocol_version, self.script_version = PIN["protocol_version"], PIN["script_version"]
        self.calls, self._faults = [], defaultdict(deque)
        self.serial, self._next_address = 0, 1000
        self.rows = {k: {} for k in (*GEOMETRY, "text")}
        defaults, reads, live = observations(path, scenario)
        self.sections = deepcopy({**defaults, **(sections or {})})
        self.probes = deepcopy({**reads, **(probes or {})})
        for kind, record in live:
            self._put(kind, record)
        for record in component_text(self.sections["components"]["components"]):
            self._put("text", record)
        self.modified = False
        self.disk = {ntpath.normcase(path): deepcopy(self.rows)}
        if scenario == "stamp_change":
            self.fail_next("pcb.get_layout_model", "stale_stamp")

    def fail_next(self, verb, fault):
        if fault not in (
            "modal",
            "modal_consumed",
            "timeout_before_consume",
            "lost_response",
            "partial",
            "stale_stamp",
            "wrong_document",
            "unfocused",
            "version_mismatch",
        ):
            raise ValueError(f"Unknown fault {fault}")
        if fault in ("wrong_document", "unfocused"):
            verb = "application.get_active_document"
        if fault == "version_mismatch":
            verb = "application.ping"
        self._faults[verb].append(fault)

    def instance_info(self):
        return {
            "backend": self.backend,
            "running": True,
            "pid": 1,
            "candidate_pids": [1],
            "selected_by": "contract",
        }

    def file_exists(self, path):
        return ntpath.normcase(path) in self.disk

    def _id(self):
        self._next_address += 1
        return str(self._next_address)

    def _put(self, kind, row):
        address = self._id()
        item = {
            "owner": "free",
            "designator": "",
            "pattern": "",
            "locked": False,
            "poured": False,
            "keepout": False,
            "selected": False,
            **row,
            "id": address,
        }
        if kind == "via":
            item.setdefault("size_mid", item["size"])
            item.setdefault("size_bottom", item["size"])
        else:
            item["layer_name"] = item["layer"]
        self.rows[kind][address] = item
        self.modified = True
        return address

    async def _exchange(self, verb, params):
        wire = verb.wire
        self.calls.append((wire, deepcopy(params), verb.timeout))
        check_wire(verb, params, self.path)
        if verb.target in ("loaded", "focused") and "target_document" not in params:
            raise FakeCommandError("MISSING_PARAM", "The acting request must include target_document")
        queue = self._faults[wire]
        fault = queue.popleft() if queue else None
        if fault in ("modal", "modal_consumed"):
            # altium_bridge.py:1568-1584, 2019-2052, 2129-2132.
            raise FakeCommandError(
                "ALTIUM_TIMEOUT",
                "Altium is showing a modal dialog",
                dialogs={"summary": "Contract modal dialog"},
                raised_by={"session": "contract", "yours": True, "command": wire}
                if fault == "modal_consumed"
                else None,
                request_withdrawn=fault == "modal",
            )
        if fault == "timeout_before_consume":
            raise FakeCommandError("ALTIUM_TIMEOUT", "Request withdrawn", request_withdrawn=True)
        if fault in ("unfocused", "wrong_document"):
            self.focus = "" if fault == "unfocused" else r"C:\other.PcbDoc"
        if fault == "version_mismatch":
            self.script_version = "unqualified"
        if "target_document" in params and not (
            self.loaded and same_path(params["target_document"], self.path)
        ):
            raise FakeCommandError("WRONG_DOCUMENT", "Wire target mismatch")
        result = self._handle(wire, params, fault)
        if fault == "lost_response":
            raise FakeCommandError("ALTIUM_TIMEOUT", "Response lost", request_withdrawn=False)
        payload = deepcopy(result)
        if isinstance(payload, dict):
            payload["backend"] = self.backend
        return WireReply(self.backend, payload)

    def _handle(self, wire, p, fault):
        # Application.pas:7-68, 107-287, 333-393, 1004-1099, 1286-1338, 1714-1777, 1902-1950
        if wire == "application.ping":
            return dict(
                pong=True,
                protocol_version=self.protocol_version,
                script_version=self.script_version,
                workspace_dir="contract",
                altium_version="contract",
                script_projects=[],
            )
        if wire == "application.get_open_documents":
            # Application.pas:142-186 uses raw DM_FullPath even when a free
            # board is resident. Main.pas:2300-2312 documents the bare-name case.
            if self.free_document:
                return (
                    [
                        dict(
                            file_path=ntpath.basename(self.path),
                            document_kind="PCB",
                            loaded=False,
                            modified=self.modified,
                        )
                    ]
                    if self.loaded
                    else []
                )
            docs = [
                dict(file_path=self.path, document_kind="PCB", loaded=self.loaded, modified=self.modified)
            ]
            return docs
        if wire == "application.get_active_document":
            return {"file_path": self.focus} if self.focus else {}
        if wire == "pcb.focus_board":
            self.focus = self.path
            return {"focused": True, "board": self.focus}
        if wire == "application.get_edited_documents":
            return {
                "documents": [{"file_path": self.path}] if self.modified else [],
                "lost": [],
                "journal": "contract",
                "journal_write_failures": 0,
            }
        if wire == "application.save_document":
            was = self.modified
            self.disk[ntpath.normcase(self.path)] = deepcopy(self.rows)
            self.modified = False
            return dict(file_path=self.path, saved=True, was_modified=was, reason="")
        if wire == "application.close_document":
            if self.modified:
                raise FakeCommandError("MODIFIED", "Document has unsaved changes")
            self.loaded, self.focus = False, ""
            return dict(file_path=self.path, closed=True, discarded=False, project_may_hold_edit=False)
        if wire == "application.run_process":
            self.loaded = True
            self.rows = deepcopy(self.disk[ntpath.normcase(self.path)])
            for kind, rows in self.rows.items():
                self.rows[kind] = {}
                for row in rows.values():
                    self._put(kind, row)
            self.modified = False
            return {"success": True}
        if wire == "application.set_active_document":
            self.focus = self.path
            return {"success": True, "file_path": self.path}
        if wire == "pcb.save_copy_as":
            target = p["target_path"]
            existed = self.file_exists(target)
            backup = p.get("backup_path", "") if existed else ""
            if backup:
                self.disk[ntpath.normcase(backup)] = deepcopy(self.disk[ntpath.normcase(target)])
            self.disk[ntpath.normcase(target)] = deepcopy(self.rows)
            return dict(
                source=self.path,
                target=target,
                target_existed=existed,
                written=True,
                backup=backup,
                open_board_path=self.path,
            )
        if wire == "application.document_owners":
            return dict(
                documents=[dict(document=self.path, session=self.owner, held=True)] if self.owner else [],
                session="fake",
            )
        if wire == "application.claim_document":
            old, self.owner = self.owner, "fake"
            return dict(document=self.path, session="fake", previous_owner=old)
        if wire == "application.release_document":
            old, self.owner = self.owner, ""
            return dict(released=[self.path] if old else [], session="fake")
        if wire == "application.exit_active_command":
            return dict(
                pcb_post_process=True,
                sch_post_process=True,
                dirty_before=int(self.modified),
                dirty_after=int(self.modified),
            )
        if wire in self.probes:
            observation = self.probes[wire]
            if wire in ("pcb.connected_copper", "pcb.get_rule_properties"):
                key = p["filter"] if wire == "pcb.connected_copper" else p["name"]
                if key not in observation:
                    raise FakeCommandError("NOT_FOUND", "No fixture observation for the requested object")
                return observation[key]
            return observation
        if wire == "pcb.get_layout_model":
            return self._layout(p, fault)
        if wire.startswith("rows."):
            return self._rows(wire, p, fault)
        if wire == "pcb.place_vias":
            # PCB.pas:10758-10927, decimal mil text on this verb only.
            rows = p["vias"].split("|")
            failed = int(fault == "partial")
            for line in rows[: len(rows) - failed]:
                x, y, size, hole, low, high, net = line.split(",")
                dims = [int(Decimal(v) * 10000) for v in (x, y, size, hole)]
                self._put(
                    "via",
                    dict(zip(("x", "y", "size", "hole"), dims), low_layer=low, high_layer=high, net=net),
                )
            self.serial += 1
            return dict(placed=len(rows) - failed, failed=failed, unknown_nets="", unknown_layers="")
        if wire == "pcb.get_design_rules":
            rules = [design(r) for r in self.sections["rules"]["rules"]]
            return dict(rules=rules, count=len(rules), board_path=self.path)
        if wire == "pcb.get_rule_properties":
            for rule in self.sections["rules"]["rules"]:
                if rule["name"] == p["name"]:
                    info = design(rule)
                    if rule["kind"] == 0:
                        info["object_clearances"] = clearance_cells()
                    return info
            raise FakeCommandError("NOT_FOUND", "Unknown rule")
        if wire == "pcb.find_dominant_rule":
            return dict(found=False, rule_kind=p.get("rule_kind", 0))
        if wire == "pcb.layer_info":
            layers = self.sections["board"]["layers"]
            return dict(
                electrical_layer_count=len(layers),
                signal_layer_count=sum(l["kind"] == "signal" for l in layers),
                plane_layer_count=sum(l["kind"] == "plane" for l in layers),
                electrical_layers=[
                    dict(
                        id=NUMBERS.get(l["id"], 0),
                        token=l["id"],
                        layer=l["id"],
                        name=l["name"],
                        plane=l["kind"] == "plane",
                        used=True,
                    )
                    for l in self.sections["board"]["layers"]
                ],
                names=[],
                library=False,
                board_path=self.path,
            )
        if wire == "pcb.get_layer_stackup":
            layers = self.sections["board"]["layers"]
            return dict(
                layers=[
                    dict(
                        name=l["name"],
                        order=l["order"] + 1,
                        layer_id=NUMBERS.get(l["id"], 0),
                        copper_thickness_mils=l["copper"] / 10000,
                        dielectric_type="none",
                        dielectric_height_mils=0,
                        dielectric_constant=0,
                    )
                    for l in layers
                ],
                layer_count=len(layers),
                board_name=ntpath.basename(self.path),
            )
        if wire in (
            "pcb.get_drill_pairs",
            "pcb.get_differential_pairs",
            "pcb.get_room_rules",
            "pcb.get_diff_pair_rules",
        ):
            field = {"pcb.get_room_rules": "room_rules", "pcb.get_diff_pair_rules": "diff_pair_rules"}.get(
                wire, "pairs"
            )
            return {field: [], "count": 0}
        if wire == "pcb.run_drc":
            # PCB.pas:3239-3251. Even an empty model cannot confirm a native DRC.
            return dict(
                mode="batch",
                board_path=self.path,
                drc_triggered=False,
                drc_confirmed=False,
                batch_returned=False,
                report_present=False,
                report_path="",
                violation_count=0,
                violations=[],
            )
        if wire == "pcb.get_unrouted_nets":
            return dict(unrouted_nets=[], net_count=0, total_unrouted=0, reanalyzed=True)
        if wire == "pcb.connected_copper":
            raise FakeCommandError("NOT_FOUND", "No modeled pad walk for that seed")
        raise AssertionError(wire)

    def _layout(self, p, fault):
        section = p["section"]
        data = {"section": section, "units": "coord", "coord_per_mil": 10000}
        if section == "stamp":
            result = dict(
                file=self.path,
                loop=1,
                serial=self.serial,
                counts=primitive_counts(self.sections, self.rows),
                parts=[
                    [c["x"], c["y"], c.get("rotation", 0), NUMBERS.get(c["layer"], 0)]
                    for c in self.sections["components"]["components"]
                ],
            )
            if fault == "stale_stamp":
                self.serial += 1
            return {**data, **result}
        if section in ("pads", "copper"):
            values = self.sections["pads"] if section == "pads" else layout_copper(self.sections, self.rows)
            offset = p["offset"]
            page = values[offset : offset + p["limit"]]
            return {
                **data,
                section: page,
                "count": len(page),
                "offset": offset,
                "more": offset + len(page) < len(values),
            }
        return {**data, **self.sections[section]}

    def _rows(self, wire, p, fault):
        # RowsCore.pas:641-659, RowsCreate.pas:1942-1950, RowsPcb.pas:1452-1488.
        kind = p["kind"]
        table = self.rows[kind]
        base = {"doc": "pcb", "kind": kind}
        if wire in ("rows.read_rows", "rows.delete_rows"):
            where = cells(p["where"])
            observed = (pcb_row(kind, obj) for obj in table.values())
            selected = [
                row
                for row in observed
                if matches(row, where)
                and (kind == "via" or p.get("poured") == "include" or not row["poured"])
            ]
            if wire == "rows.delete_rows":
                selected = [r for r in selected if r["owner"] == "free" and not r["poured"]]
                for row in selected:
                    del table[row["id"]]
                self.modified |= bool(selected)
                self.serial += 1
                return dict(base, matched=len(selected), removed=len(selected), left=0, route="free")
            fields, offset = p["fields"].split(","), p["offset"]
            page = selected[offset : offset + p["limit"]]
            return dict(
                base,
                fields=fields,
                rows=[[r[k] for k in fields] for r in page],
                count=len(page),
                offset=offset,
                more=offset + len(page) < len(selected),
                units="coord",
                scanned=len(table),
            )
        rows = [cells(line) for line in p["rows"].split("~~")]
        if wire == "rows.write_rows":
            for row in rows:
                old = {k[1:]: v for k, v in row.items() if k.startswith("?")}
                if row["id"] not in table or not matches(pcb_row(kind, table[row["id"]]), old):
                    raise FakeCommandError("ROWS_REFUSED", "Row address or old-value guard differs")
        ids, results = [], []
        for i, row in enumerate(rows):
            ident = row.pop("id")
            omit = fault == "partial" and i == len(rows) - 1
            changes = {
                k: int(v) if k in GEOMETRY[kind] else v for k, v in row.items() if not k.startswith("?")
            }
            if kind == "arc":
                for k in changes.keys() & {"start_angle", "end_angle"}:
                    changes[k] /= 10000
            if wire == "rows.create_rows":
                ids.append("-" if omit else self._put(kind, changes))
            else:
                ok = not omit
                if ok:
                    if kind == "via":
                        if "layer_sizes" in table[ident]:
                            # RowsPadVia.pas:517-534 writes the top cell of a full stack.
                            if "size" in changes:
                                table[ident]["layer_sizes"]["TopLayer"] = changes.pop("size")
                            if "size_bottom" in changes:
                                table[ident]["layer_sizes"]["BottomLayer"] = changes["size_bottom"]
                        elif "size" in changes:
                            changes.setdefault("size_mid", changes["size"])
                            changes.setdefault("size_bottom", changes["size"])
                    table[ident].update(changes)
                    if "layer" in changes:
                        table[ident]["layer_name"] = changes["layer"]
                    self.modified = True
                results.append(dict(id=ident, ok=ok))
        self.serial += 1
        if wire == "rows.create_rows":
            failed = ids.count("-")
            return dict(base, rows=len(rows), created=len(rows) - failed, failed=failed, ids=ids)
        written = sum(row["ok"] for row in results)
        return dict(base, rows=len(rows), written=len(rows), failed=len(rows) - written, results=results)
