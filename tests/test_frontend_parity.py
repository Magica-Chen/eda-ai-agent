"""Exercise registry discovery and the same fixture lifecycle across process boundaries."""

import argparse
from contextlib import contextmanager
from dataclasses import replace
import json
import os
from pathlib import Path
from queue import Queue
import subprocess
import sys
from threading import Thread

import pytest
from jsonschema import Draft202012Validator

from eda_ai_agent import cli
from eda_ai_agent.capabilities import visible
from eda_ai_agent.contracts import schema, structure
from eda_ai_agent.errors import EdaError
from eda_ai_agent.storage import digest

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = {c.name: c for c in visible("cli")}
DEADLINE = 30


def launch(workspace, *args):
    return [sys.executable, "-m", "eda_ai_agent", "--workspace", str(workspace), *args]


def source_env():
    return {**os.environ, "PYTHONPATH": os.pathsep.join([str(ROOT / "src"), os.getenv("PYTHONPATH", "")])}


def run_cli(workspace, *args):
    run = subprocess.run(
        launch(workspace, *args), capture_output=True, text=True, timeout=DEADLINE, env=source_env()
    )
    data = json.loads(run.stdout)
    expected = 0 if data["ok"] else (1 if data["error"]["code"] == "INTERNAL_ERROR" else 2)
    assert run.returncode == expected, run.stderr
    return data


@contextmanager
def rpc(workspace, transport):
    with subprocess.Popen(
        launch(workspace, transport),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        env=source_env(),
    ) as proc:
        lines = Queue()

        def read():
            for line in proc.stdout:
                lines.put(line)
            lines.put(None)

        reader = Thread(target=read, daemon=True)
        reader.start()
        serial = 0

        def send(method, params=None, *, notification=False, raw=None):
            nonlocal serial
            msg = {"jsonrpc": "2.0", "method": method}
            if params is not None:
                msg["params"] = params
            if not notification:
                serial += 1
                msg["id"] = serial
            proc.stdin.write((raw or json.dumps(msg)) + "\n")
            proc.stdin.flush()
            if not notification:
                line = lines.get(timeout=DEADLINE)
                assert line is not None, "MCP server closed its output"
                response = json.loads(line)
                if raw is not None:
                    return response
                assert response["id"] == serial and "result" in response, response
                return response["result"]

        try:
            hello = send(
                "initialize",
                {
                    "protocolVersion": "2025-11-25",
                    "capabilities": {},
                    "clientInfo": {"name": "parity", "version": "1"},
                },
            )
            assert hello["protocolVersion"] == "2025-11-25"
            assert hello["instructions"] == (
                "Agent-only fixture operations. Read capabilities. Never report fixture checks as Altium DRC. "
                "No native writes through this adapter."
            )
            send("notifications/initialized", notification=True)
            yield send
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=DEADLINE)
            except subprocess.TimeoutExpired:
                proc.kill()
                raise
            reader.join(timeout=DEADLINE)
            assert proc.returncode == 0


def normalize(data):
    if isinstance(data, list):
        return [normalize(item) for item in data]
    if isinstance(data, dict):
        return {k: normalize(v) for k, v in data.items() if k != "time"}
    return data


