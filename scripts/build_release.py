"""Build the release from source, install its wheel offline, and exercise the installed entry points."""

import argparse
import gzip
import hashlib
from importlib import metadata
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import venv

from scan_release import ROOT, scan_archive, scan_tree

sys.path.insert(0, str(ROOT / "src"))
from eda_ai_agent import __version__
from eda_ai_agent.storage import atomic_json

STEM = "eda_ai_agent-" + __version__
WHEEL = STEM + "-py3-none-any.whl"
SDIST = STEM + ".tar.gz"
EPOCH = 315532800  # Earliest portable ZIP timestamp.
# A normalized project name and version, followed by the sdist suffix or wheel tags.
PROJECT_ARCHIVE = re.compile(
    r"eda_ai_agent-(?:[0-9]+!)?[0-9]+(?:\.[0-9]+)*(?:(?:a|b|rc)[0-9]+)?"
    r"(?:\.post[0-9]+)?(?:\.dev[0-9]+)?(?:\+[a-z0-9]+(?:\.[a-z0-9]+)*)?"
    r"(?:\.tar\.gz|(?:-[0-9][\w.]*)?(?:-[\w.]+){3}\.whl)"
)

# Both isolated interpreters check where the runtime was installed.
INSTALLED_RELEASE_CHECK = """
from importlib import metadata
from pathlib import Path
import sys, eda_ai_agent
if not Path(eda_ai_agent.__file__).resolve().is_relative_to(Path(sys.prefix).resolve()):
    raise ValueError("Imported runtime outside clean environment")
if metadata.version("eda-ai-agent") != eda_ai_agent.__version__:
    raise ValueError("Installed metadata and runtime versions differ")
"""


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def sdist_source_names(root):
    lists = list((root / "src").glob("*.egg-info/SOURCES.txt"))
    if len(lists) != 1:
        raise ValueError("Expected a Git checkout or the release source distribution")
    return lists[0].read_text(encoding="utf-8").splitlines()


def packaging_source(root, work):
    if (root / ".git").exists():
        return root
    # SOURCES.txt identifies the transferred files. A build in place would
    # rewrite that list to include the setup.cfg generated when packaging.
    dest = Path(tempfile.mkdtemp(prefix="build-source-", dir=work))
    root = root.resolve()
    for name in sdist_source_names(root):
        src = (root / name).resolve()
        relative = src.relative_to(root)
        target = dest / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
    return dest


def build_hook(hook, cwd, out, env):
    subprocess.run(
        [sys.executable, "-c", f"from setuptools.build_meta import {hook}; {hook}({str(out)!r})"],
        cwd=cwd,
        env=env,
        check=True,
    )


def normalized_sdist(source, target):
    # setuptools records build time and ownership in the tar and gzip headers.
    with tarfile.open(source) as original, target.open("wb") as stream:
        with gzip.GzipFile(filename="", mode="wb", fileobj=stream, mtime=EPOCH) as compressed:
            with tarfile.open(fileobj=compressed, mode="w") as archive:
                for member in sorted(original.getmembers(), key=lambda m: m.name):
                    member.mtime, member.uid, member.gid = EPOCH, 0, 0
                    member.uname = member.gname = ""
                    member.pax_headers = {}
                    archive.addfile(member, original.extractfile(member) if member.isfile() else None)


