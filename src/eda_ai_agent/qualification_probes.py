"""Record and replay the qualification runner's read-only bridge and frontend probes."""

import asyncio
import io
import json
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory

from .altium.adapter import AltiumAdapter
from .altium.bridge import WireReply
from .errors import EdaError, require
from .storage import strict_loads


class WireError(Exception):
    def __init__(self, code, details):
        super().__init__(str(code))
        self.code, self.details = code, details


class ProbeTransport:
    """The same adapter issues the calls at capture and offline replay."""

    def __init__(self, backend, events, live=None):
        self.backend, self.events, self.live = backend, events, live
        self.position = 0

    def instance_info(self):
        return {}  # The identity probe only consumes the ping and front document.

    async def _exchange(self, verb, params):
        require(verb.effect == "read", "INVALID_EVIDENCE", "Probe must be read-only")
        entry = dict(verb=verb.wire, params=params)
        if self.live is not None:
            try:
                raw = (await self.live._exchange(verb, params)).data
            except Exception as exc:
                code = getattr(exc, "code", "ALTIUM_TIMEOUT" if isinstance(exc, TimeoutError) else None)
                details = getattr(exc, "details", {}) or {}
                # Keep the bridge's classification input and the operator's modal diagnosis.
                portable = {
                    k: details[k] for k in ("request_withdrawn", "blocked_after_seconds") if k in details
                }
                if isinstance(details.get("dialogs"), dict) and "summary" in details["dialogs"]:
                    portable["dialogs"] = {"summary": details["dialogs"]["summary"]}
                if "raised_by" in details:
                    owner = details["raised_by"]
                    portable["raised_by"] = (
                        {k: owner[k] for k in ("session", "command", "yours") if k in owner}
                        if isinstance(owner, dict)
                        else None
                    )
                self.events.append(dict(entry, failure=dict(code=code, details=portable)))
                raise
            self.events.append(dict(entry, raw=raw))
        else:
            require(self.position < len(self.events), "INVALID_EVIDENCE", "Incomplete wire transcript")
            event = self.events[self.position]
            self.position += 1
            require(
                all(event[k] == v for k, v in entry.items()), "INVALID_EVIDENCE", "Probe request differs"
            )
            if "failure" in event:
                raise WireError(**event["failure"])
            raw = event["raw"]
        if isinstance(raw, dict):
            require(
                raw.get("backend", self.backend) == self.backend,
                "BACKEND_MISMATCH",
                "Wire provenance differs",
            )
        return WireReply(self.backend, raw)


def identity_probe(backend, board, events, live=None):
    transport = ProbeTransport(backend, events, live)
    adapter = AltiumAdapter(transport, board)
    try:
        # _dispatch passes every raw reply through parse_reply, including ping and identity reads.
        asyncio.run(adapter.layer_info())
        code = "OK"
    except EdaError as exc:
        code = exc.code
    require(
        live is not None or transport.position == len(events), "INVALID_EVIDENCE", "Extra probe replies"
    )
    return code


class LoseWriteReply:
    """Explicit B10 setup: Altium consumes the write, the executor loses its response."""

    def __init__(self, transport, wire):
        self.transport, self.wire = transport, wire

    def __getattr__(self, name):
        return getattr(self.transport, name)

    async def _exchange(self, verb, params):
        reply = await self.transport._exchange(verb, params)
        if verb.wire == self.wire:
            self.wire = None
            raise TimeoutError("Qualification dropped the consumed write acknowledgement")
        return reply


def frontend_probes(board):
    from . import cli
    from .mcp_server import Protocol
    from .service import Service

    results = {"cli": [], "mcp": []}
    with TemporaryDirectory() as tmp:
        protocol = Protocol(Service(Path(tmp) / "mcp"))

        def send(method, params, serial=None):
            request = dict(jsonrpc="2.0", method=method, params=params)
            if serial is not None:
                request["id"] = serial
            return protocol.dispatch(request)

        send("initialize", dict(protocolVersion="2025-11-25"), 1)
        send("notifications/initialized", {})
        for i, (name, args) in enumerate(
            (("init", {"board": board}), ("snapshot", {}), ("native.save", {})), 2
        ):
            stream = io.StringIO()
            with redirect_stdout(stream):
                cli.main(
                    ["--workspace", str(Path(tmp) / "cli"), *name.split("."), "--args", json.dumps(args)]
                )
            results["cli"].append(strict_loads(stream.getvalue()))
            rpc = send("tools/call", dict(name="eda_" + name.replace(".", "_"), arguments=args), i)
            results["mcp"].append(rpc["result"]["structuredContent"])
    return results