def lifecycle(call, workspace):
    results = []

    def step(name, arguments=None, error=None):
        data = call(name, arguments or {})
        assert data["ok"] is (error is None), data
        structure("error.v1" if error else COMMANDS[name].output_id, data)
        if error:
            assert data["error"]["code"] == error
        results.append(data)
        return data

    board = json.loads((ROOT / "examples/board.json").read_text())
    task = json.loads((ROOT / "examples/task.json").read_text())
    legacy = json.loads((ROOT / "examples/board.v1.json").read_text())
    assert step("upgrade", {"document": legacy})["document"] == board
    assert step("capabilities")["policy"] == "agent_only"
    step("init", {"board": {**board, "unknown": True}}, "UNSUPPORTED_MODEL_FIELD")
    step("init", {"board": board})
    before = step("snapshot")
    step("decision", {"summary": "Should not be written.", "task_id": 1}, "INVALID_SCHEMA")
    assert step("history")["events"] == []
    step("decision", {"summary": "Connect the two signal pads."})
    step("route.propose", {"task": {**task, "protected_nets": [task["net"]]}}, "PROTECTED_OBJECT")
    step("route.propose", {"task": {**task, "unknown": True}}, "UNSUPPORTED_CONSTRAINT")
    step("route.propose", {"task": {**task, "mode": "autoroute"}}, "POLICY_DENIED")
    step("route.propose", {"task": {**task, "mode": "autoroute"}, "unknown_arg": 1}, "INVALID_SCHEMA")
    step("route.propose", {"task": task, "algorithm": "other"}, "UNSUPPORTED_ALGORITHM")
    step("route.propose", {"task": task, "max_expansions": 200001}, "BUDGET_EXCEEDED")
    for budget in ("max_open_set", "max_corridor_cells"):
        result = step("route.propose", {"task": task, budget: 1}, "SEARCH_BUDGET_EXHAUSTED")
        assert result["error"]["details"]["budget_status"] == budget
    patch = step("route.propose", {"task": task})["candidate"]
    step("route.apply", {"patch": {**patch, "unknown": True}}, "UNSUPPORTED_PATCH_FIELD")
    step("route.preview", {"patch": {**patch, "base_fingerprint": "0" * 64}}, "STALE_SNAPSHOT")
    step("route.preview", {"patch": patch})
    bundle = step("bundle.export", {"patch": patch})["bundle"]
    receipt = step("route.apply", {"patch": patch})
    assert receipt["before_fingerprint"] == before["fingerprint"]
    step("verify")
    cp = step("checkpoint.create")
    after = step("snapshot")
    assert after["fingerprint"] == receipt["after_fingerprint"]
    assert step("bundle.run", {"bundle": bundle})["replayed"]
    step(
        "checkpoint.restore",
        {"checkpoint_id": cp["checkpoint_id"], "expected_fingerprint": after["fingerprint"]},
    )
    current = step("snapshot")
    step("history")
    for name in ("native.apply", "edit.native_patch", "native.drc", "native.verify", "native.save", "native.reopen",
                 "native.reconcile", "native.restore", "native.resolve"):
        step(name, {}, "NATIVE_EXECUTOR_REQUIRED")
    step("native.session", {}, "NATIVE_HOST_REQUIRED")
    step("native.capture", {}, "NATIVE_SESSION_REQUIRED")
    native = json.loads((ROOT / "examples/native-waypoints.template.json").read_text())
    step("native.preview", {"request": {**native, "mode": "seed_once"}}, "POLICY_DENIED")
    step("init", {"board": "/tmp/untrusted.json"}, "INVALID_SCHEMA")
    step("snapshot", {"out": str(workspace / "forbidden.json")}, "INVALID_SCHEMA")
    step("native.capture", {"upstream_checkout": str(workspace)}, "INVALID_SCHEMA")
    assert not (workspace / "forbidden.json").exists()
    state = json.loads((workspace / "state.json").read_text())
    assert digest(state["board"]) == current["fingerprint"]
    return normalize(results), digest(normalize(state))


@pytest.fixture(scope="module")
def cli_run(tmp_path_factory):
    ws = tmp_path_factory.mktemp("cli")
    return lifecycle(lambda name, args: run_cli(ws, *name.split("."), "--args", json.dumps(args)), ws)


@pytest.mark.parametrize("transport", ["mcp", "mcp-sdk"])
def test_subprocess_lifecycle_parity(tmp_path, transport, cli_run):
    if transport == "mcp-sdk":
        pytest.importorskip("mcp.server")
        pytest.importorskip("mcp_types")
    with rpc(tmp_path, transport) as send:
        assert send("tools/call", {"name": "eda_capabilities", "arguments": None}) == send(
            "tools/call", {"name": "eda_capabilities", "arguments": {}}
        )
        listed = send("tools/list")["tools"]
        expected = {c.tool_name: c.tool() for c in visible("mcp")}
        assert {t["name"] for t in listed} == set(expected)
        assert len(listed) == len(expected)
        for tool in listed:
            assert tool["inputSchema"] == expected[tool["name"]]["inputSchema"]
            assert tool["annotations"] == expected[tool["name"]]["annotations"]
            Draft202012Validator.check_schema(tool["inputSchema"])
        init_schema = Draft202012Validator(expected["eda_init"]["inputSchema"])
        assert init_schema.is_valid({"board": json.loads((ROOT / "examples/board.json").read_text())})
        assert not init_schema.is_valid({"board": {"path": "input.json"}})

        def call(name, args):
            result = send("tools/call", {"name": COMMANDS[name].tool_name, "arguments": args})
            data = result["structuredContent"]
            assert json.loads(result["content"][0]["text"]) == data
            assert result.get("isError", False) is (not data["ok"])
            return data

        assert lifecycle(call, tmp_path) == cli_run


