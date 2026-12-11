"""One application service shared by CLI and MCP.

The fixture store supports real atomic file writes and recovery. It does NOT
pretend those guarantees automatically hold inside Altium.
"""
from __future__ import annotations
import copy
import asyncio
import ntpath
from datetime import datetime, timezone
from pathlib import Path
from . import __version__, planning, repair
from .plan_service import PlanningService
from .exchange import ExchangeService, export_context, fixture_job, register, run_fixture
from .jobs import job_patch, key_bytes
from .access import access_layers, is_access_track
from .errors import EdaError, internal_error, require
from .geometry import (collisions, connected_pad_pairs, copper,
                       occupied_layers, octilinear, collinear_overlap, same_net, copper_components, face_on, inside)
from .model import GROUPS, check_bundle_fields, validate_board, validate_patch, with_copper_edits
from .contracts import Lifecycle, check_report, command_envelope, structure, validate_receipt
from .support import check_patch_support, editable_copper, kernel_board
from .routing import DEFAULT_CORRIDOR_CELLS, DEFAULT_EXPANSIONS, DEFAULT_OPEN_SET
from .storage import atomic_json, canonical, digest, exclusive, read_json


def now():
    return datetime.now(timezone.utc).isoformat()


def inspect_patch(board: dict, patch: dict, *, native=False, reservations=(), plan_context=None) -> tuple[dict, dict]:
    validate_board(board)
    validate_patch(board, patch)
    require(patch["board_id"] == board["board_id"], "WRONG_BOARD", "Patch targets another board")
    require(patch["base_fingerprint"] == digest(board), "STALE_SNAPSHOT", "Re-read before replanning")
    require(patch["constraint_fingerprint"] == digest(board["constraints"]), "STALE_CONSTRAINTS", "Rule set changed")
    if "plan_ref" in patch:
        ref = patch["plan_ref"]
        require(plan_context and (ref["plan_id"], ref["connection_id"]) == (plan_context[0]["id"], plan_context[1]["id"]),
                "OUT_OF_SCOPE", "Planned patch requires its workspace registry")
    if "repair" in patch:
        require(plan_context and not native, "OUT_OF_SCOPE", "Compound repair requires a workspace authorization")
        return repair.inspect_repair(board, patch, *plan_context)
    if native:
        from .altium.native_policy import project as project_board
    else:
        check_patch_support(patch)
        project_board = kernel_board
    task = patch["task"]
    before = project_board(board, task)
    deleted = {d["id"] for d in patch["deletions"]}
    mutated = deleted | {u["id"] for u in patch["updates"]}
    require(mutated <= set(task["allow_delete_ids"]), "OUT_OF_SCOPE", "Existing object change is outside the task allowlist")
    additions = patch["add_tracks"] + patch["add_arcs"] + patch["add_vias"]
    require(additions or (native and mutated), "EMPTY_PATCH", "A route patch must create copper")
    existing = {item["id"]: item for group in GROUPS for item in board[group]}
    require(all(item["id"] not in existing for item in additions), "ID_REUSE", "New objects require new IDs")
    after = copy.deepcopy(with_copper_edits(board, deleted, patch["add_tracks"], patch["add_vias"]))
    after["arcs"] = [a for a in after["arcs"] if a["id"] not in deleted] + copy.deepcopy(patch["add_arcs"])
    updated = []
    for mutation in [*patch["deletions"], *patch["updates"]]:
        item = existing.get(mutation["id"])
        require(item is not None and item in board[mutation["kind"]+"s"], "NOT_FOUND", "Wrong deletion ID or kind")
        require(editable_copper(item, task["net"]),
                "PROTECTED_OBJECT", "Protected or foreign copper")
        require(all(k in item and item[k] == v for k,v in mutation["old"].items()),
                "STALE_OBJECT", "Object guard failed", object_id=item["id"])
        if "new" in mutation:
            target = next(x for x in after[mutation["kind"] + "s"] if x["id"] == item["id"])
            target.update(mutation["new"])
            updated.append(target)
    for item in additions:
        require(item["net"] == task["net"] and not any(item.get(k) for k in ("locked","owner","native","parent_polygon")),
                "OUT_OF_SCOPE", "New copper must be free and belong to the task net")
    validate_board(after)
    modeled = project_board(after, task)
    for role in task.get("pad_entries",{}):
        pad = next(p for p in modeled["pads"] if p["id"] == task[role])
        access_layers(task, role, pad)
    labeled = set(patch.get("evidence", {}).get("access_tracks", []))
    require(
        labeled
        <= {t["id"] for t in patch["add_tracks"] if t["id"] in labeled and is_access_track(t, task, modeled)},
        "INVALID_ROUTE_GEOMETRY",
        "Invalid recorded terminal access",
    )
    changed = {x["id"] for x in additions + updated}
    planning.inspect_reservations(modeled, [t for t in copper(modeled) if t["id"] in changed], reservations)
    c = task["corridor"]
    for item in [t for t in copper(modeled) if t["id"] in changed] + [
        t for t in copper(before) if t["id"] in mutated
    ]:
        boxes = [face_on(item, l).box for l in occupied_layers(item)]
        require(
            all(inside(box[:2], c) and inside(box[2:], c) for box in boxes),
            "OUT_OF_SCOPE",
            "Entire changed copper must stay inside corridor",
        )
        if native:
            require(
                set(occupied_layers(item)) & set(task["route_layers"]),
                "OUT_OF_SCOPE",
                "Changed layer outside task",
            )
    for arc in patch["add_arcs"] + [u for u in updated if "center" in u]:
        require(
            0 <= arc["start_angle"] <= 360
            and 0 <= arc["end_angle"] <= 360
            and (arc["end_angle"] - arc["start_angle"]) % 360 != 0,
            "UNSUPPORTED_GEOMETRY",
            "A native arc edit needs distinct angular endpoints",
        )
        require(arc["width"] == task["width"], "INVALID_ROUTE_GEOMETRY", "Arc width differs from task")
    for track in patch["add_tracks"] + [u for u in updated if "a" in u]:
        require(track["layer"] in task["route_layers"], "OUT_OF_SCOPE", "Track layer not authorized")
        require(
            track["width"] == task["width"]
            and (octilinear(track["a"], track["b"]) or is_access_track(track, task, modeled)),
            "INVALID_ROUTE_GEOMETRY",
            "Width/angle not permitted by task",
        )
        for other in after["tracks"]:
            if (
                other["id"] != track["id"]
                and other["net"] == track["net"]
                and other["layer"] == track["layer"]
            ):
                require(
                    not collinear_overlap(track["a"], track["b"], other["a"], other["b"]),
                    "OVERLAPPING_COPPER",
                    "Delete/replace old copper; do not stack duplicate segments",
                )
    require(len(patch["add_vias"]) <= task["max_vias"], "VIA_BUDGET_EXCEEDED", "Too many vias")
    for via in patch["add_vias"]:
        require(via["diameter"] == task.get("via_diameter") and via["drill"] == task.get("via_drill")
                and via["span"] in task["via_spans"], "UNSUPPORTED_VIA", "Via span or dimensions not authorized")
    # Alpha intentionally requires a clean modeled board rather than hiding old violations.
    violations = collisions(modeled)
    require(not violations, "GEOMETRY_REJECTED", "Modeled clearance checks failed", violations=violations[:32])
    before_pairs, after_pairs = connected_pad_pairs(before), connected_pad_pairs(modeled)
    target = tuple(sorted((task["source"], task["target"])))
    require(target in after_pairs, "NOT_CONNECTED", "Candidate does not physically connect target pads")
    require(before_pairs <= after_pairs, "CONNECTIVITY_REGRESSION", "Previously connected pad pairs were broken",
            lost=sorted(before_pairs - after_pairs))
    delta = patch["expected_connectivity_delta"]
    expected = {tuple(sorted(pair)) for pair in delta["connect"]}
    require(not delta["disconnect"] and after_pairs - before_pairs == expected,
            "CONNECTIVITY_DELTA_MISMATCH", "Observed pad-pair delta differs from the patch")
    # Every added object must be in the source pad's connected component.
    components = copper_components(modeled)
    reachable = {i for i,root in components.items() if root==components[task["source"]]}
    require(changed <= reachable, "STRAY_COPPER", "Candidate includes disconnected extra copper")
    after["revision"] = board["revision"] + 1
    report = check_report({"geometry":"PASS", "target_connectivity":"PASS",
                           "existing_connectivity":"PASS", "native_drc":"NOT_RUN"}, digest(after))
    return after, report


