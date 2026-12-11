import asyncio
import copy
import json
import os
import subprocess
import sys
from pathlib import Path
import pytest
from eda_ai_agent.errors import EdaError
from eda_ai_agent.mcp_server import Protocol
from eda_ai_agent.native import native_attempt
from eda_ai_agent.storage import digest


def initialize(p):
    p.dispatch({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25"}})
    p.dispatch({"jsonrpc":"2.0","method":"notifications/initialized"})


def test_mcp_same_service_and_no_escape(service, task):
    p=Protocol(service); initialize(p)
    listed=p.dispatch({"jsonrpc":"2.0","id":2,"method":"tools/list"})
    names=[t["name"] for t in listed["result"]["tools"]]
    assert "eda_patch_apply" in names
    assert not any("autoroute" in n or "shell" in n for n in names)
    assert p.tools.call("eda_native_apply", {})["error"]["code"] == "NATIVE_EXECUTOR_REQUIRED"
    response=p.dispatch({"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"eda_route_propose","arguments":{"task":task}}})
    candidate=response["result"]["structuredContent"]["candidate"]
    response=p.dispatch({"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"eda_patch_apply","arguments":{"patch":candidate}}})
    assert not response["result"]["isError"]
    assert service.snapshot()["board"]["tracks"]


def test_mcp_initialization_and_bad_arguments(service):
    p=Protocol(service)
    assert "error" in p.dispatch({"jsonrpc":"2.0","id":1,"method":"tools/list"})
    initialize(p)
    r=p.dispatch({"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"eda_snapshot","arguments":{"unexpected":1}}})
    assert r["result"]["isError"]
    assert r["result"]["structuredContent"]["error"]["code"] == "INVALID_SCHEMA"


def test_mcp_subprocess(service):
    messages=[{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25"}},
              {"jsonrpc":"2.0","method":"notifications/initialized"},
              {"jsonrpc":"2.0","id":2,"method":"tools/list"},
              {"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"eda_snapshot","arguments":{}}}]
    result=subprocess.run([sys.executable,"-m","eda_ai_agent","--workspace",str(service.root),"mcp"],
                          input="\n".join(json.dumps(m) for m in messages)+"\n",capture_output=True,text=True,timeout=15)
    assert result.returncode==0, result.stderr
    replies=[json.loads(line) for line in result.stdout.splitlines()]
    assert [r["id"] for r in replies]==[1,2,3]
    assert replies[-1]["result"]["structuredContent"]["backend"]=="fixture"


def test_cli_subprocess(service):
    result=subprocess.run([sys.executable,"-m","eda_ai_agent","--workspace",str(service.root),"snapshot"],
                          capture_output=True,text=True,timeout=15)
    assert result.returncode==0
    assert json.loads(result.stdout)["fingerprint"]==service.snapshot()["fingerprint"]


class FakePort:
    def __init__(self, fail=False):
        self.changed=False; self.writes=0; self.fail=fail
    async def capture(self, board_path):
        return {"geometry_fingerprint":digest({"changed":self.changed}),"raw_geometry":{"changed":self.changed},"board_path":board_path}
    async def route_waypoints(self,args,dry_run):
        if dry_run: return {"tracks":[{}],"vias":[],"clashes":[],"written":False}
        self.writes+=1; self.changed=True
        if self.fail: raise TimeoutError("write may already have happened")
        return {"written":True,"placed":{"tracks":{"placed":1,"failed":0}}}


def request():
    return {"schema":"eda-ai-agent.native-waypoints.v1","mode":"agent_only","units":"um",
            "operation_id":"native-test-1","board_path":r"C:\EDA\tiny_eda_ai_test.PcbDoc",
            "base_geometry_fingerprint":digest({"changed":False}),"decision_summary":"Test one inspected connection.",
            "net":"SIGNAL","start":{"x":1000,"y":1000,"layer":"Top Layer"},
            "waypoints":[{"x":2000,"y":1000,"layer":"Top Layer"}],"width_um":250,"clearance_um":250}


def test_native_preview_no_write(tmp_path):
    port=FakePort(); r=request()
    result=asyncio.run(native_attempt(port,tmp_path/"receipts",r))
    assert result["status"]=="PREVIEW_ONLY" and port.writes==0


def test_configured_native_preview_checks_document_before_opening_port(tmp_path, monkeypatch):
    from eda_ai_agent import native
    from eda_ai_agent.mcp_server import Tools
    from eda_ai_agent.service import Service

    port = FakePort()
    opened = []

    def open_port(checkout):
        opened.append(checkout)
        return port

    monkeypatch.setattr(native, "UpstreamPort", open_port)
    req = request()
    tools = Tools(Service(tmp_path, upstream_checkout="pinned", board_path=req["board_path"]))
    wrong = {**req, "board_path": r"C:\EDA\other_eda_ai_test.PcbDoc"}
    assert tools.call("eda_native_preview", {"request": wrong})["error"]["code"] == "WRONG_BOARD"
    assert tools.call("eda_native_apply", {"request": req})["error"]["code"] == "NATIVE_EXECUTOR_REQUIRED"
    production = {**req, "board_path": r"C:\customer\production.PcbDoc"}
    production_service = Service(tmp_path, upstream_checkout="pinned", board_path=production["board_path"])
    with pytest.raises(EdaError) as refused:
        production_service.native_preview(production)
    assert refused.value.code == "TEST_BOARD_REQUIRED" and opened == []
    refusal = Tools(production_service).call("eda_native_preview", {"request": production})
    assert refusal["error"]["code"] == "TEST_BOARD_REQUIRED"
    assert tools.call("eda_native_preview", {"request": {**req, "mode": "seed_once"}})["error"]["code"] == "POLICY_DENIED"
    malformed = {**req, "base_geometry_fingerprint": "bad"}
    assert tools.call("eda_native_preview", {"request": malformed})["error"]["code"] == "INVALID_SCHEMA"
    assert opened == []
    assert tools.call("eda_native_preview", {"request": req})["status"] == "PREVIEW_ONLY"
    assert opened == ["pinned"] and port.writes == 0
    assert not list(tmp_path.iterdir())


def test_native_requires_operator_ack(tmp_path):
    with pytest.raises(EdaError) as e: asyncio.run(native_attempt(FakePort(),tmp_path,request(),True))
    assert e.value.code=="OPERATOR_APPROVAL_REQUIRED"


def test_native_no_repeated_write(tmp_path):
    port=FakePort(); r=request()
    first=asyncio.run(native_attempt(port,tmp_path/"receipts",r,True,r["board_path"]))
    second=asyncio.run(native_attempt(port,tmp_path/"receipts",r,True,r["board_path"]))
    assert first["status"]=="APPLIED_UNVERIFIED_NATIVE" and second["replayed"] and port.writes==1


def test_native_timeout_never_blindly_retried(tmp_path):
    port=FakePort(fail=True); r=request()
    first=asyncio.run(native_attempt(port,tmp_path/"receipts",r,True,r["board_path"]))
    assert first["status"]=="IN_DOUBT"
    with pytest.raises(EdaError) as e: asyncio.run(native_attempt(port,tmp_path/"receipts",r,True,r["board_path"]))
    assert e.value.code=="RECOVERY_REQUIRED" and port.writes==1


def test_native_rejects_production_board(tmp_path):
    r=request(); r["board_path"]=r"C:\customer\production.PcbDoc"
    with pytest.raises(EdaError) as e: asyncio.run(native_attempt(FakePort(),tmp_path,r))
    assert e.value.code=="TEST_BOARD_REQUIRED"


def test_native_rejects_autorouter_mode(tmp_path):
    r=request(); r["mode"]="seed_once"
    with pytest.raises(EdaError) as e: asyncio.run(native_attempt(FakePort(),tmp_path,r))
    assert e.value.code=="POLICY_DENIED"


def test_native_unknown_requirement_is_not_silently_ignored(tmp_path):
    r=request(); r["differential_pair"]="SIGNAL_N"
    with pytest.raises(EdaError) as e: asyncio.run(native_attempt(FakePort(),tmp_path,r))
    assert e.value.code=="UNSUPPORTED_CONSTRAINT"
