"""Release gates that exercise the published inventory, operator reference and data scanner."""

import ast
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tomllib
import xml.etree.ElementTree as ET
import zipfile

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from eda_ai_agent import __version__
from eda_ai_agent.capabilities import registry

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import build_release
import release_manifest
import validate_machine_a
from dependency_inventory import declarations
from operator_docs import capability_rows, command_reference, rendered
from scan_release import LIMIT, scan_archive, scan_tree


def test_every_dependency_is_inventoried():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    inventory = json.loads((ROOT / "config/dependency-inventory.json").read_text(encoding="utf-8"))
    groups = declarations(config)
    assert inventory["direct"] == groups
    packages = inventory["packages"]
    expected_pins = [f"{name}=={row['version']}" for name, row in packages.items()
                     if "mcp-sdk" in row["groups"]]
    expected_pins.extend(['colorama==0.4.6; sys_platform == "win32"', 'pywin32==311; sys_platform == "win32"'])
    constraints = (ROOT / "config/mcp-constraints.txt").read_text(encoding="utf-8")
    pins = [line.strip() for line in constraints.splitlines() if line.strip() and not line.startswith("#")]
    assert sorted(pins) == sorted(expected_pins)
    contract_pins = (ROOT / "config/contract-constraints.txt").read_text(encoding="utf-8").splitlines()
    expected = [f"{name}=={row['version']}" for name, row in packages.items()
                if {"test", "build"}.intersection(row["groups"]) and name != "colorama"]
    expected.append('colorama==0.4.6; sys_platform == "win32"')
    assert sorted(line for line in contract_pins if line and not line.startswith("#")) == sorted(expected)
    notices = (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    for name, row in packages.items():
        assert row["license"] and f"| {name} | {row['version']} | {row['license']} |" in notices
    for group, requirements in groups.items():
        for spec in requirements:
            req = Requirement(spec)
            row = packages[canonicalize_name(req.name)]
            assert group in row["groups"] and row["version"] in req.specifier

    # Detect imports that bypass packaging metadata. Optional SDK imports
    # belong only to the SDK transport. The pinned bridge is imported on B.
    for path in (ROOT / "src/eda_ai_agent").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                imports = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                imports = [node.module]
            else:
                continue
            for module in imports:
                name = module.split(".")[0]
                if name in sys.stdlib_module_names or name == "eda_ai_agent":
                    continue
                group = "mcp-sdk" if path.name == "mcp_sdk.py" else "core"
                assert group in packages.get(canonicalize_name(name), {}).get("groups", []), (path, name)


def test_runtime_subprocesses_set_stdin_explicitly():
    # The Windows SDK server can have a pending read on its stdio transport
    # while a tool handler launches a child. The child needs its own stdin.
    launchers = {"run", "Popen", "check_output", "check_call", "call"}
    violations = []
    for path in sorted((ROOT / "src").rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name == "subprocess":
                        names.update(f"{alias.asname or alias.name}.{name}" for name in launchers)
            elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module == "subprocess":
                for alias in node.names:
                    if alias.name == "*":
                        names.update(launchers)
                    elif alias.name in launchers:
                        names.add(alias.asname or alias.name)

        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and ast.unparse(node.func) in names:
                stdin = next((kw.value for kw in node.keywords if kw.arg == "stdin"), None)
                if stdin is None or isinstance(stdin, ast.Constant) and stdin.value is None:
                    violations.append(f"{path.relative_to(ROOT)}:{node.lineno}")
    assert not violations, f"Subprocess inherits server stdin at {', '.join(violations)}"


def test_release_version_and_cli(capsys):
    from eda_ai_agent import cli

    with pytest.raises(SystemExit) as done:
        cli.main(["--version"])
    assert done.value.code == 0
    assert capsys.readouterr().out.strip() == registry()["version"] == __version__


def test_operator_reference_and_matrix_match_commands():
    guide = ROOT / "docs/OPERATOR_GUIDE.md"
    matrix = ROOT / "docs/CAPABILITY_MATRIX.md"
    assert guide.read_text(encoding="utf-8") == rendered(guide, command_reference())
    text = matrix.read_text(encoding="utf-8")
    assert text == rendered(matrix, capability_rows())
    rows = [
        line.split(" | ")
        for line in text.split("<!-- generated -->")[1].split("<!-- end generated -->")[0].splitlines()
        if line.startswith("| `")
    ]
    assert {row[0][3:-1]: (row[1], row[3].removesuffix(" |")) for row in rows} == {
        c["name"]: (c["implementation_state"], c["native_validation_state"]) for c in registry()["commands"]
    }


@pytest.mark.parametrize(
    ("filename", "data", "reason"),
    [
        ("private.PcBdOc", b"pcb", "design file"),
        ("capture.SchDoc.bak", b"pcb", "design file"),
        ("source.txt", ("/ho" + "me/operator/private").encode(), "user home path"),
        (
            "settings.json",
            json.dumps({"path": "C:" + "\\Users" + "\\operator\\work"}).encode(),
            "user home path",
        ),
        ("contact.txt", ("person" + "@" + "domain.test").encode(), "email address"),
        ("log.txt", ("gh" + "p_" + "9" * 36).encode(), "credential"),
        ("config.json", json.dumps({"api_key": "a" * 32}).encode(), "credential"),
        (".env.local", b"EDA_HMAC_KEY=" + b"0" * 32, "private configuration"),
        (".env.production", b"SETTING=example", "private configuration"),
        ("headers.txt", b"Authorization: Bearer " + b"a1b2" * 8, "credential"),
        ("headers.json", json.dumps({"authorization": "bearer " + "a9" * 16}).encode(), "credential"),
        ("notes.txt", b'hmac_key = "' + b"0" * 32 + b'"', "credential"),
        ("notes.yml", b'client_secret: "' + b"1" * 32 + b'"', "credential"),
        ("dump.bin", b"\xff" * (LIMIT + 1), "oversized binary"),
    ],
    ids=[
        "pcb",
        "schematic-backup",
        "unix-home",
        "windows-home",
        "email",
        "token",
        "json-key",
        "local-env",
        "production-env",
        "bearer-header",
        "bearer-json",
        "hmac-setting",
        "client-setting",
        "large-binary",
    ],
)
def test_data_scan_checks_tree_and_archives(tmp_path, filename, data, reason):
    source = tmp_path / "source"
    source.mkdir()
    (source / filename).write_bytes(data)
    assert scan_tree(source) == [(filename, reason)]
    wheel = tmp_path / "package.whl"
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr(filename, data)
    assert scan_archive(wheel) == [(filename, reason)]
    sdist = tmp_path / "package.tar.gz"
    with tarfile.open(sdist, "w:gz") as archive:
        member = tarfile.TarInfo(filename)
        member.size = len(data)
        archive.addfile(member, io.BytesIO(data))
    assert scan_archive(sdist) == [(filename, reason)]


def test_large_text_report_is_scanned(tmp_path):
    source = tmp_path / "validation.xml"
    source.write_text("<suite>" + "X" * (LIMIT + 1) + "</suite>")
    assert scan_tree(tmp_path) == []
    with source.open("a") as report:
        report.write(("example" + "@" + "domain.test"))
    assert scan_tree(tmp_path) == [("validation.xml", "email address")]

    binary = tmp_path / "payload.bin"
    source.rename(binary)
    assert scan_tree(tmp_path) == [("payload.bin", "oversized binary")]


@pytest.mark.parametrize("drift", ["edit", "addition", "deletion", "files", "digest"])
def test_source_preflight_checks_saved_manifest_before_build(tmp_path, monkeypatch, drift):
    monkeypatch.setattr(release_manifest, "ROOT", tmp_path)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    source = tmp_path / "source.py"
    source.write_bytes(b"original")
    files = release_manifest.source_files()
    saved = {"files": files, "source_tree_sha256": release_manifest.digest(files)}
    path = tmp_path / release_manifest.MANIFEST
    path.write_text(json.dumps(saved), encoding="utf-8")
    release_manifest.main(["--check-source"])
    if drift == "edit":
        source.write_bytes(b"changed")
    elif drift == "addition":
        (tmp_path / "new.py").touch()
    elif drift == "deletion":
        source.unlink()
    elif drift == "files":
        saved["files"] = {}
    else:
        saved["source_tree_sha256"] = "0" * 64
    before = json.dumps(saved).encode()
    path.write_bytes(before)
    with pytest.raises(SystemExit, match="source inventory is stale"):
        release_manifest.main(["--check-source"])
    assert path.read_bytes() == before


def test_ci_checks_source_before_validation_and_runs_sdk_on_windows():
    workflow = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
    contracts, sdk = workflow.split("\n  optional-sdk:\n")
    for job in (contracts, sdk):
        commands = [line.strip().removeprefix("- run: ") for line in job.splitlines()
                    if line.strip().startswith("- run: ")]
        check = commands.index("python scripts/release_manifest.py --check-source")
        assert check < next(i for i, cmd in enumerate(commands) if "validate_machine_a.py" in cmd)
        if "python scripts/release_manifest.py" in commands:
            assert check < commands.index("python scripts/release_manifest.py")
    assert "os: [ubuntu-latest, windows-latest]" in sdk
    assert "runs-on: ${{ matrix.os }}" in sdk
    assert "python scripts/validate_machine_a.py --require-sdk" in sdk
    assert "name: sdk-validation-${{ matrix.os }}" in sdk


def test_build_prunes_only_stale_project_archives_before_scanning(tmp_path, monkeypatch):
    dist = tmp_path / "dist"
    dist.mkdir()
    keep = {
        build_release.WHEEL, build_release.SDIST, "other-1.0-py3-none-any.whl",
        "eda_ai_agent_tools-1.0-py3-none-any.whl", "eda_ai_agent-tools-1.0.tar.gz",
        "eda_ai_agent-0.1.0a1.tar.gz.bak", "eda_ai_agent-notes.tar.gz", "eda_ai_agent-2025notes.tar.gz",
    }
    stale = {"eda_ai_agent-0.1.0a1-py3-none-any.whl", "eda_ai_agent-0.1.0a1.tar.gz",
             "eda_ai_agent-0.1.0a1-1-cp311-abi3-win_amd64.whl"}
    for name in keep | stale:
        (dist / name).write_bytes(b"original")
    nested = dist / "archive" / "eda_ai_agent-0.1.0a1.tar.gz"
    nested.parent.mkdir()
    nested.touch()

    def scan_before_build(_):
        assert {p.name for p in dist.iterdir() if p.is_file()} == keep
        assert all((dist / name).read_bytes() == b"original" for name in keep)
        assert nested.is_file()
        return [("test", "stop before packaging")]

    monkeypatch.setattr(build_release, "scan_tree", scan_before_build)
    with pytest.raises(ValueError, match="stop before packaging"):
        build_release.build(dist, tmp_path / "smoke.json")


def test_sdk_install_accepts_canonical_prefix_and_refuses_outside(tmp_path, monkeypatch):
    import eda_ai_agent
    from importlib import metadata
    from types import ModuleType

    # Exercise the actual child probe with two spellings of its temporary prefix.
    env = tmp_path / "sdk-env"
    lib = env / "lib"
    lib.mkdir(parents=True)
    monkeypatch.setattr(sys, "prefix", str(lib / ".."))
    monkeypatch.setattr(metadata, "version", lambda name: __version__)
    monkeypatch.setattr(validate_machine_a, "create_sdk_environment", lambda path: None)
    for name in ("mcp", "mcp.server", "mcp_types", "anyio"):
        monkeypatch.setitem(sys.modules, name, ModuleType(name))
    sys.modules["mcp.server"].Server = object
    probes = []

    def run(command, **kwargs):
        if "-c" in command:
            probes.append(command)
            monkeypatch.setattr(sys, "argv", ["-c", command[-1]])
            exec(command[command.index("-c") + 1], {})

    monkeypatch.setattr(validate_machine_a.subprocess, "run", run)
    monkeypatch.setattr(eda_ai_agent, "__file__", str(lib / "eda_ai_agent.py"))
    validate_machine_a.sdk_install(tmp_path)
    assert len(probes) == 1
    monkeypatch.setattr(eda_ai_agent, "__file__", str(lib / ".." / ".." / "outside.py"))
    with pytest.raises(ValueError, match="outside clean environment"):
        validate_machine_a.sdk_install(tmp_path)


@pytest.mark.parametrize(("scenario", "expected"), [
    ("complete", "PASS"), ("error", "FAIL"), ("failure", "FAIL"), ("skipped", "NOT_RUN"),
    ("missing", "NOT_RUN"), ("empty", "NOT_RUN"), ("future-failure", "FAIL"),
])
def test_sdk_report_uses_all_parity_cases(scenario, expected):
    suite = ET.Element("testsuite")
    for name in sorted(validate_machine_a.REQUIRED_SDK_CASES):
        is_planning = name == "test_planning_subprocess_parity"
        if scenario == "empty" or (is_planning and scenario == "missing"):
            continue
        case = ET.SubElement(suite, "testcase", classname="tests.test_frontend_parity", name=name + "[mcp-sdk]")
        if is_planning and scenario in ("error", "failure", "skipped"):
            ET.SubElement(case, scenario)
    if scenario == "future-failure":
        added = ET.SubElement(suite, "testcase", classname="tests.test_extra", name="test_extra[mcp-sdk]")
        ET.SubElement(added, "failure")
    assert validate_machine_a.sdk_test_status(suite) == expected


def test_inventory_generation_uses_utf8_for_all_files(tmp_path):
    (tmp_path / "pyproject.toml").write_bytes((ROOT / "pyproject.toml").read_bytes())
    (tmp_path / "config").mkdir()
    notices = tmp_path / "THIRD_PARTY_NOTICES.md"
    notices.write_text("Résumé · ©\n<!-- inventory -->\n<!-- end inventory -->\n", encoding="utf-8")
    subprocess.run([
        sys.executable, "-X", "warn_default_encoding", "-W", "error::EncodingWarning", "-c",
        """
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import dependency_inventory as inventory
inventory.ROOT = Path.cwd()
inventory.resolve = lambda roots: {}
inventory.main()
""", str(ROOT / "scripts"),
    ], cwd=tmp_path, check=True)
    assert notices.read_bytes().startswith("Résumé · ©\n".encode("utf-8"))


@pytest.mark.parametrize("operation", ["build", "sdk-install"])
def test_sdist_validation_preserves_transferred_source_list(tmp_path, monkeypatch, operation):
    root = tmp_path / "unpacked"
    index = Path("src/eda_ai_agent.egg-info/SOURCES.txt")
    (root / index.parent).mkdir(parents=True)
    listing = "pyproject.toml\n" + index.as_posix() + "\n"
    (root / index).write_text(listing, encoding="utf-8")
    (root / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    (root / "setup.cfg").write_text("[egg_info]\n", encoding="utf-8")
    monkeypatch.setattr(build_release, "ROOT", root)
    monkeypatch.setattr(validate_machine_a, "ROOT", root)
    monkeypatch.setattr(release_manifest, "ROOT", root)
    original = release_manifest.source_files()

    def setuptools_build(cwd):
        assert (cwd / "pyproject.toml").read_bytes() == (root / "pyproject.toml").read_bytes()
        (cwd / index).write_text(listing + "setup.cfg\n", encoding="utf-8")
        raise RuntimeError("stop after setuptools updates its source list")

    if operation == "build":
        monkeypatch.setattr(build_release, "build_hook", lambda hook, cwd, out, env: setuptools_build(cwd))
    else:
        monkeypatch.setattr(validate_machine_a, "create_sdk_environment", lambda path: None)
        monkeypatch.setattr(validate_machine_a.subprocess, "run", lambda args, **kw: setuptools_build(kw["cwd"]))
    with pytest.raises(RuntimeError, match="updates its source list"):
        if operation == "build":
            build_release.build(tmp_path / "dist", tmp_path / "smoke.json")
        else:
            validate_machine_a.sdk_install(tmp_path)
    assert (root / index).read_text(encoding="utf-8") == listing
    assert release_manifest.source_files() == original


def test_nested_sdk_environment_sees_the_calling_venvs_dependencies(tmp_path):
    import venv

    outer = tmp_path / "operator"
    venv.EnvBuilder(with_pip=False).create(outer)
    python = outer / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
    child = tmp_path / "sdk-env"
    # Put a dependency exclusively in the operator's venv. Run the production
    # setup under that interpreter, then probe from its isolated child process.
    subprocess.run([python, "-I", "-c", """
from importlib.util import find_spec
from pathlib import Path
import sys, sysconfig
assert sys.prefix != sys.base_prefix
assert find_spec("local_qualification_dependency") is None
(Path(sysconfig.get_path("purelib")) / "local_qualification_dependency.py").write_text(
    "VALUE = 71", encoding="ascii")
sys.path.insert(0, sys.argv[1])
from validate_machine_a import create_sdk_environment
create_sdk_environment(Path(sys.argv[2]))
""", str(ROOT / "scripts"), str(child)], check=True)
    child_python = child / python.relative_to(outer)
    subprocess.run([child_python, "-I", "-c", """
from pathlib import Path
import sys, local_qualification_dependency as dependency
assert dependency.VALUE == 71
assert Path(dependency.__file__).resolve().is_relative_to(Path(sys.argv[1]).resolve())
assert Path(sys.prefix).resolve() == Path(sys.argv[2]).resolve()
""", str(outer), str(child)], check=True)


@pytest.mark.parametrize(("platform_name", "status", "actions", "expected"), [
    ("win32", "PASS", None, "PASS_OFFLINE_LOCAL"),
    ("win32", "PASS", "false", "PASS_OFFLINE_LOCAL"),
    ("win32", "PASS", "true", "PASS_OFFLINE_CI"),
    ("win32", "FAIL", None, "FAIL"),
    ("linux", "PASS", "true", "NOT_RUN"),
])
def test_windows_execution_status(platform_name, status, actions, expected):
    assert validate_machine_a.windows_execution(platform_name, status, actions) == expected
