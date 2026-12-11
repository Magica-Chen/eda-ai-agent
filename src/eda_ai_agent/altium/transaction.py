"""Durable native transactions on one operator-bound board."""

import contextlib
from copy import deepcopy
import re
import uuid

from ..contracts import Lifecycle, validate_receipt
from ..errors import EdaError, require
from ..model import GROUPS
from ..native import capture
from ..storage import digest, exclusive
from . import verification as verify
from .abi import same_path
from .journal import DocumentJournal, sync_directory
from .native_edits import check_session, compile_patch, geometry_fields
from .native_executor import acknowledged, _execute_patch, patch_objects, verify_delta
from .native_readback import verify_step


def last(events, phase):
    return next((e for e in reversed(events) if e["phase"] == phase), None)


def blocked(events):
    return events[-1]["phase"] != "OUTCOME" or (
        events[-1]["result"]["status"] == "IN_DOUBT"
        and events[-1]["result"].get("classification") != "RESOLVED"
    )


def differences(before, after):
    def objects(board):
        return {(kind, obj["id"]): obj for kind in GROUPS for obj in board[kind]}

    old, new = (objects(c["board"]) for c in (before, after))
    return dict(
        objects=[
            dict(kind=kind, id=ident, before=old.get((kind, ident)), after=new.get((kind, ident)))
            for kind, ident in sorted(old.keys() | new.keys())
            if old.get((kind, ident)) != new.get((kind, ident))
        ],
        board_fields=[
            k for k in before["board"] if k not in GROUPS and before["board"][k] != after["board"].get(k)
        ],
        rules_changed=before["rule_fingerprint"] != after["rule_fingerprint"],
    )


def observed_targets(patch, steps, base, live):
    original, desired = patch_objects(patch, base)
    seen = []
    for step in steps:
        kind = step["kind"]
        objects = live["board"][kind + "s"]
        for target in step["targets"]:
            if step["verb"] == "rows.delete_rows":
                old = original[target]
                matches = all(
                    o["id"] != target and o["native"].get("address") != old["native"]["address"]
                    for o in objects
                )
            else:
                matches = (
                    sum(all(o[k] == desired[target][k] for k in geometry_fields(kind)) for o in objects) == 1
                )
            if matches:
                seen.append(target)
    return seen


class PatchLog:
    """A05's per-step proof. The transaction manager publishes the final receipt."""

    def __init__(self, journal):
        self.journal = journal

    def record(self, event):
        phase = event["phase"]
        if phase != "OUTCOME":
            self.journal.record(
                "STEP_PREPARED" if phase == "PREPARED" else phase,
                **{k: v for k, v in event.items() if k != "phase"},
            )


