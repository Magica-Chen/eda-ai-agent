"""The shipped Altium bridge can coexist with a separately installed MCP product."""

from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from eda_ai_agent.altium import bridge, runtime
from eda_ai_agent.altium.abi import ABI
from eda_ai_agent.errors import EdaError

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT / "altium_scripts"
PIN = bridge.PIN
HOST = (225, "20261212050607123-2500-123")
PING = ABI["application.ping"]


def test_namespaces_in_all_shipped_runtime_files():
    forbidden = re.compile(r"eda[-_]agent", re.I)
    for folder in ("src", "altium_scripts", "config", "schemas"):
        for path in (ROOT / folder).rglob("*"):
            if not path.is_file() or "__pycache__" in path.parts or ".egg-info" in str(path):
                continue
            assert not forbidden.search(str(path.relative_to(ROOT)))
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                if forbidden.search(line):
                    assert (
                        path == PROJECT / "NOTICE"
                        and line in ("eda-agent", "(https://github.com/salitronic/eda-agent).")
                        or path.name == "bridge-provenance.json" and (
                            line.strip() == '"repository": "https://github.com/salitronic/eda-agent",'
                            or re.fullmatch(r'    "src/eda_agent/bridge/(?:altium_bridge|process_manager)\.py": "[^"]+",?', line)
                            and not forbidden.search(line.split('": "', 1)[1])
                        )
                    ), (path, line)


def test_import_and_construct_with_decoy_upstream(tmp_path):
    decoy = tmp_path / "eda_agent"
    decoy.mkdir()
    (decoy / "__init__.py").write_text('raise AssertionError("foreign runtime imported")')
    code = """
import importlib, sys
from unittest.mock import patch
import eda_ai_agent
from eda_ai_agent.altium import bridge
for name in ("cli", "machine_b", "native", "mcp_server", "mcp_sdk"):
    importlib.import_module("eda_ai_agent." + name)
with patch.object(bridge, "sys") as system:
    system.platform = "win32"
    transport = bridge.AltiumTransport()
assert transport.backend == "owned_altium"
assert not any(n == "eda_agent" or n.startswith("eda_agent.") for n in sys.modules)
"""
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(tmp_path), str(ROOT / "src")]))
    subprocess.run([sys.executable, "-c", code], cwd=tmp_path, env=env, check=True, stdin=subprocess.DEVNULL)


def test_script_provenance_and_project_members(tmp_path, monkeypatch):
    project = bridge.script_project()
    shipped = {p.name for p in PROJECT.iterdir() if p.is_file() and p.name != "__init__.py"}
    assert set(PIN["script_files"]) == shipped
    assert PIN["python_files"] == {
        "src/eda_ai_agent/altium/runtime.py": hashlib.sha256(Path(runtime.__file__).read_bytes()).hexdigest()
    }
    text = project.read_text(encoding="utf-8-sig")
    assert set(re.findall(r"(?m)^DocumentPath=(.+)$", text)) == {
        n for n in shipped if n.endswith((".pas", ".dfm"))}
    assert "StartProcName=EdaAiStart.pas>StartEdaAiAgent" in text
    assert PIN["script_version"] in (PROJECT / "EdaAiMain.pas").read_text()
    copy = tmp_path / "scripts"
    shutil.copytree(PROJECT, copy)
    monkeypatch.setattr(bridge, "resources", lambda *args: copy)
    member = copy / "EdaAiMain.pas"
    for missing in (False, True):
        if missing:
            member.unlink()
        else:
            member.write_text("modified")
        with pytest.raises(EdaError) as err:
            bridge.script_project()
        assert err.value.code == "SCRIPT_INTEGRITY_FAILURE"


@pytest.fixture
def peer(tmp_path):
    # All discovery and native paths stay under the test's control on Windows as well as Linux.
    return runtime.FileBridge(PIN, tmp_path, discover=lambda: [HOST])


def exchange(peer, verb, transform=lambda response: response):
    """A file peer consumes exactly one published request and returns its actual envelope."""
    errors = []
    stop = threading.Event()

    def serve():
        try:
            while not stop.wait(0.005):
                paths = list(peer.workspace.glob(f"eda_ai_request_{HOST[1]}_*.json"))
                if paths:
                    break
            else:
                return
            request, = paths
            claimed = request.with_suffix(".claimed")
            request.rename(claimed)
            raw = claimed.read_bytes()
            assert raw.startswith(b"\xef\xbb\xbf")
            envelope = json.loads(raw)
            assert envelope["bridge_id"] == PIN["bridge_id"] and envelope["instance"] == HOST[1]
            assert envelope["command"] == verb.wire
            assert envelope["id"] in request.name
            data = {"pong": True, "workspace_dir": str(peer.workspace), "altium_version": "offline"}
            data.update({k: PIN[k] for k in ("bridge_id", "protocol_version", "script_version")})
            reply = {k:v for k,v in envelope.items() if k not in ("params", "command")}
            reply.update(success=True, data=data if verb == PING else [], error=None)
            out = peer.workspace / f"eda_ai_response_{envelope['id']}.json"
            out.write_text(json.dumps(transform(reply)), encoding="utf-8")
        except Exception as exc:
            errors.append(exc)

    worker = threading.Thread(target=serve)
    worker.start()
    try:
        return peer.send(replace(verb, timeout=2), {})
    finally:
        stop.set()
        worker.join()
        assert not errors, errors


