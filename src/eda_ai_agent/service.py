"""One application service shared by CLI and MCP.

The fixture store supports real atomic file writes and recovery. It does NOT
pretend those guarantees automatically hold inside Altium.
"""
from __future__ import annotations
import copy
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from . import __version__
from .errors import require, EdaError
from .geometry import (capsule, collisions, connected_pad_pairs, copper, distance,
                       occupied_layers, octilinear, overlap_length, segment_distance)
from .model import validate_board, validate_task
from .routing import propose
from .storage import atomic_json, digest, exclusive, read_json


def now():
    return datetime.now(timezone.utc).isoformat()


def inspect_patch(board: dict, patch: dict) -> tuple[dict, dict]:
    validate_board(board)
    require(isinstance(patch, dict) and patch.get("schema") == "eda-ai-agent.patch.v1", "INVALID_SCHEMA", "Unknown patch schema")
    require(set(patch) <= {"schema", "operation_id", "base_fingerprint", "board_id", "task", "delete_ids", "add_tracks", "add_vias", "evidence"}, "UNSUPPORTED_PATCH_FIELD", "Unknown mutation fields are not ignored")
    require(patch.get("board_id") == board["board_id"], "WRONG_BOARD", "Patch targets another board")
    require(patch.get("base_fingerprint") == digest(board), "STALE_SNAPSHOT", "Re-read before replanning")
    require(isinstance(patch.get("operation_id"), str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", patch["operation_id"]),
            "INVALID_SCHEMA", "Invalid operation ID")
    task = validate_task(board, patch.get("task", {}))
    for key in ("add_tracks", "add_vias", "delete_ids"):
        require(isinstance(patch.get(key), list), "INVALID_SCHEMA", f"{key} required")
    require(len(patch["add_tracks"]) + len(patch["add_vias"]) <= 256 and len(patch["delete_ids"]) <= 32,
            "EDIT_BUDGET_EXCEEDED", "Bounded patches only (256 additions, 32 deletions)")
    require(patch["add_tracks"] or patch["add_vias"], "EMPTY_PATCH", "A route patch must create copper")
    require(len(set(patch["delete_ids"])) == len(patch["delete_ids"]), "INVALID_SCHEMA", "Duplicate deletions")
    require(set(patch["delete_ids"]) <= set(task.get("allow_delete_ids", [])), "OUT_OF_SCOPE", "Deletion not authorized by task")
    require(task["net"] not in board.get("protected_nets", []), "PROTECTED_OBJECT", "Task net is protected")
    deletable = {t["id"]: t for t in board["tracks"] + board["vias"]}
    for identity in patch["delete_ids"]:
        require(identity in deletable, "NOT_FOUND", "Unknown copper deletion", object_id=identity)
        item = deletable[identity]
        require(not item.get("locked") and item["net"] == task["net"], "PROTECTED_OBJECT", "Protected or foreign copper")
    after = copy.deepcopy(board)
    for kind in ("tracks", "vias"):
        after[kind] = [t for t in after[kind] if t["id"] not in patch["delete_ids"]] + copy.deepcopy(patch["add_" + kind])
    validate_board(after)
    ids_before = {t["id"] for t in copper(board)} | {k["id"] for k in board["keepouts"]}
    additions = patch["add_tracks"] + patch["add_vias"]
    require(not ids_before & {t["id"] for t in additions}, "ID_REUSE", "New objects require new IDs")
    c = task["corridor"]
    for item in additions:
        require(item["net"] == task["net"] and not item.get("locked"), "OUT_OF_SCOPE", "New copper must belong to task net")
        require(set(occupied_layers(item)) <= set(task["allowed_layers"]), "OUT_OF_SCOPE", "Layer not authorized")
        a, b, radius = capsule(item)
        require(all(c[0] + radius <= p[0] <= c[2] - radius and c[1] + radius <= p[1] <= c[3] - radius for p in (a, b)),
                "OUT_OF_SCOPE", "Entire copper capsule must stay inside corridor")
    for track in patch["add_tracks"]:
        require(track["width_um"] == task["width_um"] and octilinear(track["a"], track["b"]),
                "INVALID_ROUTE_GEOMETRY", "Width/angle not permitted by task")
        for other in after["tracks"]:
            if other["id"] != track["id"] and other["net"] == track["net"] and other["layer"] == track["layer"]:
                require(overlap_length(track, other) < 1e-7, "OVERLAPPING_COPPER", "Delete/replace old copper; do not stack duplicate segments")
    require(len(patch["add_vias"]) <= task["max_vias"], "VIA_BUDGET_EXCEEDED", "Too many vias")
    for via in patch["add_vias"]:
        require(via["radius_um"] * 2 == task.get("via_diameter_um") and via["drill_um"] == task.get("via_drill_um")
                and via["layers"] == board["layers"], "UNSUPPORTED_VIA", "Only task-sized through vias supported")
    # Alpha intentionally requires a clean modeled board rather than hiding old violations.
    violations = collisions(after)
    require(not violations, "GEOMETRY_REJECTED", "Modeled clearance checks failed", violations=violations[:32])
    before_pairs, after_pairs = connected_pad_pairs(board), connected_pad_pairs(after)
    target = tuple(sorted((task["source"], task["target"])))
    require(target in after_pairs, "NOT_CONNECTED", "Candidate does not physically connect target pads")
    require(before_pairs <= after_pairs, "CONNECTIVITY_REGRESSION", "Previously connected pad pairs were broken",
            lost=sorted(before_pairs - after_pairs))
    # Every added object must be in the source pad's connected component.
    items = {x["id"]: x for x in copper(after) if x["net"] == task["net"]}
    reachable, queue = {task["source"]}, [task["source"]]
    while queue:
        item = items[queue.pop()]; a, b, ra = capsule(item)
        for identity, other in items.items():
            if identity in reachable or not set(occupied_layers(item)) & set(occupied_layers(other)):
                continue
            d, e, rb = capsule(other)
            if segment_distance(a, b, d, e) <= ra + rb + 1e-7:
                reachable.add(identity); queue.append(identity)
    require({x["id"] for x in additions} <= reachable, "STRAY_COPPER", "Candidate includes disconnected extra copper")
    report = {"geometry": "PASS_SUPPORTED_SUBSET", "target_connectivity": "PASS",
              "existing_connectivity": "PRESERVED", "native_drc": "NOT_RUN",
              "production_acceptance": "INCOMPLETE"}
    return after, report


class Service:
    def __init__(self, workspace: str | Path):
        self.root = Path(workspace).resolve()
        self.file = self.root / "state.json"

    def _state(self):
        require(self.file.exists(), "NOT_INITIALIZED", "Run init with a supported snapshot")
        return read_json(self.file)

    def init(self, board: dict):
        validate_board(board)
        with exclusive(self.root):
            require(not self.file.exists(), "ALREADY_EXISTS", "Refusing to overwrite workspace")
            atomic_json(self.file, {"board": copy.deepcopy(board), "receipts": {}, "events": [], "checkpoints": {}})
        return {"ok": True, "backend": "fixture", "fingerprint": digest(board)}

    def capabilities(self):
        return {"project": "eda-ai-agent", "version": __version__, "backend": "fixture",
                "policy": "agent_only", "native_altium_validated": False,
                "supported": ["snapshot", "decision_log", "local_astar", "local_dijkstra", "patch_preview",
                              "patch_apply", "checkpoint", "restore", "replay_bundle", "verify_subset"],
                "not_supported": ["whole_board_autoroute", "push_and_shove", "native_snapshot_normalization",
                                  "native_patch_transaction", "differential_pair", "length_tuning",
                                  "polygon_connectivity", "schematic_mutations", "library_mutations", "manufacturing_export"],
                "note": "Native bridge capture/probe commands are separate experimental operator tools."}

    def snapshot(self):
        board = self._state()["board"]
        return {"ok": True, "board": board, "fingerprint": digest(board), "backend": "fixture"}

    def decision(self, summary: str, task_id: str = ""):
        require(isinstance(summary, str) and 1 <= len(summary.strip()) <= 4000, "INVALID_DECISION", "Use a concise decision summary")
        with exclusive(self.root):
            state = self._state()
            event = {"kind": "decision", "time": now(), "task_id": task_id, "summary": summary,
                     "board_fingerprint": digest(state["board"])}
            state["events"].append(event); atomic_json(self.file, state)
        return {"ok": True, "event": event}

    def propose(self, task: dict, algorithm: str = "astar", max_expansions: int = 50000):
        board = self._state()["board"]
        patch = propose(board, task, algorithm, max_expansions)
        _, report = inspect_patch(board, patch)
        return {"ok": True, "candidate": patch, "checks": report, "applied": False}

    def preview(self, patch: dict):
        _, report = inspect_patch(self._state()["board"], patch)
        return {"ok": True, "checks": report, "applied": False}

    def apply(self, patch: dict):
        with exclusive(self.root):
            state = self._state()
            identity = patch.get("operation_id")
            require(isinstance(identity, str), "INVALID_SCHEMA", "operation_id required")
            payload = digest(patch)
            existing = state["receipts"].get(identity)
            if existing:
                require(existing["payload_fingerprint"] == payload, "IDEMPOTENCY_CONFLICT", "ID reused with different content")
                return {**existing, "replayed": True,
                        "effect_current": existing["after_fingerprint"] == digest(state["board"])}
            after, report = inspect_patch(state["board"], patch)
            checkpoint_id = uuid.uuid4().hex
            state["checkpoints"][checkpoint_id] = copy.deepcopy(state["board"])
            after["revision"] = state["board"]["revision"] + 1
            receipt = {"ok": True, "status": "APPLIED_FIXTURE_ONLY", "operation_id": identity,
                       "payload_fingerprint": payload, "before_fingerprint": digest(state["board"]),
                       "after_fingerprint": digest(after), "checkpoint_id": checkpoint_id,
                       "checks": report, "replayed": False, "effect_current": True}
            state["board"] = after
            state["receipts"][identity] = receipt
            state["events"].append({"kind": "apply", "time": now(), "receipt": receipt,
                                    "decision_summary": patch["task"]["decision_summary"]})
            # Board AND receipt become visible together; crash-before-receipt replay is avoided in this store.
            atomic_json(self.file, state)
            return receipt

    def verify(self):
        board = self._state()["board"]
        validate_board(board)
        violations, connected = collisions(board), connected_pad_pairs(board)
        needed = {tuple(sorted((a["id"], b["id"]))) for i, a in enumerate(board["pads"])
                  for b in board["pads"][i + 1:] if a["net"] == b["net"]}
        return {"ok": True, "backend": "fixture", "fingerprint": digest(board),
                "geometry": "FAIL" if violations else "PASS_SUPPORTED_SUBSET", "violations": violations,
                "unconnected_pad_pairs": sorted(needed - connected), "native_drc": "NOT_RUN",
                "signal_integrity": "NOT_RUN", "manufacturability": "NOT_RUN",
                "production_acceptance": "BLOCKED" if violations or needed - connected else "INCOMPLETE"}

    def checkpoint(self):
        with exclusive(self.root):
            state = self._state(); identity = uuid.uuid4().hex
            state["checkpoints"][identity] = copy.deepcopy(state["board"])
            atomic_json(self.file, state)
        return {"ok": True, "checkpoint_id": identity}

    def restore(self, checkpoint_id: str, expected_fingerprint: str):
        with exclusive(self.root):
            state = self._state()
            require(expected_fingerprint == digest(state["board"]), "STALE_SNAPSHOT", "Restore target changed")
            require(checkpoint_id in state["checkpoints"], "NOT_FOUND", "Unknown checkpoint")
            restored = copy.deepcopy(state["checkpoints"][checkpoint_id])
            restored["revision"] = state["board"]["revision"] + 1
            state["board"] = restored
            state["events"].append({"kind": "restore", "time": now(), "checkpoint_id": checkpoint_id})
            atomic_json(self.file, state)
        return {"ok": True, "fingerprint": digest(restored), "backend": "fixture"}

    def history(self):
        return {"ok": True, "events": self._state()["events"]}

    def export_bundle(self, patch: dict):
        self.preview(patch)
        payload = {"schema": "eda-ai-agent.bundle.v1", "backend": "fixture", "version": __version__,
                   "board": self._state()["board"], "patch": patch}
        return {"payload": payload, "sha256": digest(payload)}

    def run_bundle(self, bundle: dict):
        require(isinstance(bundle, dict) and isinstance(bundle.get("payload"), dict), "INVALID_BUNDLE", "Invalid bundle")
        payload = bundle["payload"]
        require(bundle.get("sha256") == digest(payload), "INTEGRITY_FAILURE", "Bundle changed in transit")
        require(payload.get("schema") == "eda-ai-agent.bundle.v1" and payload.get("backend") == "fixture",
                "INVALID_BUNDLE", "Only fixture replay bundles implemented")
        require(payload.get("version") == __version__, "VERSION_MISMATCH", "Use the same runtime release")
        if not self.file.exists():
            self.init(payload["board"])
        return self.apply(payload["patch"])
