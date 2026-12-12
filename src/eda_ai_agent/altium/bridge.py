"""Owned Altium transport, packaged script provenance and error translation."""
from __future__ import annotations

import hashlib
import sys
from dataclasses import dataclass
from importlib.resources import files
from pathlib import Path

from .document_files import DocumentFiles
from .runtime import FileBridge, WORKSPACE
from ..storage import strict_loads
from ..errors import EdaError, require


def resources(package, source):
    try:
        return files(package)
    except ModuleNotFoundError:
        return Path(__file__).resolve().parents[3] / source


PIN = strict_loads(resources("eda_ai_agent.config", "config").joinpath("bridge-provenance.json").read_bytes())


def script_project():
    directory = resources("eda_ai_agent.altium_scripts", "altium_scripts")
    for name, expected in PIN["script_files"].items():
        try:
            actual = hashlib.sha256(directory.joinpath(name).read_bytes()).hexdigest()
        except OSError:
            actual = None
        require(actual == expected, "SCRIPT_INTEGRITY_FAILURE", "Packaged Altium script differs", file=name)
    return directory.joinpath("EdaAiAgent.PrjScr")


@dataclass(frozen=True)
class WireReply:
    backend: str
    data: dict | list


class AltiumTransport:
    document_files = DocumentFiles()
    backend = "owned_altium"

    def __init__(self):
        require(sys.platform == "win32", "WINDOWS_REQUIRED", "Altium requires a Windows host")
        script_project()
        self._bridge = FileBridge(PIN, WORKSPACE)

    def instance_info(self):
        return self._bridge.get_altium_status()

    def file_exists(self, path):
        return Path(path).is_file()

    async def _exchange(self, verb, params):
        return WireReply(self.backend, await self._bridge.exchange(verb, params))


def native_failure(exc, wire, write):
    code = getattr(exc, "code", None)
    details = getattr(exc, "details", {}) or {}
    recovery = details.get("recovery") if isinstance(details, dict) else None
    if isinstance(exc, EdaError) and code in ("NATIVE_HOST_REQUIRED", "NATIVE_NOT_SENT", "VERSION_MISMATCH"):
        return exc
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
