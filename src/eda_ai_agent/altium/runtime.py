# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 George Saliba <george.saliba@salitronic.com>
# Modified by eda-ai-agent contributors for the Altium-only bridge.
"""Owned file IPC. A form instance, request ID and script stamp bind each exchange."""

import asyncio
import ctypes
from ctypes import wintypes
import json
import locale
import os
from pathlib import Path
import re
import time
from uuid import uuid4

from ..errors import EdaError, require
from ..storage import strict_loads

WORKSPACE = r"C:\ProgramData\eda-ai-agent\workspace"
CAPTION = "EDA AI Agent Altium "
SESSION = uuid4().hex[:12]


def host_windows():
    """Find visible owned forms in X2.exe and their per-start generations."""
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user.EnumWindows.argtypes = [callback, wintypes.LPARAM]
    user.IsWindowVisible.argtypes = [wintypes.HWND]
    user.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    found = []

    @callback
    def visit(hwnd, _):
        title = ctypes.create_unicode_buffer(256)
        user.GetWindowTextW(hwnd, title, len(title))
        if user.IsWindowVisible(hwnd) and title.value.startswith(CAPTION):
            generation = title.value[len(CAPTION):]
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            handle = kernel.OpenProcess(0x1000, False, pid.value)
            if handle:
                try:
                    exe = ctypes.create_unicode_buffer(32768)
                    size = wintypes.DWORD(len(exe))
                    if (kernel.QueryFullProcessImageNameW(handle, 0, exe, ctypes.byref(size))
                            and Path(exe.value).name.casefold() == "x2.exe"
                            and re.fullmatch(r"[0-9]{17}--?[0-9]+--?[0-9]+", generation)):
                        found.append((pid.value, generation))
                finally:
                    kernel.CloseHandle(handle)
        return True

    if not user.EnumWindows(visit, 0):
        raise ctypes.WinError(ctypes.get_last_error())
    return found


class FileBridge:
    def __init__(self, pin, workspace, *, discover=host_windows):
        self.pin = pin
        self.workspace = Path(workspace)
        self.discover = discover
        self.host = None

    def get_altium_status(self):
        pid, _ = self.host
        return dict(running=True, pid=pid, selected_by="script_form", candidate_pids=[pid])

    def send(self, verb, params):
        hosts = self.discover()
        require(len(hosts) == 1, "NATIVE_HOST_REQUIRED", "Start one EdaAiAgent script form in Altium")
        host, = hosts
        require(self.host in (None, host), "VERSION_MISMATCH", "The Altium script instance changed")
        require(self.host is not None or verb.wire == "application.ping",
                "VERSION_MISMATCH", "A bridge handshake is required")
        ident = SESSION + "-" + uuid4().hex
        stamp = {k: self.pin[k] for k in ("bridge_id", "script_version", "protocol_version")}
        binding = dict(stamp, instance=host[1], id=ident)
        request = self.workspace / f"eda_ai_request_{host[1]}_{ident}.json"
        temp = request.with_suffix(".pending")
        response = self.workspace / f"eda_ai_response_{ident}.json"
        deadline = time.monotonic() + verb.timeout
        try:
            # Altium reads a BOM-less file in the Windows ANSI code page.
            with temp.open("x", encoding="utf-8-sig") as stream:
                json.dump(dict(binding, command=verb.wire, params=params), stream, ensure_ascii=False)
            os.replace(temp, request)
        except OSError as exc:
            raise EdaError("NATIVE_NOT_SENT", "Could not publish an Altium request") from exc
        finally:
            temp.unlink(missing_ok=True)
        try:
            while time.monotonic() < deadline:
                try:
                    # altium_bridge.py:1585-1592,1610-1628 at ba0a114. Opening an empty
                    # file can collide with SaveToFile's exclusive create on Windows.
                    if response.stat().st_size > 0:
                        raw = response.read_bytes()
                        try:
                            content = raw.decode("utf-8-sig")
                        except UnicodeDecodeError:
                            content = raw.decode(locale.getencoding())
                        reply = strict_loads(content)
                        if time.monotonic() < deadline:
                            break
                except (OSError, ValueError):
                    # A sharing lock or partial write can clear on a later poll.
                    pass
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    time.sleep(min(0.025, remaining))
            else:
                try:
                    request.unlink()
                    withdrawn = True
                except OSError:
                    withdrawn = False
                raise EdaError("ALTIUM_TIMEOUT", "Altium did not acknowledge before the deadline",
                               request_withdrawn=withdrawn)
            if not isinstance(reply, dict) or any(
                type(reply.get(k)) is not type(v) or reply[k] != v for k, v in binding.items()
            ):
                code = "VERSION_MISMATCH" if verb.wire == "application.ping" else "CORRUPT_RESPONSE"
                raise EdaError(code, "Altium reply identity differs from request")
            if reply.get("success") is False and isinstance(reply.get("error"), dict):
                error = reply["error"]
                details = error.get("details")
                if (not isinstance(error.get("code"), str) or not isinstance(error.get("message"), str)
                        or (details is not None and not isinstance(details, dict))):
                    raise EdaError("CORRUPT_RESPONSE", "Malformed Altium error")
                refusal = EdaError(error["code"], error["message"])
                refusal.details.update(details or {})
                raise refusal
            if reply.get("success") is not True or reply.get("error") is not None or "data" not in reply:
                raise EdaError("CORRUPT_RESPONSE", "Invalid Altium reply envelope")
            data = reply["data"]
            if verb.wire == "application.ping":
                require(isinstance(data, dict) and data.get("pong") is True
                        and all(data.get(k) == v for k, v in stamp.items())
                        and isinstance(data.get("workspace_dir"), str)
                        and os.path.normcase(os.path.normpath(data["workspace_dir"]))
                        == os.path.normcase(os.path.normpath(self.workspace)),
                        "VERSION_MISMATCH", "Altium handshake does not match this bridge")
                self.host = host
            if isinstance(data, dict):
                for key in ("next_step", "active_document_changed", "session_document"):
                    if key in reply:
                        data.setdefault(key, reply[key])
            return data
        finally:
            try:
                response.unlink(missing_ok=True)
            except OSError:
                pass

    async def exchange(self, verb, params):
        return await asyncio.to_thread(self.send, verb, params)