def test_file_ipc_handshake_and_document_read(peer):
    foreign = peer.workspace / "request_other.json"
    foreign.write_text("unrelated")
    assert exchange(peer, PING)["pong"]
    assert exchange(peer, ABI["application.get_open_documents"]) == []
    assert peer.get_altium_status()["pid"] == HOST[0] and foreign.read_text() == "unrelated"


@pytest.mark.parametrize("field", ["id", "protocol_version", "script_version", "bridge_id", "instance"])
def test_foreign_response_cannot_bind_a_session(peer, field):
    with pytest.raises(EdaError, match="identity"):
        exchange(peer, PING, lambda r: {**r, field:"foreign"})
    assert peer.host is None


def test_foreign_ping_and_changed_instance_refuse(peer):
    with pytest.raises(EdaError, match="handshake"):
        exchange(peer, PING, lambda r: {**r, "data":{**r["data"], "bridge_id":"other"}})
    assert peer.host is None
    exchange(peer, PING)
    peer.discover = lambda: [(HOST[0], "new-generation")]
    with pytest.raises(EdaError, match="instance changed"):
        peer.send(ABI["pcb.run_drc"], {})
    assert not list(peer.workspace.glob("eda_ai_request_*.json"))


@pytest.mark.parametrize("workspace", [None, 123, ["C:"], {"path": "C:"}])
def test_ping_refuses_non_string_workspace_before_binding_host(peer, workspace):
    with pytest.raises(EdaError) as err:
        exchange(peer, PING, lambda r: {**r, "data": {**r["data"], "workspace_dir": workspace}})
    assert err.value.code == "VERSION_MISMATCH" and peer.host is None


@pytest.mark.parametrize("claimed", [True, False])
def test_timeout_withdrawal_matches_pascal_claim(peer, monkeypatch, claimed):
    # Run one poll, then advance the deadline deterministically.
    peer.host = HOST
    now = 0

    def tick(_):
        nonlocal now
        now = 3
        if claimed:
            request, = peer.workspace.glob("eda_ai_request_*.json")
            request.rename(request.with_suffix(".claimed"))

    monkeypatch.setattr(runtime, "time", SimpleNamespace(monotonic=lambda: now, sleep=tick))
    with pytest.raises(EdaError) as err:
        peer.send(replace(ABI["pcb.run_drc"], timeout=1), {})
    assert bridge.native_failure(err.value, "pcb.run_drc", True).code == (
        "IN_DOUBT" if claimed else "NATIVE_NOT_SENT")
    assert not list(peer.workspace.glob("eda_ai_request_*.json"))


def test_poll_waits_for_nonempty_unlocked_complete_response(peer, monkeypatch):
    peer.host = HOST
    now = 0.0
    polls = 0
    response = None
    reply = None
    empty_stats = 0
    locked_reads = 0
    stat, read = Path.stat, Path.read_bytes

    def inspect(path, *args, **kwargs):
        nonlocal empty_stats
        if path == response and polls == 2:
            raise OSError("sharing violation while checking metadata")
        result = stat(path, *args, **kwargs)
        if path == response and result.st_size == 0:
            empty_stats += 1
        return result

    def open_response(path):
        nonlocal locked_reads
        if path == response:
            assert stat(path).st_size > 0, "opened an empty file during SaveToFile"
            if polls == 3:
                locked_reads += 1
                raise OSError("sharing violation while opening a nonempty file")
        return read(path)

    def tick(seconds):
        nonlocal now, polls, response, reply
        now += seconds
        polls += 1
        if polls == 1:
            request, = peer.workspace.glob("eda_ai_request_*.json")
            envelope = json.loads(read(request))
            request.rename(request.with_suffix(".claimed"))
            response = peer.workspace / f"eda_ai_response_{envelope['id']}.json"
            response.touch()
            reply = {k: v for k, v in envelope.items() if k not in ("params", "command")}
        elif polls == 3:
            response.write_bytes(b"{")
        elif polls == 5:
            response.write_text(json.dumps(dict(reply, success=True, data=[], error=None)), encoding="utf-8")

    monkeypatch.setattr(runtime, "time", SimpleNamespace(monotonic=lambda: now, sleep=tick))
    monkeypatch.setattr(Path, "stat", inspect)
    monkeypatch.setattr(Path, "read_bytes", open_response)
    assert peer.send(ABI["application.get_open_documents"], {}) == []
    assert (polls, empty_stats, locked_reads) == (5, 1, 1)


