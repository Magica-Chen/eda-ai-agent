#!/usr/bin/env python3
"""Execute the offline release gates and record their observed results."""

import argparse
import json
import os
from pathlib import Path
import platform
import site
import subprocess
import sys
import sysconfig
import tempfile
import time
import venv
import xml.etree.ElementTree as ET

from build_release import INSTALLED_RELEASE_CHECK, ROOT, SDIST, WHEEL, __version__, build, packaging_source, sha256
from release_manifest import source_files
from scan_release import scan_archive, scan_tree
from eda_ai_agent.storage import digest


REQUIRED_SDK_CASES = {
    "test_subprocess_lifecycle_parity",
    "test_planning_subprocess_parity",
    "test_job_export_and_import_subprocess_parity",
    "test_transport_accepts_local_hmac_flags_in_either_position",
    "test_transport_rejects_duplicate_keys_then_continues",
}


def sdk_test_status(tree):
    suffix = "[mcp-sdk]"
    cases = [case for case in tree.iter("testcase") if case.get("name", "").endswith(suffix)]
    if any(case.find("failure") is not None or case.find("error") is not None for case in cases):
        return "FAIL"
    collected = {
        case.get("name").removesuffix(suffix) for case in cases
        if case.get("classname") == "tests.test_frontend_parity"
    }
    if not REQUIRED_SDK_CASES.issubset(collected) or any(case.find("skipped") is not None for case in cases):
        return "NOT_RUN"
    return "PASS"


def create_sdk_environment(path):
    venv.EnvBuilder(with_pip=True).create(path)
    paths = {"base": str(path), "platbase": str(path)}
    purelib = Path(sysconfig.get_path("purelib", scheme="venv", vars=paths))
    # A nested venv's system site is the base interpreter, not its caller.
    # Append the caller's active site directories after the probe's own packages.
    # ASCII literals also preserve non-ASCII Windows paths in older .pth readers.
    (purelib / "validation-dependencies.pth").write_text(
        "".join(f"import site; site.addsitedir({ascii(p)})\n" for p in site.getsitepackages()),
        encoding="ascii",
    )


def sdk_install(work):
    path = work / "sdk-env"
    create_sdk_environment(path)
    python = path / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "PYTHONHOME")}
    subprocess.run(
        [
            python,
            "-I",
            "-m",
            "pip",
            "--isolated",
            "install",
            "--no-index",
            "--no-build-isolation",
            ".[mcp-sdk]",
        ],
        cwd=packaging_source(ROOT, work),
        env=env,
        check=True,
    )
    subprocess.run(
        [
            python,
            "-I",
            "-c",
            INSTALLED_RELEASE_CHECK + """
from mcp.server import Server
import mcp_types, anyio
if eda_ai_agent.__version__ != sys.argv[1]:
    raise ValueError('SDK extra installation did not select this release in the temporary environment')
""",
            __version__,
        ],
        cwd=work,
        env=env,
        check=True,
    )


def windows_execution(platform_name, status, github_actions):
    if platform_name != "win32":
        return "NOT_RUN"
    if status != "PASS":
        return status
    return "PASS_OFFLINE_CI" if github_actions == "true" else "PASS_OFFLINE_LOCAL"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, default=ROOT / "docs/machine-a-validation.json")
    parser.add_argument(
        "--require-sdk",
        action="store_true",
        help="Verify the SDK extra install and require all SDK parity tests to pass",
    )
    args = parser.parse_args()
    out = args.report.resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    evidence_paths = [out, out.with_suffix(".xml"), out.parent / "wheel-smoke.json"]
    exclude = [path.relative_to(ROOT).as_posix() for path in evidence_paths if path.is_relative_to(ROOT)]
    files = source_files(exclude)
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True)
    result = dict(
        project="eda-ai-agent",
        version=__version__,
        stage="A_OFFLINE",
        status="FAIL",
        source={
            "base_commit": revision.stdout.strip() if revision.returncode == 0 else None,
            "description": "Exact working files identified by source_tree_sha256",
        },
        source_tree_sha256=digest(files),
        python=platform.python_version(),
        platform=sys.platform,
        native_altium="NOT_RUN",
        mcp_official_sdk_v2="NOT_RUN",
        sdk_extra_install="NOT_RUN",
        real_ai_host_session="NOT_RUN",
        full_phase_a_backlog_complete=False,
        production_ready=False,
        suite="NOT_RUN",
        build_and_clean_install="NOT_RUN",
        data_scan="NOT_RUN",
    )
    try:
        with tempfile.TemporaryDirectory(prefix="eda-validation-") as tmp:
            work = Path(tmp)
            xml = work / "pytest.xml"
            cmd = [sys.executable, "-m", "pytest", "-q", "--tb=short", f"--junitxml={xml}"]
            suite = subprocess.run(cmd, cwd=ROOT, env=dict(os.environ, PYTHONPATH=str(ROOT / "src")))
            result["suite"] = "PASS" if suite.returncode == 0 else "FAIL"
            tree = ET.parse(xml)
            totals = {
                key: sum(int(s.get(key, 0)) for s in tree.iter("testsuite"))
                for key in ("tests", "errors", "failures", "skipped")
            }
            totals["passed"] = totals["tests"] - totals["errors"] - totals["failures"] - totals["skipped"]
            result["counts"] = totals
            result["mcp_official_sdk_v2"] = sdk_test_status(tree)
            # Publish testcase identities, counts and durations. Diagnostic text,
            # hostnames and local paths from failures stay in the operator console.
            for node in tree.iter("testsuite"):
                node.attrib.pop("hostname", None)
            for tag in ("failure", "error", "skipped", "system-out", "system-err"):
                for node in tree.iter(tag):
                    node.clear()
            tree.write(out.with_suffix(".xml"), encoding="utf-8", xml_declaration=True)
            if suite.returncode:
                return suite.returncode
            if args.require_sdk:
                result["sdk_extra_install"] = "FAIL"
                if result["mcp_official_sdk_v2"] != "PASS":
                    raise ValueError("The SDK parity cases did not all pass")
                sdk_install(work)
                result["sdk_extra_install"] = "PASS"
            result["build_and_clean_install"] = "FAIL"
            build(ROOT / "dist", out.parent / "wheel-smoke.json")
            result["build_and_clean_install"] = "PASS"
            result["data_scan"] = "FAIL"
            findings = scan_tree(ROOT)
            artifacts = {}
            for name in (SDIST, WHEEL):
                path = ROOT / "dist" / name
                findings += scan_archive(path)
                artifacts[name] = sha256(path)
            if findings:
                raise ValueError(f"Release data scan failed: {findings}")
            result.update(data_scan="PASS", artifacts=artifacts)
            if source_files(exclude) != files:
                raise ValueError("Source files changed during validation")
            result["status"] = "PASS"
    finally:
        result["windows_execution"] = windows_execution(
            result["platform"], result["status"], os.environ.get("GITHUB_ACTIONS")
        )
        result["elapsed_seconds"] = round(time.monotonic() - start, 3)
        out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
