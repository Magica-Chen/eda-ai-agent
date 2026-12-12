"""The only production path into the independently installed upstream checkout."""

from __future__ import annotations

import importlib
import subprocess
import sys
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from .document_files import DocumentFiles
from ..storage import strict_loads
from ..errors import EdaError, require


def load_pin():
    try:
        directory = files("eda_ai_agent.config")
    except ModuleNotFoundError:
        directory = Path(__file__).resolve().parents[3] / "config"
    return strict_loads(directory.joinpath("upstream-pin.json").read_text(encoding="utf-8"))


PIN = load_pin()


def verify_checkout(checkout):
    repo = Path(checkout).resolve()

    def git(*args):
        return subprocess.run(
            ["git", "-C", str(repo), *args],
            stdin=subprocess.DEVNULL,
            check=True,
            capture_output=True,
            text=True,
            timeout=15,
        ).stdout.strip()

    try:
        root, revision, dirty = (
            git("rev-parse", "--show-toplevel"),
            git("rev-parse", "HEAD"),
            git("status", "--porcelain", "--untracked-files=all"),
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise EdaError("UPSTREAM_NOT_INSTALLED", "Supply the pinned upstream checkout") from exc
    require(
        Path(root).resolve() == repo and revision == PIN["commit"] and not dirty,
        "UPSTREAM_VERSION_MISMATCH",
        "A clean pinned checkout is required",
        expected=PIN["commit"],
        actual=revision,
    )
    return repo


@dataclass(frozen=True)
class WireReply:
    backend: str
    data: dict | list


class PinnedUpstreamTransport:
    document_files = DocumentFiles()
    backend = "pinned_upstream"

    def __init__(self, checkout):
        require(sys.platform == "win32", "WINDOWS_REQUIRED", "Altium requires a Windows host")
        repo = verify_checkout(checkout)
        src = repo / "src"
        sys.path.insert(0, str(src))
        try:
            for name in ("eda_agent", "eda_agent.bridge"):
                module = importlib.import_module(name)
                origin = getattr(module, "__file__", None)
                require(
                    origin is not None and Path(origin).resolve().is_relative_to(src),
                    "UPSTREAM_VERSION_MISMATCH",
                    "Another upstream install was imported",
                    module=name,
                )
            self._bridge = module.get_bridge()
        except ImportError as exc:
            raise EdaError("UPSTREAM_NOT_INSTALLED", "Install the pinned upstream dependencies") from exc
        finally:
            sys.path.remove(str(src))

    def instance_info(self):
        return self._bridge.get_altium_status()

    def file_exists(self, path):
        return Path(path).is_file()

    async def _exchange(self, verb, params):
        data = await self._bridge.send_command_async(verb.wire, params, timeout=verb.timeout)
        return WireReply(self.backend, data)


def native_failure(exc, wire, write):
    code = getattr(exc, "code", None)
    details = getattr(exc, "details", {}) or {}
    recovery = details.get("recovery") if isinstance(details, dict) else None
    if code == "PROTOCOL_VERSION_MISMATCH":
        mapped = "VERSION_MISMATCH"
    elif code == "ALTIUM_TIMEOUT" or isinstance(exc, TimeoutError):
        mapped = (
            "NATIVE_NOT_SENT"
            if isinstance(details, dict) and details.get("request_withdrawn") is True
            else "IN_DOUBT"
        )
    elif write and (
        code in (None, "SCRIPT_CRASHED", "CORRUPT_RESPONSE")
        or isinstance(exc, ConnectionError)
        or (isinstance(recovery, dict) and recovery.get("fault") == "corrupt_response")
    ):
        mapped = "IN_DOUBT"
    else:
        mapped = "NATIVE_COMMAND_FAILED"
    return EdaError(mapped, str(exc), verb=wire, upstream_code=code, upstream_details=details)