def save_checkpoint(state):
    board = state["board"]
    identity = digest([digest(board), len(state["checkpoints"])])
    state["checkpoints"][identity] = copy.deepcopy(board)
    if state.get("plans"):
        state.setdefault("plan_checkpoints", {})[identity] = {
            "owners": copy.deepcopy(state.get("plan_owners", {})),
            "ripped_by": {pid: copy.deepcopy(plan["ripped_by"]) for pid, plan in state["plans"].items()},
            "cycles": {
                pid: {c["id"]: copy.deepcopy(c["last_failure"]) for c in plan["connections"]
                      if c["status"] == "blocked" and c.get("last_failure", {}).get("code") == "REPAIR_CYCLE"}
                for pid, plan in state["plans"].items()
            },
        }
    return identity


def check_decision_args(summary, task_id=""):
    require(isinstance(summary, str) and 1 <= len(summary.strip()) <= 4000,
            "INVALID_DECISION", "Use a concise decision summary")


class Service(PlanningService, ExchangeService):
    def __init__(self, workspace: str | Path, *, upstream_checkout=None, board_path=None, hmac_key=None, require_hmac=False):
        self.root = Path(workspace).resolve()
        self.file = self.root / "state.json"
        self.upstream_checkout = upstream_checkout
        self.board_path = board_path
        self.hmac_key = hmac_key
        self.require_hmac = require_hmac

    def authorize(self, command):
        require(command.effect != "native_write", "NATIVE_EXECUTOR_REQUIRED",
                "Native writes require the Machine B executor and exact-path operator acknowledgement")
        require(command.state in ("implemented", "partial"), "UNSUPPORTED", "Command is unavailable")

    def unavailable(self, **arguments):
        raise EdaError("UNSUPPORTED", "Command is unavailable")

    def execute(self, command, arguments):
        """Single command boundary for CLI, stdio MCP and SDK MCP."""
        try:
            self.authorize(command)
            command_envelope(command.input_id, arguments)
            if command.check_args is not None:
                command.check_args(**arguments)
            structure(command.input_id, arguments)
            result = command.handler(self, **arguments)
            result_schema = command.output_id
        except EdaError as exc:
            result = exc.as_dict()
            result_schema = "error.v1"
        except Exception:
            return internal_error()
        try:
            structure(result_schema, result)
            canonical(result)  # Includes native results and refusal details.
        except Exception:
            return internal_error()
        return result

    def _state(self):
        require(self.file.exists(), "NOT_INITIALIZED", "Run init with a supported snapshot")
        state = read_json(self.file)
        require(state["board"].get("schema") == "eda-ai-agent.board.v2", "MIGRATION_REQUIRED",
                "Upgrade the v1 snapshot explicitly and initialize a new workspace")
        return state

    def init(self, board: dict):
        validate_board(board)
        with exclusive(self.root):
            require(not self.file.exists(), "ALREADY_EXISTS", "Refusing to overwrite workspace")
            atomic_json(self.file, {"board": copy.deepcopy(board), "receipts": {}, "events": [], "checkpoints": {}})
        return {"ok": True, "backend": "fixture", "fingerprint": digest(board)}

    def capabilities(self):
        from .capabilities import registry
        return registry()

    def upgrade(self, document, board=None):
        from .migration import upgrade
        return {"ok": True, "document": upgrade(document, board)}

    def _check_native_host(self, requested_board=None):
        require(self.upstream_checkout and self.board_path and ntpath.isabs(self.board_path),
                "NATIVE_HOST_REQUIRED", "Configure the host checkout and absolute board path at launch")
        if requested_board is not None:
            require(ntpath.normcase(ntpath.normpath(requested_board)) ==
                    ntpath.normcase(ntpath.normpath(self.board_path)),
                    "WRONG_BOARD", "Request differs from the configured native document")

    def _native_adapter(self):
        from .native import open_adapter
        self._check_native_host()
        return open_adapter(self.upstream_checkout, self.board_path)

    def native_session(self):
        return {"ok": True, "session": asyncio.run(self._native_adapter().session_info())}

    def native_capture(self):
        from .native import capture
        require(self.upstream_checkout and self.board_path and ntpath.isabs(self.board_path),
                "NATIVE_SESSION_REQUIRED", "Select a native checkout and absolute board path at launch")
        return {"ok": True, "capture": asyncio.run(capture(self._native_adapter()))}

    def native_compile(self, patch, capture):
        from .altium.native_edits import compile_patch
        options = {}
        if self.file.exists():
            state = self._state()
            if state.get("plans") and state["board"]["board_id"] == capture["board"]["board_id"]:
                options = self._inspection_options(state, patch)
        return {"ok": True, "plan": compile_patch(patch, capture, inspection=options)}

    def native_preview(self, request):
        from .native import native_args, retire_waypoints
        native_args(request)
        structure("native-waypoints.v1", request)
        self._check_native_host(request["board_path"])
        retire_waypoints()

    def snapshot(self):
        board = self._state()["board"]
        return {"ok": True, "board": board, "fingerprint": digest(board), "backend": "fixture"}

    def decision(self, summary: str, task_id: str = ""):
        check_decision_args(summary, task_id)
        with exclusive(self.root):
            state = self._state()
            event = {"kind": "decision", "time": now(), "task_id": task_id, "summary": summary,
                     "board_fingerprint": digest(state["board"])}
            state["events"].append(event); atomic_json(self.file, state)
        return {"ok": True, "event": event}

    def propose(self, task: dict, algorithm: str = "astar", max_expansions: int = DEFAULT_EXPANSIONS,
                max_open_set: int = DEFAULT_OPEN_SET, max_corridor_cells: int = DEFAULT_CORRIDOR_CELLS,
                plan_id=None, connection_id=None, authorization_id=None):
        options = dict(algorithm=algorithm, max_expansions=max_expansions, max_open_set=max_open_set,
                       max_corridor_cells=max_corridor_cells)
        return self._plan_proposal(task, plan_id, connection_id, authorization_id, options)

    def preview(self, patch: dict):
        _, report = self._inspect_workspace(self._state(), patch)
        return {"ok": True, "checks": report, "applied": False}

    def apply(self, patch: dict):
        with exclusive(self.root):
            state = self._state()
            result = self._apply_locked(state, patch)
            if not result["replayed"]:
                atomic_json(self.file, state)
            return result

    def _apply_locked(self, state, patch):
        require(isinstance(patch, dict), "INVALID_SCHEMA", "Expected a patch object")
        identity = patch.get("operation_id")
        require(isinstance(identity, str), "INVALID_SCHEMA", "operation_id required")
        payload = digest(patch)
        existing = state["receipts"].get(identity)
        if existing:
            require(existing["payload_fingerprint"] == payload, "IDEMPOTENCY_CONFLICT", "ID reused with different content")
            return {**existing, "replayed": True,
                    "effect_current": existing["after_fingerprint"] == digest(state["board"])}
        require(not (state["board"].get("backend") and identity in state.get("plan_candidates",{})),
                "NATIVE_EXECUTOR_REQUIRED","Record the native executor receipt for this connection")
        after, report = self._inspect_workspace(state, patch)
        checkpoint_id = save_checkpoint(state)
        receipt = {"schema": "eda-ai-agent.receipt.v1", "backend": "fixture",
                   "ok": True, "status": Lifecycle.APPLIED_UNVERIFIED.value, "operation_id": identity,
                   "payload_fingerprint": payload, "before_fingerprint": digest(state["board"]),
                   "after_fingerprint": digest(after), "checkpoint_id": checkpoint_id,
                   "checks": report, "replayed": False, "effect_current": True}
        validate_receipt(receipt)
        state["board"] = after
        self._plan_applied(state, patch, receipt)
        state["receipts"][identity] = receipt
        state["events"].append({"kind": "apply", "time": now(), "receipt": receipt,
                                "decision_summary": patch["task"]["decision_summary"]})
        # Board AND receipt become visible together; crash-before-receipt replay is avoided in this store.
        return receipt

    def verify(self):
        board = self._state()["board"]
        validate_board(board)
        modeled = kernel_board(board)
        violations, connected = collisions(modeled), connected_pad_pairs(modeled)
        needed = {tuple(sorted((a["id"], b["id"]))) for i, a in enumerate(board["pads"])
                  for b in board["pads"][i + 1:] if same_net(a["net"], b["net"])}
        return {"ok": True, "backend": "fixture", "fingerprint": digest(board),
                "checks": check_report({"geometry": "FAIL" if violations else "PASS",
                                        "connectivity": "FAIL" if needed - connected else "PASS",
                                        "native_drc": "NOT_RUN"}, digest(board)),
                "geometry": "FAIL" if violations else "PASS_SUPPORTED_SUBSET", "violations": violations,
                "unconnected_pad_pairs": [list(pair) for pair in sorted(needed - connected)], "native_drc": "NOT_RUN",
                "signal_integrity": "NOT_RUN", "manufacturability": "NOT_RUN",
                "production_acceptance": "BLOCKED" if violations or needed - connected else "INCOMPLETE"}

    def checkpoint(self):
        with exclusive(self.root):
            state = self._state()
            identity = save_checkpoint(state)
            atomic_json(self.file, state)
        return {"ok": True, "checkpoint_id": identity}

    def restore(self, checkpoint_id: str, expected_fingerprint: str):
        with exclusive(self.root):
            state = self._state()
            require(expected_fingerprint == digest(state["board"]), "STALE_SNAPSHOT", "Restore target changed")
            require(checkpoint_id in state["checkpoints"], "NOT_FOUND", "Unknown checkpoint")
            restored = copy.deepcopy(state["checkpoints"][checkpoint_id])
            restored["revision"] = state["board"]["revision"] + 1
            lineage = state.get("plan_checkpoints", {}).get(checkpoint_id, {})
            if state.get("plans"):
                state["plan_owners"] = copy.deepcopy(lineage.get("owners", {}))
            for plan in state.get("plans", {}).values():
                plan["ripped_by"] = copy.deepcopy(lineage.get("ripped_by", {}).get(plan["id"], []))
                cycles = lineage.get("cycles", {}).get(plan["id"], {})
                for c in plan["connections"]:
                    if c["id"] in cycles:
                        c.update(status="blocked", last_failure=copy.deepcopy(cycles[c["id"]]))
                        c.pop("verification", None)
                        continue
                    cycle_blocked = (c["status"] == "blocked"
                                     and c.get("last_failure", {}).get("code") == "REPAIR_CYCLE")
                    if c["status"] in {"applied", "verified", "proposed"} or cycle_blocked:
                        c["status"] = "pending"
                        c.pop("verification", None)
            state["board"] = restored
            state["events"].append({"kind": "restore", "time": now(), "checkpoint_id": checkpoint_id})
            atomic_json(self.file, state)
        return {"ok": True, "fingerprint": digest(restored), "backend": "fixture"}

    def history(self):
        return {"ok": True, "events": self._state()["events"]}

    def export_bundle(self, patch: dict):
        with exclusive(self.root):
            state = self._state()
            board = state["board"]
            after, _ = self._inspect_workspace(state, patch)
            key = key_bytes(self.hmac_key)
            require(key is not None or not self.require_hmac, "HMAC_REQUIRED", "Export requires an operator key")
            job = register(self, fixture_job(board, patch, digest(after), key, **export_context(state, patch)))
            payload = {"backend": "fixture", "version": __version__, "board": board, "patch": patch, "job": job}
            return {"schema": "eda-ai-agent.bundle.v1", "payload": payload, "sha256": digest(payload)}

    def bundle_export(self, patch):
        return {"ok": True, "bundle": self.export_bundle(patch)}

    def run_bundle(self, bundle: dict):
        check_bundle_fields(bundle)
        structure("bundle.v1", bundle)
        payload = bundle["payload"]
        require(bundle["sha256"] == digest(payload), "INTEGRITY_FAILURE", "Bundle changed in transit")
        require(payload["version"] == __version__, "VERSION_MISMATCH", "Use the same runtime release")
        board, patch = payload["board"], payload["patch"]
        job = payload.get("job")
        key = key_bytes(self.hmac_key)
        if job is None:
            require(key is None and not self.require_hmac, "HMAC_REQUIRED", "Legacy fixture package is unsigned")
            if "plan_ref" in patch or "repair" in patch:
                require(self.file.exists(), "OUT_OF_SCOPE", "Planned replay requires the issuing registry")
                state = self._state()
                old = state["receipts"].get(patch["operation_id"])
                if old:
                    require(old["before_fingerprint"] == digest(board) and old["payload_fingerprint"] == digest(patch),
                            "IDEMPOTENCY_CONFLICT", "Legacy bundle differs from the recorded edit")
                    after_digest = old["after_fingerprint"]
                else:
                    after, _ = inspect_patch(board, patch, **self._inspection_options(state, patch))
                    after_digest = digest(after)
            else:
                after, _ = inspect_patch(board, patch)
                after_digest = digest(after)
            job = fixture_job(board, patch, after_digest)
        else:
            from .jobs import validate_job
            checked = validate_job(job, key, self.require_hmac)
            require(checked.get("fixture_board") == board and job_patch(checked) == patch,
                    "INTEGRITY_FAILURE", "Fixture wrapper and job differ")
        return run_fixture(self, job, key=key, require_hmac=self.require_hmac, legacy_receipt=True)
