"""Dependency-free legacy MCP stdio adapter, pinned to protocol 2025-11-25.

This small subset implements initialization, ping, tools/list and tools/call.
It is not the newer stateless 2026 protocol; use mcp_sdk.py for the official SDK.
No HTTP, arbitrary file access, client sampling, background tasks or native writes.
"""
from __future__ import annotations
import json
import sys
from . import __version__
from .capabilities import visible
from .errors import EdaError


INSTRUCTIONS = ("Agent-only fixture operations. Read capabilities. Never report fixture checks as Altium DRC. "
                "No native writes through this adapter.")


class Tools:
    def __init__(self, service):
        self.service = service
        self.commands = {c.tool_name: c for c in visible("mcp")}

    def list(self):
        return [command.tool() for command in self.commands.values()]

    def call(self, name, arguments):
        command = self.commands.get(name)
        if command is None:
            return EdaError("UNKNOWN_TOOL", "Unknown tool").as_dict()
        return self.service.execute(command, arguments)


def tool_result(data):
    return {"content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False, allow_nan=False)}],
            "structuredContent": data, "isError": not data["ok"]}


class Protocol:
    def __init__(self, service):
        self.tools = Tools(service)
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
                      "instructions": INSTRUCTIONS}
        elif method == "ping":
            result = {}
        elif not self.initialized:
            return error(-32000, "Initialization and initialized notification required")
        elif method == "tools/list":
            result = {"tools": self.tools.list()}
        elif method == "tools/call":
            name, arguments = params.get("name"), params.get("arguments")
            if arguments is None:
                arguments = {}
            if not isinstance(name, str) or not isinstance(arguments, dict):
                return error(-32602, "Expected a tool name and an arguments object")
            result = tool_result(self.tools.call(name, arguments))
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