@pytest.mark.parametrize("name", ["application.get_open_documents", "pcb.run_drc"])
def test_claimed_request_with_stale_progress_has_one_total_deadline(peer, monkeypatch, name):
    peer.host = HOST
    verb = ABI[name]
    now = 0.0

    def tick(seconds):
        nonlocal now
        if now == 0:
            request, = peer.workspace.glob("eda_ai_request_*.json")
            ident = json.loads(request.read_bytes())["id"]
            request.rename(request.with_suffix(".claimed"))
            (peer.workspace / f"eda_ai_progress_{ident}.json").touch()
            (peer.workspace / f"eda_ai_response_{ident}.json").touch()
            now = verb.timeout - 0.01
        else:
            now += seconds
        assert now <= verb.timeout, "progress extended the ABI timeout"

    monkeypatch.setattr(runtime, "time", SimpleNamespace(monotonic=lambda: now, sleep=tick))
    with pytest.raises(EdaError) as err:
        peer.send(verb, {})
    assert now == verb.timeout
    assert err.value.code == "ALTIUM_TIMEOUT" and err.value.details["request_withdrawn"] is False


def test_reply_finishing_after_deadline_cannot_establish_session(peer, monkeypatch):
    real_time = runtime.time
    offset = 0
    read = Path.read_bytes

    def slow_read(path):
        nonlocal offset
        raw = read(path)
        if path.name.startswith("eda_ai_response_"):
            offset = 10
        return raw

    monkeypatch.setattr(runtime, "time", SimpleNamespace(monotonic=lambda: real_time.monotonic() + offset,
                                                        sleep=real_time.sleep))
    monkeypatch.setattr(Path, "read_bytes", slow_read)
    with pytest.raises(EdaError) as err:
        exchange(peer, PING)
    assert err.value.code == "ALTIUM_TIMEOUT" and peer.host is None


def test_discover_host_with_signed_windows_ticks_and_handles(monkeypatch):
    generations = ["20261212050607123-2500-123", "20261212050607123--2147483648-123",
                   "20261212050607123--1--2147483648", "20261212050607123-2500--1",
                   "20261212050607123---12-123", "20261212050607123--1-"]
    user, kernel = Mock(), Mock()

    def enumerate_windows(visit, _):
        for hwnd in range(1, len(generations) + 1):
            visit(hwnd, 0)
        return True

    user.EnumWindows.side_effect = enumerate_windows
    user.GetWindowTextW.side_effect = lambda h, title, _: setattr(title, "value", runtime.CAPTION + generations[h-1])
    user.GetWindowThreadProcessId.side_effect = lambda h, pid: setattr(pid._obj, "value", h)
    kernel.QueryFullProcessImageNameW.side_effect = lambda _, flags, exe, size: setattr(exe, "value", "X2.exe") or True
    monkeypatch.setattr(runtime.ctypes, "WinDLL", lambda name, **_: {"user32": user, "kernel32": kernel}[name],
                        raising=False)
    monkeypatch.setattr(runtime.ctypes, "WINFUNCTYPE", lambda *_: lambda fn: fn, raising=False)
    assert runtime.host_windows() == list(enumerate(generations[:4], start=1))


def test_error_details_preserve_reserved_names_without_changing_the_error(peer):
    details = {"code": "inner_code", "message": "inner message", "self": ["context"]}
    error = {"code": "BAD_TARGET", "message": "outer message", "details": details}
    with pytest.raises(EdaError) as err:
        exchange(peer, PING, lambda r: dict(r, success=False, data=None, error=error))
    assert err.value.as_dict()["error"] == error
    assert peer.host is None


@pytest.mark.parametrize("error", [{"code": 3, "message": "refused"}, {"code": "BAD", "message": {}},
                                   {"code": "BAD"}, {"message": "refused"},
                                   {"code": "BAD", "message": "refused", "details": []}])
def test_malformed_error_reply_is_a_structured_failure(peer, error):
    with pytest.raises(EdaError) as err:
        exchange(peer, PING, lambda r: dict(r, success=False, data=None, error=error))
    assert err.value.code == "CORRUPT_RESPONSE"
    assert peer.host is None