class Transactions:
    def __init__(self, adapter, state_dir, io=None):
        self.files = adapter.document_files
        self.journal = DocumentJournal(state_dir, adapter.board_path, io, resolve=self.files.canonical_path)
        self.adapter = adapter._at_resolved_path(self.journal.board_path)
        self.path = self.adapter.board_path

    async def observe(self):
        session = await self.adapter.session_info(refresh=True)
        check_session(session, session)
        return await capture(self.adapter)

    @contextlib.asynccontextmanager
    async def claim(self, stale_session, recovery):
        instance = await self.adapter.session_info(refresh=True)
        check_session(instance, instance)
        owners = (await self.adapter.owners()).fields
        session = owners["session"]
        require(session, "INVALID_NATIVE_RESPONSE", "Upstream omitted the current owner session")
        previous = ""
        for owner in owners["documents"]:
            require(
                isinstance(owner, dict)
                and isinstance(owner.get("document"), str)
                and isinstance(owner.get("session"), str)
                and type(owner.get("held")) is bool,
                "INVALID_NATIVE_RESPONSE",
                "Malformed upstream owner record",
            )
            if same_path(owner["document"], self.path):
                previous = owner["session"]
                require(
                    not owner["held"] or previous in (session, stale_session),
                    "DOCUMENT_BUSY",
                    "Another upstream session holds the board",
                    owner=owner,
                )
        self.journal.record("CLAIM_REQUEST", session=session, previous=previous)
        acquire = self.adapter.claim_for_restore if recovery else self.adapter.claim
        claim = (await acquire()).fields

        async def release():
            self.journal.record("RELEASE_REQUEST", session=session)
            reply = (await self.adapter.release_bound_path()).fields
            require(
                reply["session"] == session and any(same_path(p, self.path) for p in reply["released"]),
                "LEASE_RELEASE_FAILED",
                "Upstream release was not confirmed",
            )
            self.journal.record("RELEASED", session=session)

        try:
            require(
                claim["session"] == session and claim["previous_owner"] == previous,
                "DOCUMENT_BUSY",
                "Upstream owner changed during claim",
            )
            yield
        except Exception:
            if not self.journal.io_failed:
                await release()
            raise
        else:
            await release()

    @contextlib.contextmanager
    def locked(self, *, writing_patch):
        workspace = self.journal.directory.parent
        lock = exclusive(workspace) if writing_patch and (workspace / "state.json").is_file() else contextlib.nullcontext()
        with lock, self.journal.locked():
            yield

    async def run(self, action, operation_id, **args):
        require(not (args.keys() & {"inspection", "expected_capture"}), "INVALID_SCHEMA", "Internal job context")
        with self.locked(writing_patch=action == "patch"):
            return await self._run_locked(action, operation_id, **args)

    async def _run_locked(self, action, operation_id, *, inspection=None, expected_capture=None,
                          break_lease=False, reason=None, **args):
        require(
            isinstance(operation_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", operation_id),
            "INVALID_SCHEMA",
            "Invalid operation ID",
        )
        if action == "verify":
            patch_id = args.get("patch_operation_id")
            require(
                isinstance(patch_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,80}", patch_id),
                "INVALID_SCHEMA",
                "Invalid patch operation ID",
            )
        recovery = action in ("restore", "resolve", "reconcile")
        if action in ("restore", "resolve", "save", "reopen", "drc", "verify"):
            require(
                args.get("ack_board") == self.path,
                "BOARD_ACK_REQUIRED",
                "Acknowledge the exact bound board path",
            )
        if action == "restore":
            require(
                self.path.lower().endswith("_eda_ai_test.pcbdoc") or args.get("production_override") is True,
                "TEST_BOARD_REQUIRED",
                "Restoring this board requires the production override",
            )
        if action == "resolve" or break_lease:
            require(
                isinstance(reason, str) and reason.strip(),
                "REASON_REQUIRED",
                "A recorded reason is required",
            )

        args = deepcopy(args)
        payload = digest(dict(action=action, **args))
        j = self.journal
        operations = j.operations()
        events = operations.get(operation_id, [])
        if events:
            require(
                events[0]["backend"] == self.adapter.backend,
                "BACKEND_MISMATCH",
                "Recorded checkpoint and bound adapter have different provenance",
            )
        if events and not recovery:
            require(
                events[0]["payload"] == payload,
                "IDEMPOTENCY_CONFLICT",
                "ID bound to another request",
            )
        if recovery:
            require(events, "OPERATION_NOT_FOUND", "Operation is absent from the bound document journal")
        if events and events[-1]["phase"] == "OUTCOME":
            outcome = events[-1]["result"]
            if (
                not recovery
                or (action == "reconcile" and not blocked(events))
                or (
                    action in ("resolve", "restore")
                    and outcome.get("classification")
                    == {"resolve": "RESOLVED", "restore": "RESTORED"}[action]
                )
            ):
                return {**outcome, "receipt": {**outcome["receipt"], "replayed": True}}
        for ident, stream in operations.items():
            if blocked(stream) and not (recovery and ident == operation_id):
                raise EdaError(
                    "DOCUMENT_IN_DOUBT",
                    "Recover the outstanding document operation",
                    operation_id=ident,
                )
        if action == "restore":
            require(last(events, "PREPARED"), "NO_CHECKPOINT", "Operation has no verified checkpoint")
            require(
                not any(
                    stream[0]["sequence"] > events[0]["sequence"]
                    and stream[0]["action"] not in ("drc", "verify")
                    for stream in operations.values()
                ),
                "STALE_CHECKPOINT",
                "A newer document operation exists",
            )
        if action == "resolve":
            require(blocked(events), "ALREADY_SETTLED", "Operation already has a definitive outcome")
        workspace = j.directory.parent
        if inspection is None and action == "patch" and (workspace / "state.json").is_file():
            from ..service import Service
            service = Service(workspace)
            state = service._state()
            if state.get("plans") and state["board"]["board_id"] == j.document["board_id"]:
                inspection = service._inspection_options(state, args["patch"])
        with j.lease(break_lease, reason) as stale_session:
            if action == "resolve":
                j.record("RESOLVE", operation_id=operation_id, reason=reason, board=self.path)
                return self.finish(events, "IN_DOUBT", classification="RESOLVED", reason=reason)
            async with self.claim(stale_session, recovery):
                if action == "reconcile":
                    return await self.reconcile(events)
                if action == "restore":
                    return await self.restore(events, args["production_override"])
                return await self.start(action, operation_id, payload, args, inspection, expected_capture)

    def finish(self, events, status, *, result=None, **fields):
        first = events[0]
        status = Lifecycle(status).value
        output = dict(
            ok=status in ("READBACK_VERIFIED", "SAVED", "REOPEN_VERIFIED"),
            backend=first["backend"],
            native_drc="NOT_RUN",
            steps=[],
            operation_id=first["operation_id"],
            status=status,
        )
        output.update(result or {})
        output.update(fields)
        if first["action"] == "patch":
            output["durable_requested"] = first.get("durable", False)
        receipt = dict(
            schema="eda-ai-agent.receipt.v1",
            backend="contract_fake" if first["backend"] == "contract_fake" else "native",
            status=status,
            operation_id=first["operation_id"],
            payload_fingerprint=first["payload"],
            replayed=False,
            ok=output["ok"],
        )
        prepared = last(events, "PREPARED")
        if prepared:
            receipt.update(
                before_fingerprint=prepared["before_fingerprint"], checkpoint_id=prepared["checkpoint"]
            )
        if "after_fingerprint" in output:
            receipt["after_fingerprint"] = output["after_fingerprint"]
        if first["action"] == "patch" and "checks" not in output and "classification" in output:
            cap = {"fingerprint": output.get("after_fingerprint", first["baseline"]["fingerprint"])}
            state = "PASS" if output["classification"] == "APPLIED" else "UNKNOWN"
            output["checks"] = verify.report(cap, {}, native_write=state, native_readback=state)
        if "checks" in output:
            receipt["checks"] = output.pop("checks")
        output["release_acceptance"] = "BLOCKED" if first["backend"] == "contract_fake" else "INCOMPLETE"
        output["receipt"] = validate_receipt(receipt)
        self.journal.record("OUTCOME", operation_id=first["operation_id"], result=output)
        return output

    async def checkpoint(self, live, plan, record):
        j = self.journal
        edited = (await self.adapter.edited_documents()).raw
        folder = j.directory / ("checkpoint-" + uuid.uuid4().hex)
        folder.mkdir(mode=0o700)  # A prior checkpoint can never be overwritten.
        sync_directory(j.directory)
        dest = folder / "baseline.PcbDoc"
        wire = self.files.wire_path(dest)
        require(not dest.exists(), "CHECKPOINT_FAILED", "Checkpoint path already exists")
        record("CHECKPOINT_REQUEST", destination=str(dest), edited=edited)
        copy = (await self.adapter.save_copy_as(wire)).fields
        require(
            copy["written"] and not copy["target_existed"] and dest.is_file(),
            "CHECKPOINT_FAILED",
            "Could not confirm a fresh checkpoint",
            reply=copy,
        )
        disk = self.files.checkpoint(dest)
        fresh = await self.observe()
        require(
            disk["size"] > 0 and digest(fresh["board"]) == digest(live["board"]),
            "CHECKPOINT_FAILED",
            "Checkpoint is empty or the live board changed",
        )
        check_session(live["raw_geometry"]["session"], fresh["raw_geometry"]["session"])
        record(
            "PREPARED",
            checkpoint=dest.relative_to(j.directory).as_posix(),
            checkpoint_disk=disk,
            before_fingerprint=live["fingerprint"],
            edited=edited,
            plan=plan,
            disk_before=self.files.disk(self.path),
        )

    async def save_verified(self, prior, record, prefix=""):
        record(prefix + "SENT", stage="save")
        reply = (await self.adapter.save()).fields
        record(prefix + "ACK", stage="save", reply=reply)
        disk = self.files.disk(self.path)
        require(
            reply["saved"] and disk["size"] > 0 and disk != prior,
            "SAVE_UNCONFIRMED",
            "Save or disk change unconfirmed",
            reply=reply,
            disk=disk,
        )
        return disk

    async def reopen_capture(self, record, prefix=""):
        await self.adapter.reopen(save=False, before_step=lambda step: record(prefix + "SENT", stage=step))
        return await self.observe()

    async def diagnostic(self, action, args, live, record):
        if action == "drc":
            post, _ = await verify.observe_checks(self, live)
            checks = verify.absolute_checks(post["drc"])
            ok = all(v == "PASS" for v in checks.values())
            return dict(
                ok=ok,
                status="NATIVE_CHECKED" if ok else "REJECTED",
                native_drc=checks["native_drc"],
                verification=post,
                checks=verify.report(live, post["drc"], **checks),
            )
        events = self.journal.operations().get(args["patch_operation_id"], [])
        require(
            events and events[0]["action"] == "patch" and events[0]["backend"] == live["backend"],
            "OPERATION_NOT_FOUND",
            "No matching patch on the bound board",
        )
        before, readback = last(events, "BASELINE_CHECKS"), last(events, "READBACK_VERIFIED")
        require(
            before and readback and not last(events, "RESTORE"),
            "VERIFICATION_BASELINE_REQUIRED",
            "Patch requires a verified baseline and readback",
        )
        first, plan = events[0], last(events, "PREPARED")["plan"]
        result = await verify.verify_patch(
            self,
            first["baseline"],
            before["evidence"],
            first["patch"],
            plan,
            readback["result"],
            readback["board_digest"],
            record,
            False,
            reopened=last(events, "REOPEN_VERIFIED"),
            diagnostic=True,
        )
        result["verification"]["patch_operation_id"] = args["patch_operation_id"]
        return result

    async def start(self, action, ident, payload, args, inspection=None, expected_capture=None):
        j = self.journal
        live = await self.observe()
        if expected_capture is not None:
            check_session(live["raw_geometry"]["session"], expected_capture["raw_geometry"]["session"])
            require(live["rule_fingerprint"] == expected_capture["rule_fingerprint"], "STALE_CONSTRAINTS", "Job rules changed")
            require(digest(live["board"]) == digest(expected_capture["board"]), "STALE_SNAPSHOT", "Job board changed")
        baseline = args.get("baseline", live)
        patch = args.get("patch")
        j.record(
            "REQUEST",
            operation_id=ident,
            action=action,
            payload=payload,
            backend=live["backend"],
            baseline=live,
            patch=patch,
            durable=args.get("durable", False),
        )

        def record(phase, **fields):
            j.record(phase, operation_id=ident, **fields)

        try:
            plan = None
            if action == "patch":
                plan = compile_patch(patch, baseline, live["raw_geometry"]["session"], inspection=inspection)
                require(
                    digest(baseline["board"]) == digest(live["board"]),
                    "STALE_SNAPSHOT",
                    "Board changed before checkpoint",
                )
            if action in ("drc", "verify"):
                result = await self.diagnostic(action, args, live, record)
                return self.finish(j.operations()[ident], result["status"], result=result)
            await self.checkpoint(live, plan, record)
            if action == "patch":
                before, _ = await verify.observe_checks(self, live, patch)
                baseline_checks = verify.absolute_checks(before["drc"])
                if baseline_checks["native_drc"] == "FAIL":
                    baseline_checks["native_drc"] = "NOT_RUN"  # A regression needs a post-edit observation.
                record(
                    "BASELINE_CHECKS",
                    evidence=before,
                    checks=verify.report(live, before["drc"], **baseline_checks),
                )
                require(before["stable"], "STALE_SNAPSHOT", "Board changed during baseline checks")
                verified_digest = None

                def verified(entry, cap):
                    nonlocal verified_digest
                    verified_digest = digest(cap["board"])
                    record(
                        "STEP_VERIFIED",
                        index=entry["index"],
                        entry=entry,
                        board_digest=verified_digest,
                        checks=verify.report(
                            cap,
                            {},
                            native_write="PASS",
                            native_readback="PASS",
                            protected_geometry="PASS",
                        ),
                    )

                result = await _execute_patch(
                    self.adapter, patch, baseline, PatchLog(j), on_verified=verified, inspection=inspection
                )
                if result["ok"]:
                    record("READBACK_VERIFIED", result=result, board_digest=verified_digest)
                    result = {
                        **result,
                        **await verify.verify_patch(
                            self,
                            live,
                            before,
                            patch,
                            plan,
                            result,
                            verified_digest,
                            record,
                            args.get("durable", False),
                        ),
                    }
                else:
                    result["verification"] = dict(baseline=before)
                    state = "UNKNOWN" if result["status"] == "IN_DOUBT" else "FAIL"
                    checks = dict(native_write=state, native_readback=state)
                    error = result.get("error", {})
                    if error.get("code") == "READBACK_MISMATCH":
                        checks["native_readback"] = "FAIL"
                    details = error.get("details", {})
                    if "protected_geometry" in details:
                        result["verification"]["protected_geometry"] = details["protected_geometry"]
                        checks["protected_geometry"] = details["protected_geometry"]["status"]
                    result["checks"] = verify.report(
                        {"fingerprint": details.get("fingerprint", live["fingerprint"])}, {}, **checks
                    )
            elif action == "save":
                prepared = last(j.operations()[ident], "PREPARED")
                disk = await self.save_verified(prepared["disk_before"], record)
                result = dict(ok=True, status="SAVED", disk=disk)
            else:
                observed = await self.reopen_capture(record)
                require(
                    observed["fingerprint"] == live["fingerprint"],
                    "REOPEN_MISMATCH",
                    "Reopened board differs",
                )
                result = dict(
                    ok=True,
                    status="REOPEN_VERIFIED",
                    after_fingerprint=observed["fingerprint"],
                    capture=observed,
                )
        except (EdaError, OSError) as exc:
            events = j.operations()[ident]
            err = exc if isinstance(exc, EdaError) else EdaError("NATIVE_IO_ERROR", str(exc))
            sent = last(events, "SENT")
            # App_CloseDocument returns MODIFIED before calling Client.CloseDocument.
            close_refused = (
                action == "reopen"
                and sent
                and sent.get("stage") == "close"
                and err.details.get("upstream_code") == "MODIFIED"
            )
            uncertain = (sent or err.code == "IN_DOUBT") and not close_refused
            result = dict(
                ok=False,
                status="IN_DOUBT" if uncertain else "REJECTED",
                error=err.as_dict()["error"],
            )
        if action in ("patch", "drc", "verify") and "checks" not in result:
            result["checks"] = verify.report(
                live,
                {},
                **({"native_drc": "UNKNOWN"} if action == "drc" else {"native_readback": "UNKNOWN"}),
            )
        return self.finish(j.operations()[ident], result["status"], result=result)

    async def reconcile(self, events):
        ident = events[0]["operation_id"]
        self.journal.record("RECONCILE", operation_id=ident)
        first, prepared = events[0], last(events, "PREPARED")
        base = first["baseline"]
        live = None
        try:
            if last(events, "DURABLE_SENT") and not last(events, "RESTORE"):
                saved, reopened = last(events, "SAVED"), last(events, "REOPEN_VERIFIED")
                if reopened and saved:
                    try:
                        live = await self.observe()
                        check_session(
                            live["raw_geometry"]["session"],
                            reopened["capture"]["raw_geometry"]["session"],
                        )
                        if (
                            digest(live["board"]) == digest(reopened["capture"]["board"])
                            and self.files.disk(self.path) == saved["disk"]
                        ):
                            readback = last(events, "READBACK_VERIFIED")["result"]
                            return self.finish(
                                events,
                                "ACCEPTED",
                                result={
                                    **readback,
                                    "ok": True,
                                    "status": "ACCEPTED",
                                    "native_drc": "PASS",
                                    "checks": reopened["checks"],
                                    "verification": reopened["verification"],
                                },
                            )
                    except (EdaError, OSError):
                        pass  # The verified save still supplies a definitive outcome below.
                if saved:
                    checked = last(events, "CHECK_REPORT")["checks"]
                    checks = deepcopy(checked)
                    for c in checks["checks"]:
                        if c["name"] == "save_reload":
                            c["status"] = "FAIL"
                    checks["status"] = "FAIL"
                    return self.finish(
                        events,
                        "SAVED",
                        ok=False,
                        native_drc="PASS",
                        checks=checks,
                        disk=last(events, "SAVED")["disk"],
                        error={"message": "Save confirmed; interrupted before verified durability"},
                    )
                raise EdaError("SAVE_UNCONFIRMED", "Patch readback cannot establish a durable save")
            live = await self.observe()
            fp = live["fingerprint"]
            if last(events, "RESTORE"):
                raise EdaError("RESTORE_INCOMPLETE", "Complete an explicit verified restore")
            check_session(base["raw_geometry"]["session"], live["raw_geometry"]["session"])
            if (
                fp == base["fingerprint"]
                and digest(live["board"]) == digest(base["board"])
                and (not last(events, "SENT") or first["action"] == "patch")
            ):
                return self.finish(events, "REJECTED", classification="NOT_APPLIED", after_fingerprint=fp)
            if first["action"] != "patch":
                raise EdaError("PERSISTENCE_UNCONFIRMED", "Geometry alone cannot prove disk save or reopen")
            require(last(events, "SENT"), "UNKNOWN", "The live board changed before native dispatch")
            steps = prepared["plan"]["steps"]
            sent = last(events, "SENT")
            require(sent["index"] == len(steps) - 1, "PARTIAL", "Final patch step was never sent")
            before = last(events, "STEP_PREPARED")["before"]
            check_session(before["raw_geometry"]["session"], live["raw_geometry"]["session"])
            ack = last(events, "ACK")
            raw = ack["reply"] if ack and ack["index"] == sent["index"] else None
            require(
                raw is None or acknowledged(steps[-1], raw),
                "PARTIAL",
                "Last acknowledgement reported a partial write",
            )
            _, desired = patch_objects(first["patch"], base)
            addresses = verify_step(before, live, steps[-1], desired, raw)
            delta = verify_delta(first["patch"], base, live)
            self.journal.record("APPLIED", operation_id=ident, after_fingerprint=fp, addresses=addresses)
            prefix = [
                e["entry"] for e in events if e["phase"] == "STEP_VERIFIED" and e["index"] < sent["index"]
            ]
            if len(prefix) == sent["index"] and last(events, "BASELINE_CHECKS"):
                final_step = dict(
                    index=sent["index"],
                    verb=steps[-1]["verb"],
                    targets=steps[-1]["targets"],
                    addresses=addresses,
                )
                self.journal.record(
                    "READBACK_VERIFIED",
                    operation_id=ident,
                    board_digest=digest(live["board"]),
                    result={"steps": [*prefix, final_step], "after_fingerprint": fp},
                )
            return self.finish(
                events,
                "READBACK_VERIFIED",
                classification="APPLIED",
                connectivity_delta=delta,
                after_fingerprint=fp,
            )
        except (EdaError, OSError) as exc:
            fields = dict(classification="UNKNOWN", restore_available=bool(prepared))
            if live is not None:
                diff = differences(base, live)
                fields.update(diff=diff, after_fingerprint=live["fingerprint"])
                if (
                    prepared
                    and first["action"] == "patch"
                    and last(events, "SENT")
                    and not last(events, "RESTORE")
                ):
                    seen = observed_targets(first["patch"], prepared["plan"]["steps"], base, live)
                    diff["matching_targets"] = seen
                    if seen:
                        fields["classification"] = "PARTIAL"
            fields["error"] = exc.as_dict()["error"] if isinstance(exc, EdaError) else {"message": str(exc)}
            return self.finish(events, "IN_DOUBT", **fields)

    async def restore(self, events, override):
        j = self.journal
        first, prep = events[0], last(events, "PREPARED")
        ident = first["operation_id"]
        checkpoint = j.directory / prep["checkpoint"]
        backup = j.directory / (uuid.uuid4().hex + ".pre-restore")

        def sent(stage):
            j.record("SENT", operation_id=ident, stage=stage)

        j.record(
            "RESTORE",
            operation_id=ident,
            checkpoint=prep["checkpoint"],
            backup=backup.name,
            board=self.path,
            production_override=override,
        )
        try:
            disk = self.files.checkpoint(checkpoint)
            require(
                disk["size"] > 0 and disk["sha256"] == prep["checkpoint_disk"]["sha256"],
                "CHECKPOINT_INVALID",
                "Checkpoint content changed",
            )
            await self.adapter.close_for_restore(sent)
            old_disk = self.files.disk(self.path)
            sent("replace")
            self.files.replace(self.path, checkpoint, backup, disk["sha256"])
            require(
                self.files.disk(self.path)["sha256"] == disk["sha256"]
                and self.files.checkpoint(backup)["sha256"] == old_disk["sha256"],
                "RESTORE_MISMATCH",
                "Disk replacement or preserved backup differs",
            )
            await self.adapter.open_closed(before_step=sent)
            live = await self.observe()
            require(
                live["fingerprint"] == prep["before_fingerprint"],
                "RESTORE_MISMATCH",
                "Reopened checkpoint differs from baseline",
                observed=live["fingerprint"],
            )
            return self.finish(
                events,
                "REJECTED",
                classification="RESTORED",
                backup=backup.name,
                after_fingerprint=live["fingerprint"],
            )
        except (EdaError, OSError) as exc:
            err = exc.as_dict()["error"] if isinstance(exc, EdaError) else {"message": str(exc)}
            return self.finish(
                events, "IN_DOUBT", classification="UNKNOWN", restore_available=True, error=err
            )
