"""Disk evidence and verified replacement on the host that owns the PCB."""

import hashlib
import os
import shutil
import tempfile
from pathlib import Path

from ..errors import require
from .journal import existing_board_path, sync_directory


def evidence(path):
    with Path(path).open("rb") as stream:
        stat = os.fstat(stream.fileno())
        return dict(
            size=stat.st_size,
            mtime_ns=stat.st_mtime_ns,
            sha256=hashlib.file_digest(stream, "sha256").hexdigest(),
        )


def copy_bytes(source, dest):
    with Path(source).open("rb") as stream:
        shutil.copyfileobj(stream, dest)
    dest.flush()
    os.fsync(dest.fileno())


class DocumentFiles:
    canonical_path = staticmethod(existing_board_path)

    def wire_path(self, local):
        return str(local)

    def report_metadata(self, workspace):
        try:
            st = (Path(workspace) / "eda_ai_drc_batch_report.html").stat()
            return dict(mtime_ns=st.st_mtime_ns, size=st.st_size)
        except FileNotFoundError:
            return None

    def read_report(self, workspace):
        return (Path(workspace) / "eda_ai_drc_batch_report.html").read_bytes()

    def disk(self, board):
        return evidence(board)

    def checkpoint(self, path):
        # Also flush the copy written and closed by Altium before publishing PREPARED.
        with path.open("r+b") as stream:
            os.fsync(stream.fileno())
        sync_directory(path.parent)
        return evidence(path)

    def replace(self, board, checkpoint, backup, expected):
        with backup.open("xb") as dest:
            copy_bytes(board, dest)
        sync_directory(backup.parent)
        fd, temp = tempfile.mkstemp(dir=Path(board).parent)
        try:
            with os.fdopen(fd, "wb") as dest:
                copy_bytes(checkpoint, dest)
            require(
                evidence(temp)["sha256"] == expected, "CHECKPOINT_INVALID", "Checkpoint content changed"
            )
            require(
                evidence(backup)["sha256"] == evidence(board)["sha256"],
                "RESTORE_MISMATCH",
                "Saved board changed while preserving the backup",
            )
            os.replace(temp, board)
            # Flush the installed file by its final name after the rename, then
            # read back the actual bytes. checkpoint() also syncs the POSIX directory.
            require(
                self.checkpoint(Path(board))["sha256"] == expected,
                "RESTORE_MISMATCH",
                "Installed board differs from the checkpoint",
            )
        finally:
            Path(temp).unlink(missing_ok=True)
