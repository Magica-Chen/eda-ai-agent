"""Record the active distribution metadata of the release engineering environment."""

from importlib import metadata
import json
from pathlib import Path
import sys
import tomllib

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parents[1]
# Distributions with older metadata. Reviewed their own LICENSE files, not
# the notices for third-party components that some build tools carry.
LICENSES = {
    "setuptools": "MIT",
    "wheel": "MIT",
    "pytest": "MIT",
    "pygments": "BSD-2-Clause",
    "pluggy": "MIT",
    "packaging": "Apache-2.0 OR BSD-2-Clause",
    "mcp": "MIT",
    "mcp-types": "MIT",
    "h11": "MIT",
}


def declarations(config):
    project = config["project"]
    return {
        "core": project["dependencies"],
        **project["optional-dependencies"],
        "build": config["build-system"]["requires"],
    }


def resolve(roots):
    packages = {}
    for group, requirements in roots.items():
        pending = [(Requirement(r), "") for r in requirements]
        seen = set()
        while pending:
            req, parent_extra = pending.pop()
            if req.marker and not req.marker.evaluate({"extra": parent_extra}):
                continue
            name = canonicalize_name(req.name)
            dist = metadata.distribution(name)
            if dist.version not in req.specifier:
                raise ValueError(f"{dist.metadata['Name']} {dist.version} does not satisfy {req}")
            license_id = dist.metadata.get("License-Expression") or LICENSES.get(name)
            if not license_id:
                raise ValueError(f"Review the license files for {name} {dist.version}")
            row = packages.setdefault(name, dict(version=dist.version, license=license_id, groups=[]))
            if group not in row["groups"]:
                row["groups"].append(group)
            for extra in {""} | req.extras:
                if (name, extra) not in seen:
                    seen.add((name, extra))
                    pending.extend((Requirement(child), extra) for child in dist.requires or [])
    return dict(sorted(packages.items()))


def main():
    roots = declarations(tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8")))
    packages = resolve(roots)
    inventory = dict(python=sys.version.split()[0], platform=sys.platform, direct=roots, packages=packages)
    (ROOT / "config/dependency-inventory.json").write_text(
        json.dumps(inventory, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    table = ["| Distribution | Observed version | License | Used by |", "|---|---|---|---|"]
    for name, row in packages.items():
        table.append(f"| {name} | {row['version']} | {row['license']} | {', '.join(row['groups'])} |")
    p = ROOT / "THIRD_PARTY_NOTICES.md"
    before, marker, rest = p.read_text(encoding="utf-8").partition("<!-- inventory -->")
    if not marker:
        raise ValueError("Dependency table marker missing")
    _, end, after = rest.partition("<!-- end inventory -->")
    if not end:
        raise ValueError("Dependency table end marker missing")
    p.write_text(
        before + marker + "\n\n" + "\n".join(table) + "\n\n" + end + after,
        encoding="utf-8",
        newline="\n",
    )
    pins = [f"{name}=={row['version']}" for name, row in packages.items() if "mcp-sdk" in row["groups"]]
    (ROOT / "config/mcp-constraints.txt").write_text(
        "# Observed SDK closure plus Windows-only marker dependencies.\n"
        + "\n".join(pins)
        + '\ncolorama==0.4.6; sys_platform == "win32"\npywin32==311; sys_platform == "win32"\n',
        encoding="utf-8",
        newline="\n",
    )
    contracts = [f"{name}=={row['version']}" for name, row in packages.items()
                 if {"test", "build"}.intersection(row["groups"]) and name != "colorama"]
    (ROOT / "config/contract-constraints.txt").write_text(
        "# Machine A test and build versions, plus pytest's Windows dependency.\n"
        + "\n".join(contracts) + '\ncolorama==0.4.6; sys_platform == "win32"\n',
        encoding="utf-8",
        newline="\n",
    )


if __name__ == "__main__":
    main()
