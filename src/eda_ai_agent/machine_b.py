"""Local Machine B operator entry point. Host settings never come from a job."""

import argparse
import json
import os
from pathlib import Path
from uuid import uuid4

from .altium.native_executor import MachineBExecutor
from .errors import EdaError, internal_error, require
from .native import open_adapter
from .storage import atomic_json, read_json
from .jobs import key_bytes, validate_job
from .job_executor import run_job


def parser():
    parser = argparse.ArgumentParser(prog="python -m eda_ai_agent.machine_b", allow_abbrev=False)
    parser.add_argument("--upstream-checkout")
    parser.add_argument("--board-path")
    parser.add_argument("--state-dir")
    subs = parser.add_subparsers(required=True)
    qualification = subs.add_parser("qualify", allow_abbrev=False)
    qualification.set_defaults(action="qualify")
    qualification.add_argument("--cases", required=True)
    qualification.add_argument("--board", dest="board_path", required=True)
    qualification.add_argument("--state-dir", required=True)
    qualification.add_argument("--ack-board", required=True)
    qualification.add_argument("--upstream-checkout", default=argparse.SUPPRESS)
    qualification.add_argument("--contract-fake", action="store_true")
    qualification.add_argument("--case-dir", type=Path)
    qualification.add_argument("--operator-step", action="append", default=[])
    qualification.add_argument("--evidence-out", type=Path)
    qualification.add_argument("--hmac-key")
    job = (
        subs.add_parser("job")
        .add_subparsers(dest="action", required=True)
        .add_parser("run", allow_abbrev=False)
    )
    for option in ("state-dir", "board-path", "upstream-checkout"):
        job.add_argument("--" + option, default=argparse.SUPPRESS)
    job.add_argument("--job", required=True)
    job.add_argument("--ack-board", required=True)
    job.add_argument("--hmac-key")
    job.add_argument("--require-hmac", action="store_true")
    job.add_argument("--include-reports", action="store_true")
    job.add_argument("--redact", action="store_true")
    job.add_argument("--out")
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


def run_file(args):
    from .exchange import run_fixture
    from .service import Service

    key = key_bytes(args["hmac_key"])
    job = read_json(args["job"])
    p = validate_job(job, key, args["require_hmac"])
    state_dir, ack = args["state_dir"], args["ack_board"]
    require(
        state_dir and Path(state_dir).is_absolute(), "INVALID_STATE_DIR", "Supply an absolute state directory"
    )
    output = Path(args["out"]) if args["out"] else Path(args["job"]).with_suffix(".evidence.json")
    require(
        all(
            output.resolve() != Path(path).resolve() for path in (args["job"], args["hmac_key"], ack) if path
        ),
        "INVALID_FILE",
        "Choose a separate evidence output file",
    )
    if p["backend"] == "fixture":
        require(ack == p["target"]["board_id"], "BOARD_ACK_REQUIRED", "Acknowledge the fixture board ID")
        evidence = run_fixture(
            Service(state_dir), job, key=key, require_hmac=args["require_hmac"], redact=args["redact"]
        )
    else:
        checkout = args["upstream_checkout"] or os.environ.get("EDA_AI_UPSTREAM_CHECKOUT")
        require(checkout, "NATIVE_HOST_REQUIRED", "Configure the local pinned upstream checkout")
        host = MachineBExecutor(open_adapter(checkout, args["board_path"] or ack), state_dir)
        evidence = run_job(
            host,
            job,
            ack,
            key=key,
            require_hmac=args["require_hmac"],
            redact=args["redact"],
            include_reports=args["include_reports"],
        )
    try:
        atomic_json(output, evidence)
    except OSError as exc:
        raise EdaError("INVALID_FILE", "Could not publish the recorded evidence", path=str(output)) from exc
    payload = evidence["payload"]
    result = dict(
        ok=payload["status"] == "COMPLETED",
        status=payload["status"],
        evidence_file=str(output),
        evidence_sha256=evidence["sha256"],
    )
    if not result["ok"]:
        step = payload["steps"][-1]
        result["error"] = step.get("error", {"code": "UNEXPECTED_STEP_STATUS", "message": step["status"]})
    return result


def run_qualification(args):
    from .qualification import qualify

    output = args["evidence_out"] or Path(args["state_dir"]) / "qualifications" / (uuid4().hex + ".json")
    require(
        not output.exists()
        and all(
            output.resolve() != Path(value).resolve()
            for value in (args["board_path"], args["ack_board"], args["hmac_key"])
            if value
        ),
        "INVALID_FILE",
        "Choose a fresh qualification evidence filename",
    )
    envelope = qualify(
        args["cases"].split(","),
        args["board_path"],
        args["ack_board"],
        args["state_dir"],
        fake=args["contract_fake"],
        checkout=args["upstream_checkout"] or os.environ.get("EDA_AI_UPSTREAM_CHECKOUT"),
        case_dir=args["case_dir"],
        armed=args["operator_step"],
        key=key_bytes(args["hmac_key"]),
    )
    try:
        atomic_json(output, envelope, create_only=True)
    except OSError as exc:
        raise EdaError("INVALID_FILE", "Could not publish fresh case evidence", path=str(output)) from exc
    report = envelope["payload"]["report"]
    return dict(
        ok=all(c["status"] != "FAIL" for c in report["cases"]),
        **report,
        evidence_sha256=envelope["sha256"],
        evidence_file=str(output),
    )


def main(argv=None):
    args = vars(parser().parse_args(argv))
    try:
        if args["action"] == "qualify":
            result = run_qualification(args)
        elif args["action"] == "run":
            result = run_file(args)
        else:
            require(
                all(args[k] for k in ("upstream_checkout", "board_path", "state_dir")),
                "NATIVE_HOST_REQUIRED",
                "Supply the checkout, board path and state directory",
            )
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
