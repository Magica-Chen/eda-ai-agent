"""Bind the validated archives and the exact source tree to one release inventory."""

import argparse
import json
from pathlib import Path
import subprocess

from build_release import ROOT, SDIST, WHEEL, __version__, sha256
from eda_ai_agent.capabilities import registry
from eda_ai_agent.storage import digest, read_json

REPORTS = {"docs/machine-a-validation.json", "docs/machine-a-validation.xml", "docs/wheel-smoke.json"}
MANIFEST = "ARTIFACT_MANIFEST.json"


def source_files(exclude=()):
    # Include pending release changes before the operator commits the package.
    # Do not follow Git ignores to collect workspaces, environments or archives.
    if (ROOT / ".git").exists():
        output = subprocess.check_output(
            ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=ROOT
        )
        names = [part.decode("utf-8") for part in output.split(b"\0") if part]
    else:
        # From an sdist use setuptools' shipped list, which also names the source files.
        lists = list((ROOT / "src").glob("*.egg-info/SOURCES.txt"))
        if len(lists) != 1:
            raise ValueError("Expected a Git checkout or the release source distribution")
        names = lists[0].read_text(encoding="utf-8").splitlines()
    return {
        name: sha256(ROOT / name)
        for name in sorted(set(names) - REPORTS - {MANIFEST} - set(exclude))
        if ".egg-info/" not in name and (ROOT / name).is_file()
    }


def manifest(dist, report):
    sources = source_files()
    validation = read_json(report)
    smoke = read_json(ROOT / "docs/wheel-smoke.json")
    artifacts = {name: sha256(dist / name) for name in (SDIST, WHEEL)}
    if not (
        smoke["status"] == validation["status"] == "PASS"
        and smoke["version"] == validation["version"] == __version__
        and validation["source_tree_sha256"] == digest(sources)
        and smoke["artifacts"] == validation["artifacts"] == artifacts
    ):
        raise ValueError(
            "Release files, wheel smoke and validation report must describe the same passing build"
        )
    rows = registry()["commands"]
    return dict(
        project="eda-ai-agent",
        version=__version__,
        source=validation["source"],
        source_tree_sha256=digest(sources),
        files=sources,
        artifacts=artifacts,
        reports={name: sha256(ROOT / name) for name in sorted(REPORTS)},
        tests=validation["counts"],
        upstream_pin=read_json(ROOT / "config/upstream-pin.json"),
        schemas=sorted(p.stem for p in (ROOT / "schemas").glob("*.json")),
        command_contracts=sorted(read_json(ROOT / "schemas/commands.v1.json")["$defs"]),
        native_validation="NOT_RUN",
        offline_backend=["fixture", "contract_fake"],
        commands={r["name"]: r["implementation_state"] for r in rows},
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dist", type=Path, default=ROOT / "dist")
    checks = parser.add_mutually_exclusive_group()
    checks.add_argument("--check", action="store_true", help="Compare the full manifest after building")
    checks.add_argument(
        "--check-source", action="store_true", help="Check the saved source inventory before building"
    )
    args = parser.parse_args(argv)
    path = ROOT / MANIFEST
    if args.check_source:
        saved = read_json(path)
        sources = source_files()
        if sources != saved.get("files") or digest(sources) != saved.get("source_tree_sha256"):
            raise SystemExit("Release manifest source inventory is stale")
        return
    data = manifest(args.dist, ROOT / "docs/machine-a-validation.json")
    if args.check:
        if data != read_json(path):
            raise SystemExit("Release manifest is stale")
    else:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
