"""Dependency-free legacy MCP stdio adapter, pinned to protocol 2025-11-25.

This small subset implements initialization, ping, tools/list and tools/call.
It is not the newer stateless 2026 protocol; use mcp_sdk.py for the official SDK.
No HTTP, arbitrary file access, client sampling, background tasks or native writes.
"""
from __future__ import annotations
import inspect
import json
import sys
from . import __version__
from .errors import EdaError


def definitions(service):
    obj = {"type": "object"}
    string = {"type": "string"}
    return {
        "eda_capabilities": (service.capabilities, {}, [], True, "Inspect supported operations and validation status."),
        "eda_snapshot": (service.snapshot, {}, [], True, "Read current fixture board and fingerprint."),
        "eda_decision_record": (service.decision, {"summary": string, "task_id": string}, ["summary"], False, "Record a concise design decision, not private reasoning."),
        "eda_route_propose": (service.propose, {"task": obj, "algorithm": {"type": "string", "enum": ["astar", "dijkstra"]}, "max_expansions": {"type": "integer", "minimum": 1, "maximum": 200000}}, ["task"], True, "Generate one bounded local candidate; never autoroute the board."),
        "eda_patch_preview": (service.preview, {"patch": obj}, ["patch"], True, "Check a candidate without editing."),
        "eda_patch_apply": (service.apply, {"patch": obj}, ["patch"], False, "Apply a checked fixture patch with idempotency and a checkpoint. Not native Altium."),
        "eda_verify": (service.verify, {}, [], True, "Check modeled geometry/connectivity. Native DRC remains NOT_RUN."),
        "eda_checkpoint_create": (service.checkpoint, {}, [], False, "Create a fixture checkpoint."),
        "eda_checkpoint_restore": (service.restore, {"checkpoint_id": string, "expected_fingerprint": string}, ["checkpoint_id", "expected_fingerprint"], False, "Restore a fixture checkpoint only if current state matches."),
        "eda_history": (service.history, {}, [], True, "Read public decisions and operation receipts.")
    }


class Protocol:
    def __init__(self, service):
        self.tools = definitions(service)
        self.negotiated = self.initialized = False

    def dispatch(self, message):
        identity = message.get("id") if isinstance(message, dict) else None
        def error(code, text):
            return {"jsonrpc": "2.0", "id": identity, "error": {"code": code, "message": text}}
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return error(-32600, "Invalid Request")
        method = message["method"]
        params = message.get("params", {})
        if "id" not in message:
            if method == "notifications/initialized" and self.negotiated:
                self.initialized = True
            return None
        if not isinstance(params, dict):
            return error(-32602, "params must be an object")
        if method == "initialize":
            if self.negotiated:
                return error(-32600, "Already initialized")
            if not isinstance(params.get("protocolVersion"), str):
                return error(-32602, "protocolVersion required")
            self.negotiated = True
            result = {"protocolVersion": "2025-11-25", "capabilities": {"tools": {"listChanged": False}},
                      "serverInfo": {"name": "eda-ai-agent", "version": __version__},
                      "instructions": "Agent-only fixture operations. Read capabilities. Never report fixture checks as Altium DRC. No native writes through this adapter."}
        elif method == "ping":
            result = {}
        elif not self.initialized:
            return error(-32000, "Initialization and initialized notification required")
        elif method == "tools/list":
            result = {"tools": [{"name": name, "description": desc,
                                 "inputSchema": {"type": "object", "properties": props, "required": required, "additionalProperties": False},
                                 "annotations": {"readOnlyHint": readonly, "destructiveHint": not readonly,
                                                 "openWorldHint": False}}
                                for name, (_, props, required, readonly, desc) in self.tools.items()]}
        elif method == "tools/call":
            name, arguments = params.get("name"), params.get("arguments", {})
            if name not in self.tools:
                return error(-32602, "Unknown tool")
            if not isinstance(arguments, dict):
                return error(-32602, "arguments must be an object")
            function = self.tools[name][0]
            try:
                inspect.signature(function).bind(**arguments)
            except TypeError as exc:
                return error(-32602, str(exc))
            try:
                data = function(**arguments)
                failed = data.get("ok") is False
            except EdaError as exc:
                data, failed = exc.as_dict(), True
            except (TypeError, KeyError, ValueError, OSError) as exc:
                data, failed = {"ok": False, "error": {"code": "INVALID_INPUT_OR_IO", "message": str(exc)}}, True
            result = {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, allow_nan=False)}],
                      "structuredContent": data, "isError": failed}
        else:
            return error(-32601, "Method not found")
        return {"jsonrpc": "2.0", "id": identity, "result": result}


def serve(service, reader=None, writer=None):
    reader, writer = reader or sys.stdin, writer or sys.stdout
    protocol = Protocol(service)
    while True:
        line = reader.readline(4 * 1024 * 1024 + 1)
        if not line:
            break
        if len(line) > 4 * 1024 * 1024:
            # Close the connection rather than process a truncated request.
            print("MCP message too large", file=sys.stderr); break
        try:
            msg = json.loads(line, parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))
            response = protocol.dispatch(msg)
        except (ValueError, TypeError):
            response = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}}
        if response is not None:
            writer.write(json.dumps(response, ensure_ascii=False, allow_nan=False) + "\n")
            writer.flush()
