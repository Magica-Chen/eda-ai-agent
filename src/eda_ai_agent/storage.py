from __future__ import annotations
import contextlib
import hashlib
import json
import os
import tempfile
from pathlib import Path
from .errors import EdaError, require


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def digest(value) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def read_json(path: str | Path):
    def bad_number(value):
        raise ValueError(f"Non-finite JSON number: {value}")
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"), parse_constant=bad_number)
    except (ValueError, OSError) as exc:
        raise EdaError("INVALID_FILE", str(exc), path=str(path)) from exc


def atomic_json(path: str | Path, value) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = canonical(value)
    fd, name = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
        if os.name == "posix":
            directory_fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def contained(root: Path, relative: str) -> Path:
    candidate = (root / relative).resolve()
    require(candidate.is_relative_to(root.resolve()), "PATH_ESCAPE", "Path leaves workspace")
    return candidate


@contextlib.contextmanager
def exclusive(root: Path):
    """Single-writer lease. Never steal a stale lock automatically."""
    root.mkdir(parents=True, exist_ok=True)
    lock = root / ".write-lock"
    try:
        lock.mkdir()
    except FileExistsError as exc:
        raise EdaError("BUSY_OR_RECOVERY_REQUIRED",
                       "Workspace locked. Inspect the owning process before manual recovery.") from exc
    try:
        (lock / "pid").write_text(str(os.getpid()), encoding="ascii")
        yield
    finally:
        (lock / "pid").unlink(missing_ok=True)
        lock.rmdir()
