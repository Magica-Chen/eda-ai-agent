"""Local Machine B operator entry point. Host settings never come from a job."""

import argparse
import json

from .altium.native_executor import MachineBExecutor
from .errors import EdaError, internal_error, require
from .native import open_adapter
from .storage import read_json


def parser():
    parser = argparse.ArgumentParser(prog="python -m eda_ai_agent.machine_b", allow_abbrev=False)
    parser.add_argument("--upstream-checkout", required=True)
    parser.add_argument("--board-path", required=True)
    parser.add_argument("--state-dir", required=True)
    subs = parser.add_subparsers(required=True)
    native = subs.add_parser("native").add_subparsers(dest="action", required=True)
    for name in ("patch", "save", "reopen", "reconcile", "restore", "resolve", "drc", "verify"):
        p = native.add_parser(name, allow_abbrev=False)
        if name == "patch":
            p.add_argument("--durable", action="store_true")
            p.add_argument("--patch", required=True)
            p.add_argument("--capture", required=True)
        else:
            p.add_argument("operation_id")
        if name == "verify":
            p.add_argument("--patch-operation-id", required=True)
        if name != "reconcile":
            p.add_argument("--ack-board", required=True)
        p.add_argument("--break-lease", action="store_true")
        p.add_argument("--reason", required=name == "resolve")
        if name == "restore":
            p.add_argument("--production-override", action="store_true")
    return parser


def main(argv=None):
    args = vars(parser().parse_args(argv))
    try:
        adapter = open_adapter(args.pop("upstream_checkout"), args.pop("board_path"))
        executor = MachineBExecutor(adapter, args.pop("state_dir"))
        action = args.pop("action")
        if action == "patch":
            require(
                args.pop("ack_board") == executor.board_path,
                "BOARD_ACK_REQUIRED",
                "Acknowledge the exact board path",
                expected=executor.board_path,
            )
            require(
                executor.board_path.lower().endswith("_eda_ai_test.pcbdoc"),
                "TEST_BOARD_REQUIRED",
                "Native qualification requires a disposable test board",
            )
            args.update(patch=read_json(args["patch"]), capture=read_json(args["capture"]))
        result = getattr(executor, "native_" + action)(**args)
    except EdaError as exc:
        result = exc.as_dict()
    except Exception:
        result = internal_error()
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))
    return 0 if result["ok"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
