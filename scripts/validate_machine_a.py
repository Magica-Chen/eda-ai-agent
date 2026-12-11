#!/usr/bin/env python3
"""Run actual offline tests and write an evidence report, never a native PASS."""
from __future__ import annotations
import argparse
import json
import os
import platform
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--report",default="docs/machine-a-validation.json")
    args=ap.parse_args()
    root=Path(__file__).resolve().parents[1]
    out=(root/args.report).resolve(); out.parent.mkdir(parents=True,exist_ok=True)
    xml=out.with_suffix(".xml")
    env=os.environ.copy(); env["PYTHONPATH"]=str(root/"src")
    start=time.monotonic()
    run=subprocess.run([sys.executable,"-m","pytest","-q",f"--junitxml={xml}"],cwd=root,env=env,
                       capture_output=True,text=True)
    print(run.stdout,end=""); print(run.stderr,end="",file=sys.stderr)
    totals={"tests":0,"failures":0,"errors":0,"skipped":0}
    sdk_status = "NOT_RUN"
    if xml.exists():
        results = ET.parse(xml).getroot()
        for suite in results.iter("testsuite"):
            for k in totals: totals[k]+=int(suite.attrib.get(k,0))
        case = results.find(".//testcase[@name='test_subprocess_lifecycle_parity[mcp-sdk]']")
        if case is not None and case.find("skipped") is None:
            sdk_status = "PASS" if case.find("failure") is None and case.find("error") is None else "FAIL"
    report={"project":"eda-ai-agent","python":sys.version,"platform":platform.platform(),
            "stage":"A_OFFLINE_REFERENCE_IMPLEMENTATION","status":"PASS" if run.returncode==0 else "FAIL",
            "elapsed_seconds":round(time.monotonic()-start,3),"counts":totals,
            "evidence":"Automated tests executed in this environment, including fixture writes and subprocess MCP calls.",
            "native_altium":"NOT_RUN","windows_execution":"NOT_RUN" if os.name!="nt" else "OFFLINE_ONLY",
            "mcp_official_sdk_v2":sdk_status,"real_ai_host_session":"NOT_RUN",
            "full_phase_a_backlog_complete":False,"production_ready":False}
    out.write_text(json.dumps(report,indent=2)+"\n",encoding="utf-8")
    return run.returncode

if __name__=="__main__": raise SystemExit(main())
