"""Scan the working tree and release archive members without printing matched content."""

import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import tarfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
# Skip tool internals and installed environments. The release may include
# forced Git additions, which scan_tree checks even under these directories.
SKIP = {".git", ".venv", ".pytest_cache", ".ruff_cache", "__pycache__"}
BOARD = {
    ".pcbdoc",
    ".schdoc",
    ".pcblib",
    ".schlib",
    ".prjpcb",
    ".intlib",
    ".prjscr",
    ".cam",
    ".odb",
    ".gbr",
    ".gerber",
    ".drl",
    ".step",
    ".stp",
    ".kicad_pcb",
    ".kicad_sch",
    ".brd",
    ".dch",
    ".dsn",
    ".net",
    ".ipc2581",
    ".kicad_mod",
    ".kicad_sym",
    ".kicad_pro",
    ".sch",
}
ARCHIVES = (".zip", ".whl", ".tar", ".gz", ".tgz", ".7z", ".rar")
LIMIT = 2 * 1024 * 1024
PATTERNS = {
    "user home path": re.compile(
        r"(?:/(?:home|Users)/[^/\s<>{}$]+|[a-z]:[\\/]+Users[\\/]+[^\\/\s<>{}$]+)", re.I
    ),
    "email address": re.compile(r"(?<![\w.+%-])[\w.+%-]{1,64}@[\w-]+(?:\.[\w-]+)+"),
    "credential": re.compile(
        r"(?:-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----|(?:AKIA|ASIA)[A-Z0-9]{16}\b|"
        r"gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
        r"(?:sk-|xox[baprs]-)[\w-]{16,}|AIza[\w-]{35}|"
        r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{12,}|"
        r"(?i:\bauthorization[\"']?\s*:\s*[\"']?bearer[ \t]+)[A-Za-z0-9._~+/-]+=*|"
        r"(?i:(?:api[_-]?key|(?:access[_-]?)?token|secret[_-]?(?:access[_-]?)?key|password|"
        r"hmac[_-]?key|client[_-]?secret)"
        r"[\"']?\s*[:=]\s*[\"']?)[\w/+.-]{16,})"
    ),
}


def sources(root):
    for folder, dirs, names in os.walk(root):
        base = Path(folder)
        for name in list(dirs):
            path = base / name
            if path.is_symlink():
                yield path
                dirs.remove(name)
            elif name in SKIP or name.endswith(".egg-info") or (path / "pyvenv.cfg").is_file():
                dirs.remove(name)
        for name in names:
            yield base / name


def inspect_member(name, size, read):
    path = PurePosixPath(name)
    project = path.parts[-2:] == ("altium_scripts", "EdaAiAgent.PrjScr")
    if project:
        provenance = json.loads((ROOT / "config/bridge-provenance.json").read_bytes())
        with read() as source:
            project = hashlib.file_digest(source, "sha256").hexdigest() == provenance["script_files"][path.name]
    if not project and set(PurePosixPath(path.name.lower().rstrip("~")).suffixes) & BOARD:
        return "design file"
    filename = path.name.lower()
    if filename == ".env" or filename.startswith(".env.") or path.suffix.lower() in {".pem", ".pfx", ".key"}:
        return "private configuration"
    if size > LIMIT and path.suffix.lower() in {".bin", ".exe", ".dll", ".pyd", ".so", ".dylib"}:
        return "oversized binary"
    if name.lower().endswith(ARCHIVES):
        return "unexpected nested archive"
    for label, regex in PATTERNS.items():
        if regex.search(name):
            return label
    # Read text incrementally, including large validation reports. Preserve
    # boundary context so paths and credentials split across chunks are checked.
    binary = "oversized binary" if size > LIMIT else "binary content"
    try:
        with io.TextIOWrapper(read(), encoding="utf-8-sig") as stream:
            tail = ""
            while chunk := stream.read(64 * 1024):
                if "\0" in chunk:
                    return binary
                content = tail + chunk
                for label, regex in PATTERNS.items():
                    checked = content
                    if label == "email address" and (
                        "altium_scripts" in path.parts or path.name in {"LICENSE", "NOTICE", "runtime.py"}
                    ):
                        # Retain the two original, public copyright notices in redistributed sources.
                        for author, contact in (("George Saliba", "george.saliba" + "@salitronic.com"),
                                                ("Vincent Himpe", "vincent.himpe" + "@gmail.com")):
                            checked = checked.replace(f"{author} <{contact}>", author)
                    if regex.search(checked):
                        return label
                tail = content[-512:]
    except UnicodeDecodeError:
        return binary
    return None


def scan_tree(root):
    findings = []
    paths = set(sources(root))
    # Forced additions under ignored build/cache directories also ship with Git.
    if (root / ".git").exists():
        tracked = subprocess.check_output(["git", "ls-files", "-z", "--cached"], cwd=root)
        paths.update(root / os.fsdecode(n) for n in tracked.split(b"\0") if n)
    for path in sorted(paths):
        if not path.exists() and not path.is_symlink():
            continue
        if (
            path.parent == root / "dist"
            and path.name.endswith((".whl", ".tar.gz"))
            and not path.is_symlink()
        ):
            findings.extend((path.name + "/" + n, problem) for n, problem in scan_archive(path))
            continue
        name = path.relative_to(root).as_posix()
        problem = (
            "symbolic link"
            if path.is_symlink()
            else inspect_member(name, path.stat().st_size, lambda: path.open("rb"))
        )
        if problem:
            findings.append((name, problem))
    return findings


def scan_archive(path):
    findings = []
    if path.suffix == ".whl":
        with zipfile.ZipFile(path) as archive:
            for f in archive.infolist():
                if not f.is_dir():
                    problem = (
                        "symbolic link"
                        if stat.S_ISLNK(f.external_attr >> 16)
                        else inspect_member(f.filename, f.file_size, lambda: archive.open(f))
                    )
                    if problem:
                        findings.append((f.filename, problem))
    else:
        with tarfile.open(path, "r:gz") as archive:
            for f in archive:
                if f.isdir():
                    continue
                problem = (
                    inspect_member(f.name, f.size, lambda: archive.extractfile(f))
                    if f.isfile()
                    else "non-regular archive member"
                )
                if problem:
                    findings.append((f.name, problem))
    return findings


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("archives", type=Path, nargs="*")
    args = parser.parse_args()
    findings = scan_tree(args.root)
    archives = args.archives
    for archive in archives:
        findings.extend(scan_archive(archive))
    for name, problem in findings:
        print(f"{name}: {problem}")
    print(f"Scanned source, dist and {len(archives)} additional archive(s); {len(findings)} finding(s)")
    return int(bool(findings))


if __name__ == "__main__":
    raise SystemExit(main())