def test_parser_and_skill_command_reference_match_registry():
    def leaves(parser, path=()):
        for action in parser._actions:
            if isinstance(action, argparse._SubParsersAction):
                return set().union(
                    *(leaves(child, (*path, token)) for token, child in action.choices.items())
                )
        return {".".join(path)}

    assert leaves(cli.parser()) == set(COMMANDS) | {"mcp", "mcp-sdk"}
    reference = (ROOT / "skills/eda-ai-agent/references/commands.md").read_text()
    rows = [f"| `{c.cli_usage()}` | `{c.tool_name}` | {c.state} |" for c in visible("cli")]
    assert [line for line in reference.splitlines() if line.startswith("| `")] == rows
    skill = (ROOT / "skills/eda-ai-agent/SKILL.md").read_text()
    assert "references/commands.md" in skill.split("## References and runtime", 1)[1]


def test_command_schema_definitions_are_referenced():
    from eda_ai_agent.capabilities import COMMANDS as catalog

    definitions = schema("commands.v1")["$defs"]
    referenced = {name for c in catalog for name in (c.input_id, c.output_id)}
    referenced.add("error.v1")
    prefix = "commands.v1.json#/$defs/"

    def collect_reference(node):
        ref = node.get("$ref", "")
        if ref.startswith(prefix):
            referenced.add(ref.removeprefix(prefix))
        return node

    for path in (ROOT / "schemas").glob("*.json"):
        json.loads(path.read_text(), object_hook=collect_reference)
    assert definitions.keys() <= referenced


def test_tool_schema_mutation_is_isolated():
    command = COMMANDS["init"]
    listing = command.tool()["inputSchema"]
    listing["$defs"]["board.v2"]["required"].append("invented")
    try:
        assert "invented" not in command.tool()["inputSchema"]["$defs"]["board.v2"]["required"]
    finally:
        listing["$defs"]["board.v2"]["required"].remove("invented")


def test_cli_missing_sdk_is_a_json_refusal(monkeypatch, capsys):
    monkeypatch.setitem(sys.modules, "mcp.server", None)
    assert cli.main(["mcp-sdk"]) == 2
    result = json.loads(capsys.readouterr().out)
    structure("error.v1", result)
    assert result["error"]["code"] == "DEPENDENCY_MISSING"


@pytest.mark.parametrize("detail", [float("nan"), object()])
def test_cli_non_json_refusal_details_return_internal_error(detail, capsys, monkeypatch):
    def broken(service):
        raise EdaError("UPSTREAM_ERROR", "Bad upstream response", response=detail)

    monkeypatch.setattr(cli, "visible", lambda interface: [replace(COMMANDS["snapshot"], handler=broken)])
    assert cli.main(["snapshot"]) == 1
    result = json.loads(capsys.readouterr().out)
    structure("error.v1", result)
    assert result["error"]["code"] == "INTERNAL_ERROR"


def test_file_flags_and_skill_runner(tmp_path):
    board = ROOT / "examples/board.json"
    first = run_cli(tmp_path, "init", "--board", str(board))
    assert first["ok"]
    out = tmp_path / "artifacts" / "patch.json"
    result = run_cli(
        tmp_path, "route", "propose", "--task", str(ROOT / "examples/task.json"), "--out", str(out)
    )
    assert json.loads(out.read_text()) == result["candidate"]
    wrapper = ROOT / "skills/eda-ai-agent/scripts/run.py"
    run = subprocess.run(
        [sys.executable, str(wrapper), "--workspace", str(tmp_path), "snapshot"],
        capture_output=True,
        text=True,
        timeout=DEADLINE,
        env=source_env(),
    )
    assert run.returncode == 0
    assert json.loads(run.stdout)["fingerprint"] == first["fingerprint"]
    refused = run_cli(
        tmp_path, "native", "apply", "--request", str(tmp_path / "missing"), "--ack-test-board", "board"
    )
    assert refused["error"]["code"] == "NATIVE_EXECUTOR_REQUIRED"
    assert run_cli(tmp_path, "route", "apply", "--args", "{")["error"]["code"] == "INVALID_SCHEMA"


def test_cli_internal_error_envelope(tmp_path, capsys, monkeypatch):
    def broken(service):
        raise RuntimeError("internal diagnostic")

    monkeypatch.setattr(cli, "visible", lambda interface: [replace(COMMANDS["snapshot"], handler=broken)])
    assert cli.main(["--workspace", str(tmp_path), "snapshot"]) == 1
    result = json.loads(capsys.readouterr().out)
    structure("error.v1", result)
    assert result["error"]["code"] == "INTERNAL_ERROR"
    assert "diagnostic" not in result["error"]["message"]


