"""Machine B's single-writer, append-only journal for one bound document."""

import contextlib
import datetime
import ntpath
import os
import socket
from pathlib import Path

from ..errors import EdaError, require
from ..storage import canonical, digest, strict_loads
from .abi import board_path


def timestamp():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


# Windows uses file-handle flushes and path readback. POSIX also flushes the directory.
WINDOWS = os.name == "nt"


def sync_directory(path):
    if WINDOWS:
        return
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def ensure_permanent_file(path):
    try:
        stream = path.open("xb")
    except FileExistsError:
        return
    with stream:
        os.fsync(stream.fileno())
    sync_directory(path.parent)
    with path.open("rb") as named:
        named.read(1)


def existing_board_path(path):
    if os.name == "nt":
        path = board_path(os.fspath(path))
    try:
        resolved = os.path.realpath(path, strict=True)
    except OSError as exc:
        raise EdaError(
            "BOARD_PATH_UNAVAILABLE", "Cannot resolve the existing board", path=str(path)
        ) from exc
    require(
        os.path.isfile(resolved), "BOARD_PATH_UNAVAILABLE", "Expected an existing board file", path=resolved
    )
    return board_path(resolved) if os.name == "nt" else resolved


def make_directory(path):
    if not path.is_dir():
        make_directory(path.parent)
        path.mkdir(mode=0o700, exist_ok=True)
        sync_directory(path.parent)


class JournalIO:
    def sync_file(self, fd, event):
        os.fsync(fd)

    def append(self, path, event):
        data = canonical(event) + b"\n"
        # O_APPEND without O_CREAT: loss of the permanent pathname must stop dispatch.
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | getattr(os, "O_BINARY", 0))
        with os.fdopen(fd, "ab") as stream:
            stream.write(data)
            stream.flush()
            self.sync_file(stream.fileno(), event)
        sync_directory(path.parent)


@contextlib.contextmanager
def exclusive_lock(lock_path):
    # Never unlink this inode: an opener racing unlink could acquire a different lock.
    ensure_permanent_file(lock_path)
    with lock_path.open("r+b") as stream:
        try:
            if os.name == "nt":
                import msvcrt

                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise EdaError("DOCUMENT_BUSY", "Another executor holds the document lock") from exc
        yield


class DocumentJournal:
    def __init__(self, root, path, io=None, *, resolve=existing_board_path):
        require(
            Path(root).is_absolute(), "INVALID_STATE_DIR", "Configure an absolute Machine B state directory"
        )
        self.board_path = resolve(path)
        key = ntpath.normcase(ntpath.normpath(self.board_path))
        self.document = {"board_path": key, "board_id": key}  # normalize_capture's board identity
        self.directory = Path(root).resolve() / digest(self.document)
        make_directory(self.directory)
        self.path = self.directory / "events.jsonl"
        self.io = io or JournalIO()

    @contextlib.contextmanager
    def locked(self):
        with exclusive_lock(self.directory / "writer.lock"):
            self.io_failed = False
            self.events = []
            ensure_permanent_file(self.path)
            with self.path.open("rb") as journal:
                for line in journal:
                    try:
                        event = strict_loads(line)
                        require(
                            line.endswith(b"\n")
                            and event["document"] == self.document
                            and event["sequence"] == len(self.events) + 1
                            and event.get("phase"),
                            "JOURNAL_DAMAGED",
                            "Invalid document journal record",
                        )
                    except (ValueError, KeyError, TypeError) as exc:
                        raise EdaError("JOURNAL_DAMAGED", "Unreadable document journal record") from exc
                    self.events.append(event)
            yield

    def record(self, phase, **data):
        event = dict(
            document=self.document, sequence=len(self.events) + 1, time=timestamp(), phase=phase, **data
        )
        if self.io_failed:
            raise RuntimeError("Journal requires inspection after a write failure")
        try:
            self.io.append(self.path, event)
        except OSError as exc:
            self.io_failed = True
            raise RuntimeError("Failed to persist native journal record") from exc
        self.events.append(event)

    @contextlib.contextmanager
    def lease(self, break_lease, reason):
        holder = next((e for e in reversed(self.events) if e["phase"].startswith("LEASE_")), None)
        previous_session = None
        if holder and holder["phase"] == "LEASE_ACQUIRED":
            require(
                break_lease is True and isinstance(reason, str) and reason.strip(),
                "STALE_LEASE",
                "Previous holder did not release its lease; inspect it before breaking it",
                holder=holder,
            )
            previous_session = next(
                (
                    e["session"]
                    for e in reversed(self.events)
                    if e["sequence"] > holder["sequence"] and e["phase"] == "CLAIM_REQUEST"
                ),
                None,
            )
            self.record("LEASE_BROKEN", holder=holder["holder"], reason=reason)
        self.record(
            "LEASE_ACQUIRED", holder=dict(pid=os.getpid(), host=socket.gethostname(), time=timestamp())
        )
        try:
            yield previous_session
        except Exception:
            pending_claim = next(
                (
                    e["phase"]
                    for e in reversed(self.events)
                    if e["phase"] in ("CLAIM_REQUEST", "RELEASED", "LEASE_ACQUIRED")
                ),
                None,
            )
            if not self.io_failed and pending_claim != "CLAIM_REQUEST":
                self.record("LEASE_RELEASED")
            raise
        else:
            self.record("LEASE_RELEASED")

    def operations(self):
        operations = {}
        for event in self.events:
            if "operation_id" in event:
                operations.setdefault(event["operation_id"], []).append(event)
        return operations