def clean_smoke(wheel, work, env):
    prefix = work / "clean"
    venv.EnvBuilder(with_pip=True).create(prefix)
    bin_dir = prefix / ("Scripts" if os.name == "nt" else "bin")
    python = bin_dir / ("python.exe" if os.name == "nt" else "python")
    cli = bin_dir / ("eda-ai-agent.exe" if os.name == "nt" else "eda-ai-agent")

    def run(*args, stdin=None):
        return subprocess.run(
            args, cwd=work, env=env, check=True, input=stdin, capture_output=True, text=True, timeout=120
        ).stdout

    run(python, "-I", "-m", "pip", "--isolated", "install", "--no-index", "--no-deps", wheel)
    if run(cli, "--version").strip() != __version__:
        raise ValueError("Installed CLI version differs")
    # Compare the complete published resource set and bytes with the source release.
    resources = {f"eda_ai_agent.schemas/{p.name}": sha256(p) for p in (ROOT / "schemas").glob("*.json")}
    schema_count = len(resources)
    resources["eda_ai_agent.config/bridge-provenance.json"] = sha256(ROOT / "config/bridge-provenance.json")
    resources.update({f"eda_ai_agent.altium_scripts/{p.name}": sha256(p)
                      for p in (ROOT / "altium_scripts").iterdir() if p.is_file()})
    run(
        python,
        "-I",
        "-c",
        INSTALLED_RELEASE_CHECK + """
from importlib import resources
import hashlib, json
for key, expected in json.loads(sys.argv[1]).items():
    package, filename = key.split("/")
    data = resources.files(package).joinpath(filename).read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("Changed resource: " + filename)
from eda_ai_agent.altium.bridge import script_project
assert script_project().is_file()
""",
        json.dumps(resources),
    )

    def command(*args):
        result = json.loads(run(cli, "--workspace", work / "workspace", *args))
        if result.get("ok") is not True:
            raise ValueError(f"Smoke command failed: {args[0]}")
        return result

    if command("capabilities")["version"] != __version__:
        raise ValueError("Capabilities version differs")
    command("init", "--board", ROOT / "examples/board.json")
    patch = work / "patch.json"
    command("route", "propose", "--task", ROOT / "examples/task.json", "--out", patch)
    receipt = command("route", "apply", "--patch", patch)
    verification = command("verify")
    if (
        receipt["status"] != "APPLIED_UNVERIFIED"
        or verification["violations"]
        or verification["unconnected_pad_pairs"]
        or verification["native_drc"] != "NOT_RUN"
    ):
        raise ValueError("Installed fixture did not complete the checked connection")
    messages = [
        dict(id=1, method="initialize", params=dict(protocolVersion="2025-11-25")),
        dict(method="notifications/initialized"),
        dict(id=2, method="tools/call", params=dict(name="eda_capabilities", arguments={})),
    ]
    output = run(cli, "mcp", stdin="".join(json.dumps(dict(jsonrpc="2.0", **m)) + "\n" for m in messages))
    hello, caps = map(json.loads, output.splitlines())
    if (
        hello["result"]["protocolVersion"] != "2025-11-25"
        or hello["result"]["serverInfo"]["version"] != __version__
        or caps["result"]["structuredContent"]["version"] != __version__
    ):
        raise ValueError("Installed MCP handshake or capability call differs")
    if "qualify" not in run(python, "-I", "-m", "eda_ai_agent.machine_b", "--help"):
        raise ValueError("Machine B operator commands missing")
    return schema_count


def build(dist, report):
    dist.mkdir(parents=True, exist_ok=True)
    result = dict(
        version=__version__,
        platform=sys.platform,
        python=sys.version.split()[0],
        native_altium="NOT_RUN",
        status="FAIL",
    )
    try:
        for path in dist.glob("eda_ai_agent-*"):
            if (
                path.name not in (SDIST, WHEEL)
                and PROJECT_ARCHIVE.fullmatch(path.name)
                and not path.is_symlink()
                and path.is_file()
            ):
                path.unlink()
        if findings := scan_tree(ROOT):
            raise ValueError(f"Source scan failed: {findings}")
        with tempfile.TemporaryDirectory(prefix="eda-release-") as tmp:
            work = Path(tmp)
            env = dict(
                os.environ,
                SOURCE_DATE_EPOCH=str(EPOCH),
                PYTHONNOUSERSITE="1",
                PIP_NO_INDEX="1",
                PIP_DISABLE_PIP_VERSION_CHECK="1",
            )
            for name in ("PYTHONHOME", "PYTHONPATH", "PYTHONOPTIMIZE"):
                env.pop(name, None)
            build_hook("build_sdist", packaging_source(ROOT, work), work, env)
            normalized = work / "normalized"
            normalized.mkdir()
            normalized_sdist(work / SDIST, normalized / SDIST)
            # Building from the sdist tests its package mappings independently of the checkout.
            with tarfile.open(normalized / SDIST) as archive:
                archive.extractall(work, filter="data")
            build_hook("build_wheel", work / STEM, normalized, env)
            for name in (SDIST, WHEEL):
                if findings := scan_archive(normalized / name):
                    raise ValueError(f"Archive scan failed: {findings}")
            count = clean_smoke(normalized / WHEEL, work, env)
            for name in (SDIST, WHEEL):
                shutil.copyfile(normalized / name, dist / name)
            result.update(
                status="PASS",
                artifacts={n: sha256(dist / n) for n in (SDIST, WHEEL)},
                build_tools={k: metadata.version(k) for k in ("setuptools", "wheel")},
                schema_files=count,
                install="isolated venv, pip --no-index --no-deps",
                checks=[
                    "version",
                    "capabilities",
                    "fixture_init_propose_apply_verify",
                    "legacy_mcp_initialize_and_call",
                    "machine_b_help",
                    "schemas",
                    "bridge_provenance",
                ],
            )
    finally:
        atomic_json(report, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    parser.add_argument("--report", type=Path, default=ROOT / "docs/wheel-smoke.json")
    args = parser.parse_args()
    build(args.dist.resolve(), args.report)