def test_skill_machine_b_examples_match_operator_parser():
    import re
    import shlex
    from eda_ai_agent import machine_b

    reference = (ROOT / "skills/eda-ai-agent/references/commands.md").read_text()
    machine_a, machine_b_help = reference.split("## Machine B operator commands")
    assert "Machine A refuses native writes and recovery commands with `NATIVE_EXECUTOR_REQUIRED`" in machine_a
    prefix = re.search(r"`python -m eda_ai_agent\.machine_b ([^`]+)`", machine_b_help).group(1)
    examples = re.search(r"```text\n(.+?)\n```", machine_b_help, re.S).group(1).splitlines()
    parsed = [machine_b.parser().parse_args(shlex.split(prefix + " " + example)) for example in examples]
    assert {args.action for args in parsed} == {"patch", "reconcile", "restore", "resolve", "save", "reopen", "drc", "verify"}
    assert all(args.operation_id == "OPERATION_ID" for args in parsed if args.action != "patch")


def planning_lifecycle(call, workspace):
    from test_planning import crossing, example_plan, grant, repair_task

    board = crossing(json.loads((ROOT / "examples/board.json").read_text()))
    task = json.loads((ROOT / "examples/task.json").read_text())
    results = []

    def step(name, args, error=None):
        r = call(name, args)
        assert r["ok"] == (error is None), r
        if error:
            assert r["error"]["code"] == error
        structure("error.v1" if error else COMMANDS[name].output_id, r)
        results.append(r)
        return r

    step("init", dict(board=board))
    step("plan.create", dict(plan=example_plan(board)))
    p = dict(plan_id="job")
    step("plan.status", p)
    step(
        "plan.reserve",
        {**p, "reservation": dict(id="lane", owner="b", layers=["Top"], rect=[5700, 3000, 6400, 5100])},
    )
    step("plan.next", p)
    t = dict(task, corridor=[500, 3400, 11500, 4600])
    step("route.propose", dict(task=t), "RESERVATION_CONFLICT")
    step("route.propose", dict(task=t), "REPEATED_ATTEMPT")
    step("plan.release", {**p, "reservation_id": "lane"})
    step("plan.authorize", {**p, "authorization": grant(board)})
    scoped = {**p, "connection_id": "a", "authorization_id": "local"}
    step("route.repair_propose", {**scoped, "task": {**task, "mode": "autoroute"}}, "POLICY_DENIED")
    step("route.repair_propose", {**scoped, "task": {**task, "unknown": True}}, "UNSUPPORTED_CONSTRAINT")
    cand = step(
        "route.repair_propose",
        {**p, "connection_id": "a", "authorization_id": "local", "task": repair_task(task)},
    )["candidate"]
    step("route.preview", dict(patch=cand))
    step("route.apply", dict(patch=cand))
    result = step("plan.record", {**p, "connection_id": "a", "operation_id": cand["operation_id"]})
    assert result["plan"]["connections"][0]["status"] == "verified"
    return normalize(results), normalize(json.loads((workspace / "state.json").read_text()))


@pytest.fixture(scope="module")
def planning_cli(tmp_path_factory):
    ws = tmp_path_factory.mktemp("planning-cli")
    return planning_lifecycle(
        lambda name, args: run_cli(ws, *name.split("."), "--args", json.dumps(args)), ws
    )


@pytest.mark.parametrize("transport", ["mcp", "mcp-sdk"])
def test_planning_subprocess_parity(tmp_path, transport, planning_cli):
    if transport == "mcp-sdk":
        pytest.importorskip("mcp.server")
        pytest.importorskip("mcp_types")
    with rpc(tmp_path, transport) as send:

        def call(name, args):
            result = send("tools/call", dict(name=COMMANDS[name].tool_name, arguments=args))
            assert result["structuredContent"] == json.loads(result["content"][0]["text"])
            return result["structuredContent"]

        assert planning_lifecycle(call, tmp_path) == planning_cli


