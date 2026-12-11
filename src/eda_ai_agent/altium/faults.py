"""One-shot fault injection for contract-fake wire, checkpoint and journal operations."""

import errno

from .journal import JournalIO


class InjectedCrash(BaseException):
    """Process loss after a durable record. Bypasses normal exception cleanup."""


class FaultPlan(JournalIO):
    def __init__(self, *, wire=(), crash_after=None, fsync_at=None, checkpoint_full=False, after=None):
        self.wire = list(wire)
        self.crash_after = crash_after
        self.fsync_at = fsync_at
        self.checkpoint_full = checkpoint_full
        self.after = dict(after or {})

    def attach(self, peer):
        for verb, fault in self.wire:
            peer.fail_next(verb, fault)
        peer.document_files.fault_plan = self

    def checkpoint_write(self):
        if self.checkpoint_full:
            self.checkpoint_full = False
            raise OSError(errno.ENOSPC, "Synthetic checkpoint volume is full")

    def sync_file(self, fd, event):
        if event["phase"] == self.fsync_at:
            self.fsync_at = None
            raise OSError(errno.EIO, "Synthetic journal sync failure")
        super().sync_file(fd, event)

    def append(self, path, event):
        phase = event["phase"]
        super().append(path, event)
        if self.crash_after in (phase, event["sequence"]):
            self.crash_after = None
            raise InjectedCrash(phase)
        hook = self.after.pop(phase, None)
        if hook:
            hook()
