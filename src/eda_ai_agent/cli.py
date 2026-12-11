from __future__ import annotations
import argparse
import asyncio
import json
from pathlib import Path
from .errors import EdaError
from .service import Service
from .storage import atomic_json, read_json


def parser():
    p = argparse.ArgumentParser(prog="eda-ai-agent", description="Agent-led incremental EDA; fixture runtime and experimental Altium probes.")
    p.add_argument("--workspace", default=".eda-ai-agent")
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("capabilities", "snapshot", "verify", "history", "mcp", "mcp-sdk"):
        sub.add_parser(name)
    init = sub.add_parser("init"); init.add_argument("--board", required=True)
    upgrade = sub.add_parser("upgrade", help="Upgrade a v1 fixture document to v2")
    upgrade.add_argument("--input", required=True)
    upgrade.add_argument("--board", help="Original v1 board for task or patch migration")
    upgrade.add_argument("--out", required=True)
    dec = sub.add_parser("decision"); dec.add_argument("--summary", required=True); dec.add_argument("--task-id", default="")
    route = sub.add_parser("route").add_subparsers(dest="route_action", required=True)
    r = route.add_parser("propose"); r.add_argument("--task", required=True); r.add_argument("--out", required=True)
    r.add_argument("--algorithm", choices=["astar", "dijkstra"], default="astar")
    r.add_argument("--max-expansions", type=int, default=50000)
    for name in ("preview", "apply"):
        r = route.add_parser(name); r.add_argument("--patch", required=True)
    ck = sub.add_parser("checkpoint").add_subparsers(dest="checkpoint_action", required=True)
    ck.add_parser("create")
    r = ck.add_parser("restore"); r.add_argument("--id", required=True); r.add_argument("--expect", required=True)
    b = sub.add_parser("bundle").add_subparsers(dest="bundle_action", required=True)
    r = b.add_parser("export"); r.add_argument("--patch", required=True); r.add_argument("--out", required=True)
    r = b.add_parser("run"); r.add_argument("--file", required=True)
    native = sub.add_parser("native").add_subparsers(dest="native_action", required=True)
    n = native.add_parser("capture"); n.add_argument("--upstream-checkout", required=True); n.add_argument("--board-path", required=True); n.add_argument("--out", required=True)
    for name in ("preview", "apply"):
        n = native.add_parser(name); n.add_argument("--upstream-checkout", required=True); n.add_argument("--request", required=True)
        n.add_argument("--ack-test-board", default="")
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    s = Service(args.workspace)
    try:
        if args.command in ("mcp", "mcp-sdk"):
            if args.command == "mcp-sdk":
                from .mcp_sdk import serve
            else:
                from .mcp_server import serve
            serve(s); return 0
        if args.command == "init": result = s.init(read_json(args.board))
        elif args.command == "upgrade":
            from .migration import upgrade
            document = upgrade(read_json(args.input), read_json(args.board) if args.board else None)
            atomic_json(args.out, document)
            result = {"ok": True, "schema": document["schema"], "out": args.out}
        elif args.command == "capabilities": result = s.capabilities()
        elif args.command == "snapshot": result = s.snapshot()
        elif args.command == "verify": result = s.verify()
        elif args.command == "history": result = s.history()
        elif args.command == "decision": result = s.decision(args.summary, args.task_id)
        elif args.command == "route":
            if args.route_action == "propose":
                result = s.propose(read_json(args.task), args.algorithm, args.max_expansions)
                atomic_json(args.out, result["candidate"])
                result["candidate_file"] = str(Path(args.out).resolve())
            else: result = getattr(s, args.route_action)(read_json(args.patch))
        elif args.command == "checkpoint":
            result = s.checkpoint() if args.checkpoint_action == "create" else s.restore(args.id, args.expect)
        elif args.command == "bundle":
            if args.bundle_action == "export":
                bundle = s.export_bundle(read_json(args.patch)); atomic_json(args.out, bundle)
                result = {"ok": True, "bundle": args.out, "sha256": bundle["sha256"], "backend": "fixture"}
            else: result = s.run_bundle(read_json(args.file))
        elif args.command == "native":
            from .native import UpstreamPort, native_attempt
            port = UpstreamPort(args.upstream_checkout)
            if args.native_action == "capture":
                result = asyncio.run(port.capture(args.board_path)); atomic_json(args.out, result)
            else:
                result = asyncio.run(native_attempt(port, Path(args.workspace).resolve() / "native-receipts",
                                                   read_json(args.request), args.native_action == "apply", args.ack_test_board))
        else: raise EdaError("UNSUPPORTED", "Unknown command")
        print(json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False))
        return 0 if result.get("ok", True) else 2
    except EdaError as exc:
        print(json.dumps(exc.as_dict(), indent=2)); return 2
    except (OSError, TypeError, ValueError, KeyError) as exc:
        print(json.dumps({"ok": False, "error": {"code": "INVALID_INPUT_OR_IO", "message": str(exc)}})); return 2


if __name__ == "__main__":
    raise SystemExit(main())
