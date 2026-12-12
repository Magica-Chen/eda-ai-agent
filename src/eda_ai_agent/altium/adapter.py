"""Document-bound, asynchronous operations on the round-one Altium ABI."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

from ..errors import EdaError, require
from .abi import ABI, FIELDS, FLAGS, ROW_INTEGERS, SECTIONS, Reopen, board_path, same_path
from .bridge import PIN, native_failure


@dataclass(frozen=True)
class Result:
    backend: str
    raw: dict | list
    fields: dict

    @property
    def native_validation(self):
        return "NOT_RUN"

    def require_native_evidence(self):
        require(
            self.backend == "owned_altium",
            "NATIVE_EVIDENCE_REQUIRED",
            "Contract data cannot qualify Altium",
        )
        return self.raw


def response(ok, message):
    require(ok, "INVALID_NATIVE_RESPONSE", message)


# Types of the bridge fields used by the operations. Optional payload and diagnostics remain in raw.
TYPES = {
    k: t
    for t, names in (
        (
            int,
            "protocol_version coord_per_mil rule_kind priority layer_count total count offset created written failed matched removed left placed net_count total_unrouted violation_count journal_write_failures dirty_before dirty_after serial loop",
        ),
        (
            bool,
            "pong focused enabled found library more capped drc_triggered drc_confirmed batch_returned report_present reanalyzed saved was_modified closed discarded project_may_hold_edit target_existed pcb_post_process sch_post_process success",
        ),
        (
            list,
            "documents fields ids results rules pairs diff_pair_rules room_rules electrical_layers names layers nets objects violations unrouted_nets lost released origin outline mech_layers split_planes counts parts pads copper components typed rooms net_classes diff_pairs",
        ),
        (
            str,
            "script_version altium_version workspace_dir board board_path file file_path section units name descriptor board_name unknown_layers unknown_nets mode report_path journal reason source target backup open_board_path session document previous_owner",
        ),
    )
    for k in names.split()
}


# Raw capture keys and their pinned, argument-free read commands.
CAPTURE_PROBES = {
    "layer_info": "pcb.layer_info",
    "stackup": "pcb.get_layer_stackup",
    "design_rules": "pcb.get_design_rules",
    "drill_pairs": "pcb.get_drill_pairs",
    "differential_pairs": "pcb.get_differential_pairs",
    "diff_pair_rules": "pcb.get_diff_pair_rules",
    "room_rules": "pcb.get_room_rules",
}


def parse(verb, params, raw):
    # altium_scripts/EdaAiApplication.pas:100-170 returns the array itself. Bridge envelope notes
    # preserve lists unchanged (runtime.py (request withdrawal and reply decoding).
    if verb.response == "[]":
        response(
            isinstance(raw, list)
            and all(
                isinstance(d, dict)
                and isinstance(d.get("file_path"), str)
                and type(d.get("loaded")) is bool
                for d in raw
            ),
            "Malformed open document list",
        )
        return {"documents": raw}
    response(isinstance(raw, dict), "Expected native response object")
    keys = verb.response.split()
    section = params.get("section")
    if section:
        keys += SECTIONS[section].split()
    fields = {}
    for key in keys:
        expected = TYPES.get(key)
        if key == "rows":
            expected = list if verb.wire == "rows.read_rows" else int
        if key == "written" and verb.wire == "pcb.save_copy_as":
            expected = bool
        response(key in raw and type(raw[key]) is expected, f"Missing or malformed native field {key}")
        fields[key] = raw[key]
    if verb.wire == "pcb.run_drc":
        response(raw["mode"] == "batch", "DRC returned a different mode")
    if verb.wire == "pcb.find_dominant_rule" and fields["found"]:
        response(isinstance(raw.get("rule"), dict), "Missing dominant rule")
        fields["rule"] = raw["rule"]
    if section:
        response(
            raw["section"] == section and raw["units"] == "coord" and raw["coord_per_mil"] == 10000,
            "Layout section or units differ from request",
        )
    if verb.wire == "rows.read_rows":
        kind, names = params["kind"], raw["fields"]
        response(
            raw.get("doc") == "pcb"
            and raw.get("kind") == kind
            and raw.get("units") == "coord"
            and names == list(FIELDS[kind])
            and len(raw["rows"]) == raw["count"]
            and raw["offset"] == params["offset"],
            "Unexpected native row projection",
        )
        records = []
        for row in raw["rows"]:
            response(isinstance(row, list) and len(row) == len(names), "Malformed native row")
            record = dict(zip(names, row))
            for k, v in record.items():
                expected = int if k in ROW_INTEGERS[kind] else bool if k in FLAGS else str
                response(
                    type(v) is expected or (v is None and expected in (int, bool)),
                    f"Malformed {kind}.{k} cell",
                )
            records.append(record)
        fields["rows"] = records
    return fields


def parse_reply(key, params, raw, path):
    """Validate one pinned response identically at dispatch and during offline replay."""
    verb = ABI[key]
    if isinstance(raw, dict) and (raw.get("success") is False or raw.get("error")):
        error = raw.get("error")
        raise EdaError(
            "NATIVE_COMMAND_FAILED",
            "Upstream refused native operation",
            verb=verb.wire,
            upstream_code=error.get("code") if isinstance(error, dict) else None,
            upstream_details=raw,
        )
    if key == "application.ping":
        require(
            isinstance(raw, dict)
            and all(
                type(raw.get(k)) is type(PIN[k]) and raw[k] == PIN[k]
                for k in ("bridge_id", "script_version", "protocol_version")
            ),
            "VERSION_MISMATCH",
            "Pinned script and protocol are required",
            ping=raw,
        )
    try:
        fields = parse(verb, params, raw)
    except EdaError as exc:
        if verb.effect == "write":
            raise EdaError(
                "IN_DOUBT", "Write returned an invalid acknowledgement", verb=verb.wire, raw=raw
            ) from exc
        raise
    for field in ("board_path", "file_path", "board", "file", "open_board_path", "source", "document"):
        if field in fields:
            require(
                same_path(fields[field], path),
                "WRONG_DOCUMENT",
                "Native reply names a different board",
                field=field,
                actual=fields[field],
                expected=path,
            )
    if key == "pcb.save_copy_as":
        require(
            same_path(fields["target"], params["target_path"]),
            "IN_DOUBT",
            "Copy was acknowledged at a different destination",
            raw=raw,
            expected=params["target_path"],
        )
        if fields["written"] and fields["target_existed"]:
            require(
                same_path(fields["backup"], params["backup_path"]),
                "IN_DOUBT",
                "Copy was overwritten without the expected backup acknowledgement",
                raw=raw,
            )
    return fields


class AltiumAdapter:
    def __init__(self, transport, path):
        self._transport = transport
        self._path = board_path(path)
        self._session = None

    def _at_resolved_path(self, path):
        """Use the executor's physical filename for both editor targeting and disk I/O."""
        return self if same_path(self._path, path) else AltiumAdapter(self._transport, path)

    @property
    def board_path(self):
        return self._path

    @property
    def backend(self):
        return self._transport.backend

    @property
    def document_files(self):
        return self._transport.document_files

    async def session_info(self, *, refresh=False):
        if refresh or self._session is None:
            ping = await self._dispatch("application.ping")
            p = ping.fields
            response(p["pong"], "Host did not acknowledge ping")
            self._session = {
                **p,
                "ping": ping.raw,
                "backend": ping.backend,
                "board_path": self._path,
                "commit": PIN["commit"],
                "instance": self._transport.instance_info(),
                "native_validation": "NOT_RUN",
            }
        return deepcopy(self._session)

    async def _check_identity(self, mode):
        # The editor focus can change during the document-list read.
        # Observe the real front first and check it again after listing.
        if mode == "focused":
            await self._check_front()
        docs = (await self.open_documents()).fields["documents"]
        # A free board may be missing here or listed by basename with loaded=false.
        # Only an exact path supplies evidence about this board's loaded state.
        listed = False
        for doc in docs:
            if same_path(doc["file_path"], self._path):
                listed = True
                require(
                    doc["loaded"] == (mode != "closed"),
                    "WRONG_DOCUMENT",
                    "Conflicting open document state",
                    expected=self._path,
                    loaded=doc["loaded"],
                )
        if mode == "focused":
            await self._check_front()
        elif mode == "closed":
            active = (await self._dispatch("application.get_active_document")).raw.get("file_path")
            require(
                not same_path(active, self._path),
                "WRONG_DOCUMENT",
                "Closed board is still focused",
                expected=self._path,
            )
        return listed

    async def _check_front(self):
        active = (await self._dispatch("application.get_active_document")).raw.get("file_path")
        require(
            same_path(active, self._path),
            "WRONG_DOCUMENT",
            "Bound PCB is not focused",
            expected=self._path,
            actual=active,
        )

    async def _dispatch(self, key, **args):
        verb = ABI.get(key)
        require(verb is not None, "NATIVE_VERB_DENIED", "Command is outside the adapter ABI")
        try:
            params = verb.build(self._path, **args)
        except (KeyError, TypeError) as exc:
            raise EdaError(
                "INVALID_NATIVE_PARAMS", "Invalid arguments for native operation", verb=verb.wire
            ) from exc
        if key != "application.ping":
            await self.session_info()
        if verb.target != "session":
            await self._check_identity(verb.target)
            if verb.target != "closed":
                params["target_document"] = self._path
        try:
            reply = await self._transport._exchange(verb, params)
            raw = reply.data
        except Exception as exc:
            raise native_failure(exc, verb.wire, verb.effect == "write") from exc
        fields = parse_reply(key, params, raw, self._path)
        return Result(reply.backend, raw, fields)

    async def read_sections(self, sections, page=1500):
        sections = tuple(sections)
        require(all(s in SECTIONS for s in sections), "INVALID_NATIVE_PARAMS", "Unknown layout section")

        async def read(section, offset=0):
            return await self._dispatch("pcb.get_layout_model", section=section, offset=offset, limit=page)

        start = await read("stamp")
        raw, parsed = await self._layout_sections(sections, page, start)
        end = await read("stamp")
        require(start.fields == end.fields, "STALE_SNAPSHOT", "Board changed during section capture")
        return Result(start.backend, raw, parsed)

    async def _layout_sections(self, sections, page, start):
        raw, parsed = {}, {}
        for section in dict.fromkeys(sections):
            pages, items, offset = [], [], 0
            while True:
                r = (
                    start
                    if section == "stamp"
                    else await self._dispatch(
                        "pcb.get_layout_model", section=section, offset=offset, limit=page
                    )
                )
                pages.append(r.raw)
                if section not in ("pads", "copper"):
                    parsed[section] = r.fields
                    break
                count = r.fields["count"]
                require(
                    r.fields["offset"] == offset
                    and count == len(r.fields[section])
                    and count <= page
                    and (count > 0 or not r.fields["more"]),
                    "CAPTURE_INCOMPLETE",
                    "Invalid layout page",
                    section=section,
                    offset=offset,
                )
                items.extend(r.fields[section])
                if not r.fields["more"]:
                    parsed[section] = items
                    break
                offset += count
            raw[section] = pages
        return raw, parsed

    async def capture_raw(self, page=1500):
        """Keep all rule, stack and identity observations between the same two stamps."""
        session = await self.session_info()
        try:
            start = await self._dispatch("pcb.get_layout_model", section="stamp")
            sections, _ = await self._layout_sections((s for s in SECTIONS if s != "stamp"), page, start)
            raw = {"session": session, "stamp_before": start.raw, "sections": sections, "rows": {}}
            # The pinned bridge decodes JSON numbers before dispatch returns. Preserve the
            # full decimal angle values alongside the original pages, before row quantization.
            raw["arc_angle_text"] = [
                [str(a) for a in item["v"][3:5]]
                for p in sections["copper"]
                for item in p["copper"]
                if isinstance(item, dict) and item.get("k") == "arc" and isinstance(item.get("v"), list)
            ]
            for kind in FIELDS:
                pages, offset = [], 0
                while True:
                    r = await self._dispatch(
                        "rows.read_rows",
                        kind=kind,
                        offset=offset,
                        limit=page,
                        include_pours=kind in ("track", "arc"),
                    )
                    pages.append(r.raw)
                    count = r.fields["count"]
                    require(
                        count <= page and (count > 0 or not r.fields["more"]),
                        "CAPTURE_INCOMPLETE",
                        "Invalid identity page",
                        kind=kind,
                        offset=offset,
                    )
                    if not r.fields["more"]:
                        break
                    offset += count
                raw["rows"][kind] = pages
            for name, key in CAPTURE_PROBES.items():
                raw[name] = (await self._dispatch(key)).raw
            raw["rule_properties"] = {}
            for rule in raw["design_rules"]["rules"]:
                require(
                    isinstance(rule, dict) and isinstance(rule.get("name"), str) and rule["name"],
                    "CAPTURE_INCOMPLETE",
                    "Rule enumeration omitted a name",
                )
                raw["rule_properties"][rule["name"]] = (await self.rule_properties(rule["name"])).raw
            end = await self._dispatch("pcb.get_layout_model", section="stamp")
            require(
                start.fields == end.fields, "CAPTURE_INCONSISTENT", "Board changed during native capture"
            )
            raw["stamp_after"] = end.raw
            return raw
        except EdaError as exc:
            if exc.code == "INVALID_NATIVE_RESPONSE":
                raise EdaError("CAPTURE_INCOMPLETE", exc.message, **exc.details) from exc
            raise

    async def read_rules(self):
        return await self._dispatch("pcb.get_design_rules")

    async def rule_properties(self, name):
        return await self._dispatch("pcb.get_rule_properties", name=name)

    async def dominant_rule(self, object1, **criteria):
        return await self._dispatch("pcb.find_dominant_rule", object1=object1, **criteria)

    async def drill_pairs(self):
        return await self._dispatch("pcb.get_drill_pairs")

    async def differential_pairs(self):
        return await self._dispatch("pcb.get_differential_pairs")

    async def diff_pair_rules(self):
        return await self._dispatch("pcb.get_diff_pair_rules")

    async def room_rules(self):
        return await self._dispatch("pcb.get_room_rules")

    async def layer_info(self):
        return await self._dispatch("pcb.layer_info")

    async def stackup(self):
        return await self._dispatch("pcb.get_layer_stackup")

    async def read_rows(self, kind, where=None, offset=0, limit=1500):
        return await self._dispatch("rows.read_rows", kind=kind, where=where, offset=offset, limit=limit)

    async def create_tracks(self, rows):
        return await self._dispatch("rows.create_rows", kind="track", rows=rows)

    async def create_arcs(self, rows):
        return await self._dispatch("rows.create_rows", kind="arc", rows=rows)

    async def write_rows(self, kind, rows):
        return await self._dispatch("rows.write_rows", kind=kind, rows=rows)

    async def delete_rows(self, kind, predicate):
        return await self._dispatch("rows.delete_rows", kind=kind, where=predicate)

    async def place_vias(self, rows):
        return await self._dispatch("pcb.place_vias", rows=rows)

    async def run_drc(self):
        return await self._dispatch("pcb.run_drc")

    async def unrouted(self):
        return await self._dispatch("pcb.get_unrouted_nets")

    async def connected_copper(self, component, pad):
        return await self._dispatch("pcb.connected_copper", component=component, pad=pad)

    async def open_documents(self):
        return await self._dispatch("application.get_open_documents")

    async def edited_documents(self):
        return await self._dispatch("application.get_edited_documents")

    async def owners(self):
        return await self._dispatch("application.document_owners")

    async def claim(self):
        return await self._dispatch("application.claim_document")

    async def release(self):
        return await self._dispatch("application.release_document")

    async def claim_for_restore(self):
        return await self._dispatch(Reopen.CLAIM_NAMED)

    async def release_bound_path(self):
        return await self._dispatch(Reopen.RELEASE_NAMED)

    async def exit_active_command(self):
        return await self._dispatch("application.exit_active_command")

    async def focus_board(self):
        return await self._dispatch("pcb.focus_board")

    async def save(self):
        return await self._dispatch("application.save_document")

    async def close(self):
        return await self._dispatch("application.close_document")

    async def save_copy_as(self, path):
        return await self._dispatch("pcb.save_copy_as", destination=path)

    async def close_for_restore(self, before_step):
        try:
            if await self._check_identity("closed"):
                return
        except EdaError as exc:
            if exc.code != "WRONG_DOCUMENT":
                raise

        active = (await self._dispatch("application.get_active_document")).raw.get("file_path")
        if not same_path(active, self._path):
            # A free document can be absent from the project list even while loaded.
            # Without a project, targeted activation looks up the resident board
            # and never opens the disk file (altium_scripts/EdaAiHost.pas:682-699).
            before_step("recover_activate")
            try:
                await self._dispatch(Reopen.ACTIVATE)
            except EdaError as exc:
                if exc.code != "NATIVE_COMMAND_FAILED" or exc.details.get("upstream_code") not in (
                    "NOT_OPEN", "NOT_LOADED"
                ):
                    raise
                await self._check_identity("closed")
                return
        before_step("discard_close")
        result = await self._dispatch(Reopen.DISCARD_CLOSE)
        require(
            result.fields["closed"] and not result.fields["project_may_hold_edit"],
            "RESTORE_FAILED",
            "Target did not close",
            reply=result.raw,
        )
        await self._check_identity("closed")
        return result

    async def reopen(self, *, save=True, before_step=None):
        stages = {}
        if save:
            result = await self.save()
            stages["save"] = result.raw
            require(result.fields["saved"], "REOPEN_FAILED", "Reopen stopped", stage="save", stages=stages)
        if before_step:
            before_step("close")
        result = await self.close()
        stages["close"] = result.raw
        require(result.fields["closed"], "REOPEN_FAILED", "Reopen stopped", stage="close", stages=stages)
        return await self.open_closed(stages, before_step=before_step)

    async def open_closed(self, stages=None, *, before_step=None):
        stages = dict(stages or {})
        require(
            self._transport.file_exists(self._path),
            "REOPEN_FAILED",
            "Bound board missing on disk",
            stage="open",
            stages=stages,
        )
        for key in (Reopen.OPEN, Reopen.ACTIVATE):
            if before_step:
                before_step(key.name.lower())
            result = await self._dispatch(key)
            stages[key.name.lower()] = result.raw
        await self._check_identity("focused")
        return Result(
            result.backend,
            stages,
            {"file_path": self._path, "saved": "save" in stages, "closed": True, "reopened": True},
        )
