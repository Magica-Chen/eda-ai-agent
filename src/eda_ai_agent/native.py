"""Deprecated waypoint journal and the document-bound native read adapter."""
from __future__ import annotations

import ntpath
import re
from pathlib import Path
from .altium.adapter import AltiumAdapter
from .altium.bridge import PIN, PinnedUpstreamTransport
from .errors import EdaError, require
from .storage import digest, exclusive, read_json


def open_adapter(checkout, board):
    return AltiumAdapter(PinnedUpstreamTransport(checkout), board)


async def capture(adapter):
    session = await adapter.session_info()
    geometry = await adapter.read_sections(("board", "components", "pads", "copper", "rules", "classes"))
    return {"board_path": session["board_path"], "raw_geometry": geometry.raw, "backend": geometry.backend,
            "geometry_fingerprint": digest(geometry.fields), "units": "coord", "native_drc": "NOT_RUN",
            "rule_fingerprint": "NOT_IMPLEMENTED", "source_commit": PIN["commit"]}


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
    points = request.get("waypoints")
    require(isinstance(points, list) and 1 <= len(points) <= 16, "EDIT_BUDGET_EXCEEDED", "One connection, 1..16 waypoints")
    def checked_layer(point):
        require(isinstance(point, dict) and type(point.get("x")) is int and type(point.get("y")) is int,
                "INVALID_SCHEMA", "Waypoint x/y must be integer micrometres")
        require(set(point) <= {"x", "y", "layer"}, "UNSUPPORTED_CONSTRAINT", "Unsupported waypoint fields")
        layer = point.get("layer")
        require(isinstance(layer, str) and layer and not any(c in layer for c in ",|;\n\r"), "INVALID_SCHEMA", "Explicit native layer name required")
        return layer
    start_layer = checked_layer(request.get("start"))
    layers = [checked_layer(point) for point in points]
    require(all(layer == start_layer for layer in layers), "UNSUPPORTED_VIA", "Native probe is single layer only")
    positive(request.get("width_um"))
    positive(request.get("clearance_um"))


def retire_waypoints():
    raise EdaError("NATIVE_PROBE_DEPRECATED", "Waypoint probe is retired pending the native patch executor")


async def native_attempt(port, root: Path, request: dict, commit: bool = False, operator_ack: str = ""):
    """Recognize old receipts for existing callers. New operations stop before any port access."""
    native_args(request)
    if not commit:
        retire_waypoints()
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
        retire_waypoints()
