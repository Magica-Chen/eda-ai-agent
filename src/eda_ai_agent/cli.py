"""Command-line transport. Files and operator launch settings are local to this process."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import __version__
from .capabilities import visible
from .contracts import schema
from .errors import EdaError, internal_error, require
from .service import Service
from .storage import atomic_json, read_json, strict_loads


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise EdaError("INVALID_SCHEMA", message)

    def print_help(self, file=None):
        print(json.dumps({"ok": True, "help": self.format_help()}), file=file or sys.stdout)


def host_options(p):
    p.add_argument("--upstream-checkout", default=argparse.SUPPRESS, help="Operator-selected native checkout")
    p.add_argument("--board-path", default=argparse.SUPPRESS, help="Operator-selected native board")


def hmac_options(p):
    p.add_argument("--hmac-key", default=argparse.SUPPRESS, help="Operator-local shared key file")
    p.add_argument("--require-hmac", action="store_true", default=argparse.SUPPRESS)


def parser():
    root = Parser(prog="eda-ai-agent", allow_abbrev=False)
    root.add_argument("--version", action="version", version=__version__)
    root.add_argument("--workspace", default=".eda-ai-agent")
    root.set_defaults(hmac_key=None, require_hmac=False)
    hmac_options(root)
    host_options(root)
    groups = {(): root.add_subparsers(required=True)}
    for command in visible("cli"):
        path = tuple(command.name.split("."))
        for i in range(1, len(path)):
            if path[:i] not in groups:
                group = groups[path[: i - 1]].add_parser(path[i - 1])
                groups[path[:i]] = group.add_subparsers(required=True)
        p = groups[path[:-1]].add_parser(path[-1], description=command.description, allow_abbrev=False)
        p.set_defaults(command=command)
        p.add_argument("--args", help="Inline JSON object of command arguments")
        for field, spec in schema(command.input_id)["properties"].items():
            is_file = "$ref" in spec or spec.get("type") in ("array", "object")
            p.add_argument(
                command.cli_flag(field),
                dest=field,
                default=argparse.SUPPRESS,
                type=int if spec.get("type") == "integer" else str,
                metavar="FILE" if is_file else None,
            )
        if command.name in ("bundle.native_export", "bundle.evidence_import", "bundle.evidence_replay", "bundle.export", "bundle.run"):
            hmac_options(p)
        if command.output_field:
            p.add_argument("--out", help="Atomically write the result document to this path")
        if command.native_host or command.effect == "native_write":
            host_options(p)
        if command.effect == "native_write":
            p.add_argument("--ack-test-board", help=argparse.SUPPRESS)
    # These start transports. Neither dispatches a command.
    for transport in ("mcp", "mcp-sdk"):
        p = groups[()].add_parser(transport)
        p.set_defaults(transport=transport)
        hmac_options(p)
        host_options(p)
    return root


def arguments(args, command):
    fields = schema(command.input_id)["properties"]
    named = {key: getattr(args, key) for key in fields if hasattr(args, key)}
    if args.args is not None:
        require(not named, "INVALID_SCHEMA", "Use inline arguments or individual flags")
        try:
            return strict_loads(args.args)
        except ValueError as exc:
            raise EdaError("INVALID_SCHEMA", "Expected inline JSON arguments") from exc
    for key in named:
        if "$ref" in fields[key] or fields[key].get("type") in ("array", "object"):
            named[key] = read_json(named[key])
    return named


def main(argv=None):
    try:
        args = parser().parse_args(argv)
        service = Service(
            args.workspace, hmac_key=args.hmac_key, require_hmac=args.require_hmac,
            upstream_checkout=getattr(args, "upstream_checkout", None),
            board_path=getattr(args, "board_path", None),
        )
        if getattr(args, "transport", None):
            if args.transport == "mcp-sdk":
                from .mcp_sdk import serve
            else:
                from .mcp_server import serve
            serve(service)
            return 0
        command = args.command
        service.authorize(command)  # Refuse gated commands before opening CLI argument files.
        result = service.execute(command, arguments(args, command))
        if result["ok"] and getattr(args, "out", None):
            try:
                atomic_json(Path(args.out), result[command.output_field])
            except OSError as exc:
                raise EdaError("INVALID_FILE", str(exc), path=args.out) from exc
    except EdaError as exc:
        result = exc.as_dict()
    except Exception:
        result = internal_error()
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    if result["ok"]:
        return 0
    return 1 if result["error"]["code"] == "INTERNAL_ERROR" else 2


if __name__ == "__main__":
    raise SystemExit(main())
