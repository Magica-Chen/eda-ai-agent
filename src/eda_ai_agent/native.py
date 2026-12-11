"""Experimental Machine-B adapter; imports, but does not vendor, upstream code.

Uses the pinned eda-agent DelphiScript bridge and its explicit waypoint helper.
Never exposes generic script/process execution or any autorouter. Native safety
is NOT equivalent to the atomic fixture store. Run only on a disposable board.
"""
from __future__ import annotations
import asyncio
import math
import ntpath
import re
import subprocess
import sys
from pathlib import Path
from .errors import EdaError, require
from .storage import atomic_json, digest, exclusive, read_json

UPSTREAM_COMMIT = "ba0a11494a9f870b0640615fe6f0758451e41467"


class _ToolCollector:
    def __init__(self):
        self.tools = {}
    def tool(self, *args, **kwargs):
        def register(fn):
            self.tools[fn.__name__] = fn
            return fn
        return register


class UpstreamPort:
    def __init__(self, checkout: str):
        require(sys.platform == "win32", "WINDOWS_REQUIRED", "Altium adapter runs on Machine B / Windows")
        repo = Path(checkout).resolve()
        try:
            revision = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"],
                                      check=True, capture_output=True, text=True, timeout=10).stdout.strip()
            dirty = subprocess.run(["git", "-C", str(repo), "status", "--porcelain"],
                                   check=True, capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            raise EdaError("UPSTREAM_NOT_INSTALLED", "Supply a clean pinned upstream checkout") from exc
        require(revision == UPSTREAM_COMMIT and not dirty, "UPSTREAM_VERSION_MISMATCH",
                "Native adapter is qualified against one clean source revision only", expected=UPSTREAM_COMMIT)
        sys.path.insert(0, str(repo / "src"))
        try:
            import eda_agent
            from eda_agent.bridge import get_bridge
            from eda_agent.tools.copper_edit import register_copper_edit_tools
        except ImportError as exc:
            raise EdaError("UPSTREAM_NOT_INSTALLED", "Install upstream dependencies in the Machine B environment") from exc
        require(Path(eda_agent.__file__).resolve().is_relative_to(repo), "UPSTREAM_VERSION_MISMATCH", "Another upstream install was imported")
        self.bridge = get_bridge()
        collector = _ToolCollector()
        register_copper_edit_tools(collector)
        self._route = collector.tools["pcb_route_path"]

    async def capture(self, board_path: str):
        async def verify_focus():
            head = await self.bridge.send_command_async("pcb.get_layout_model", {"section": "board"}, timeout=120.0)
            actual = str((head or {}).get("file", ""))
            require(ntpath.normcase(ntpath.normpath(actual)) == ntpath.normcase(ntpath.normpath(board_path)),
                    "WRONG_BOARD", "Focused native document differs", actual=actual, expected=board_path)
        await verify_focus()
        geometry = await self.bridge.send_command_async("generic.get_pcb_geometry", {}, timeout=120.0)
        require(isinstance(geometry, dict) and "error" not in geometry, "CAPTURE_FAILED", "Invalid raw geometry response")
        await verify_focus()
        return {"board_path": board_path, "raw_geometry": geometry, "geometry_fingerprint": digest(geometry),
                "units": "upstream_mil", "native_drc": "NOT_RUN",
                "rule_fingerprint": "NOT_IMPLEMENTED", "source_commit": UPSTREAM_COMMIT}

    async def route_waypoints(self, args: dict, dry_run: bool):
        return await self._route(**args, dry_run=dry_run)


def native_args(request: dict):
    require(isinstance(request, dict) and request.get("schema") == "eda-ai-agent.native-waypoints.v1",
            "INVALID_SCHEMA", "Native waypoint request schema required")
    require(set(request) <= {"schema", "mode", "operation_id", "units", "board_path", "base_geometry_fingerprint", "net", "start", "waypoints", "width_um", "clearance_um", "decision_summary"}, "UNSUPPORTED_CONSTRAINT", "Native probe cannot enforce extra requirements")
    require(request.get("mode") == "agent_only" and request.get("units") == "um", "POLICY_DENIED", "Explicit agent_only coordinates in um required")
    board = request.get("board_path", "")
    require(isinstance(board, str) and ntpath.isabs(board) and board.lower().endswith("_eda_ai_test.pcbdoc"),
            "TEST_BOARD_REQUIRED", "Native experiments require an absolute *_eda_ai_test.PcbDoc path")
    require(isinstance(request.get("decision_summary"), str) and request["decision_summary"].strip(), "MISSING_DECISION", "Decision summary required")
    require(isinstance(request.get("operation_id"), str) and re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", request["operation_id"]),
            "INVALID_SCHEMA", "Invalid operation ID")
    require(isinstance(request.get("net"), str) and request["net"] and not any(c in request["net"] for c in ",|;\n\r"),
            "INVALID_SCHEMA", "Net name contains unsupported transport delimiters")
    def positive(value):
        require(type(value) is int and value > 0, "INVALID_SCHEMA", "Positive integer micrometres required")
        return value / 25.4
    points = request.get("waypoints")
    require(isinstance(points, list) and 1 <= len(points) <= 16, "EDIT_BUDGET_EXCEEDED", "One connection, 1..16 waypoints")
    def convert(point):
        require(isinstance(point, dict) and type(point.get("x")) is int and type(point.get("y")) is int,
                "INVALID_SCHEMA", "Waypoint x/y must be integer micrometres")
        require(set(point) <= {"x", "y", "layer"}, "UNSUPPORTED_CONSTRAINT", "Unsupported waypoint fields")
        layer = point.get("layer")
        require(isinstance(layer, str) and layer and not any(c in layer for c in ",|;\n\r"), "INVALID_SCHEMA", "Explicit native layer name required")
        return {"x": point["x"] / 25.4, "y": point["y"] / 25.4, "layer": layer}
    start = convert(request.get("start"))
    converted = [convert(p) for p in points]
    # Deliberately no native vias yet: less recovery surface for first real probe.
    require(all(p["layer"] == start["layer"] for p in converted), "UNSUPPORTED_VIA", "Native probe is single layer only")
    return {"expect_file": board, "net": request["net"], "start": start, "waypoints": converted,
            "layer": start["layer"], "width": positive(request.get("width_um")),
            "clearance": positive(request.get("clearance_um"))}


async def _preview_waypoints(port, request, args):
    before = await port.capture(request["board_path"])
    require(before["geometry_fingerprint"] == request.get("base_geometry_fingerprint"),
            "STALE_SNAPSHOT", "Native geometry changed; recapture and revise")
    preview = await port.route_waypoints(args, dry_run=True)
    require(isinstance(preview, dict) and not preview.get("error") and not preview.get("clashes"),
            "NATIVE_PRECHECK_REJECTED", "Upstream waypoint precheck refused", result=preview)
    require(bool(preview.get("tracks")) and not preview.get("vias"), "INVALID_ROUTE_GEOMETRY", "Expected a nonempty single-layer track proposal")
    return before, preview


async def preview_result(port, request, args):
    _, preview = await _preview_waypoints(port, request, args)
    return {"ok": True, "status": "PREVIEW_ONLY", "native_result": preview,
            "native_drc": "NOT_RUN", "production_acceptance": "INCOMPLETE"}


async def native_attempt(port, root: Path, request: dict, commit: bool = False, operator_ack: str = ""):
    args = native_args(request)
    if not commit:
        return await preview_result(port, request, args)
    require(operator_ack == request["board_path"], "OPERATOR_APPROVAL_REQUIRED", "Acknowledge the exact disposable native document path")
    with exclusive(root):
        receipt_file = root / (request["operation_id"] + ".json")
        payload_hash = digest(request)
        if receipt_file.exists():
            record = read_json(receipt_file)
            require(record["request_hash"] == payload_hash, "IDEMPOTENCY_CONFLICT", "Native operation ID reused")
            require(record["status"] not in ("SENT", "IN_DOUBT"), "RECOVERY_REQUIRED",
                    "Do not retry uncertain native writes; reconcile actual board first")
            return {**record, "replayed": True}
        before, preview = await _preview_waypoints(port, request, args)
        # Recheck just before dispatch. Human/other-client edits remain an unresolved race.
        fresh = await port.capture(request["board_path"])
        require(fresh["geometry_fingerprint"] == before["geometry_fingerprint"], "STALE_SNAPSHOT", "Board changed during preview")
        record = {"status": "SENT", "request_hash": payload_hash, "request": request,
                  "before": before, "native_drc": "NOT_RUN", "production_acceptance": "INCOMPLETE"}
        atomic_json(receipt_file, record)
        try:
            result = await port.route_waypoints(args, dry_run=False)
            record["native_result"] = result
            if not isinstance(result, dict):
                raise RuntimeError("Invalid native response")
            placed = result.get("placed", {}).get("tracks", {})
            require(result.get("written") is True and placed.get("failed") == 0 and
                    placed.get("placed") == len(preview["tracks"]), "NATIVE_PARTIAL_OR_REFUSED", "Do not assume write completed", result=result)
            record["after"] = await port.capture(request["board_path"])
            record["status"] = "APPLIED_UNVERIFIED_NATIVE"
            record["ok"] = True
            record["next"] = "Inspect readback, run native DRC, save/reload and reconcile. No automatic save or rollback was performed."
        except Exception as exc:
            record["status"] = "IN_DOUBT"
            record["ok"] = False
            record["error"] = str(exc)
        atomic_json(receipt_file, record)
        return record