@pytest.mark.parametrize("transport", ["mcp", "mcp-sdk"])
def test_job_export_and_import_subprocess_parity(tmp_path, transport):
    if transport == "mcp-sdk":
        pytest.importorskip("mcp.server")
        pytest.importorskip("mcp_types")
    from eda_ai_agent.job_executor import run_job
    from test_native_recovery import operation

    _, _, host, patch, capture = operation(tmp_path / "b")
    workspace = tmp_path / "cli"
    args = dict(job_id="parity", patch=patch, capture=capture)
    cli_export = run_cli(workspace, "bundle", "native_export", "--args", json.dumps(args))
    assert cli_export["ok"]
    evidence = run_job(host, cli_export["job"], host.board_path)
    with rpc(tmp_path / "rpc", transport) as send:
        def call(name, arguments):
            result = send("tools/call", {"name":COMMANDS[name].tool_name, "arguments":arguments})
            assert result["structuredContent"] == json.loads(result["content"][0]["text"])
            return result["structuredContent"]
        assert call("bundle.native_export", args) == cli_export
        extra = {**args, "hmac_key":"/unexpected"}
        assert call("bundle.native_export", extra) == run_cli(workspace,"bundle","native_export","--args", json.dumps(extra))
        for document in ({**evidence, "sha256":"0"*64}, evidence):
            file = tmp_path / "evidence.json"
            file.write_text(json.dumps(document))
            result = run_cli(workspace,"bundle","evidence_import","--evidence",str(file))
            assert call("bundle.evidence_import", {"evidence":document}) == result
        assert result["ok"] and result["advanced"]
    assert read_state(workspace) == read_state(tmp_path / "rpc")


def read_state(workspace):
    return json.loads((workspace / "state.json").read_text())


@pytest.mark.parametrize("transport", ["mcp", "mcp-sdk"])
def test_transport_accepts_local_hmac_flags_in_either_position(transport):
    flags = ["--hmac-key", "operator.key", "--require-hmac"]
    for argv in ([*flags, transport], [transport, *flags]):
        parsed = cli.parser().parse_args(argv)
        assert parsed.require_hmac and parsed.hmac_key == "operator.key"


def test_duplicate_json_keys_in_files_and_cli(tmp_path):
    from eda_ai_agent.storage import read_json

    path = tmp_path / "external.json"
    path.write_text(r'{"payload":{"schema":1,"\u0073chema":2}}')
    with pytest.raises(EdaError, match="duplicate|Duplicate"):
        read_json(path)
    result = run_cli(tmp_path, "decision", "--args", '{"summary":"one","summary":"two"}')
    assert result["error"]["code"] == "INVALID_SCHEMA"

@pytest.mark.parametrize("transport", ["mcp", "mcp-sdk"])
def test_transport_rejects_duplicate_keys_then_continues(tmp_path, transport):
    if transport == "mcp-sdk":
        pytest.importorskip("mcp_types")
    with rpc(tmp_path, transport) as send:
        for keys in ('"method":"ping","method":"ping"', '"method":"ping","params":{"a":1,"a":2}'):
            response = send(None, raw='{"jsonrpc":"2.0","id":99,' + keys + '}')
            assert response["id"] is None and response["error"]["code"] == -32700
        assert send("ping") == {}


def test_successful_service_results_cover_the_command_registry(tmp_path, monkeypatch):
    from eda_ai_agent.capabilities import COMMANDS as registry
    from eda_ai_agent.job_executor import run_job
    from eda_ai_agent.service import Service
    from test_native_recovery import operation

    seen = set()

    def call(service, name, arguments):
        command = COMMANDS[name]
        result = service.execute(command, arguments)
        if result["ok"]:
            structure(command.output_id, result)
            seen.add(name)
        else:
            structure("error.v1", result)
            assert result["error"]["code"] != "INTERNAL_ERROR", name
        return result

    for run, name in [(lifecycle, "fixture"), (planning_lifecycle, "plan")]:
        workspace = tmp_path / name
        service = Service(workspace)
        run(lambda name, args: call(service, name, args), workspace)

    _, adapter, host, patch, _ = operation(tmp_path / "executor")
    native = Service(tmp_path / "issuer", upstream_checkout="configured", board_path=host.board_path)
    monkeypatch.setattr(native, "_native_adapter", lambda: adapter)
    call(native, "native.session", {})
    cap = call(native, "native.capture", {})["capture"]
    args = dict(capture=cap, patch=patch)
    call(native, "edit.native_compile", args)
    job = call(native, "bundle.native_export", dict(args, job_id="registry"))["job"]
    evidence = run_job(host, job, host.board_path, include_reports=True)
    call(native, "bundle.evidence_replay", {"evidence": evidence})
    call(native, "bundle.evidence_import", {"evidence": evidence})

    # Native writes have their own Machine B CLI. The retired waypoint probe
    # and unavailable registry entries have refusal-only contracts on Machine A.
    assert seen == {
        c.name for c in registry if c.state in ("implemented", "partial")
        and c.effect != "native_write" and c.name != "native.preview"
    }
