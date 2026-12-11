"""Machine-B in-process entry point. Every write uses a newly verified capture."""

import asyncio
import re
from copy import deepcopy

from ..errors import EdaError, require
from ..geometry import connected_pad_pairs, connectivity_delta
from ..native import capture
from ..storage import digest
from .native_edits import check_session, check_target, compile_patch
from .native_policy import project
from .native_readback import proven, verify_step


async def dispatch(adapter, step):
    args = step["arguments"]
    if step["verb"] == "rows.delete_rows":
        return await adapter.delete_rows(step["kind"], args["where"])
    if step["verb"] == "rows.write_rows":
        return await adapter.write_rows(step["kind"], args["rows"])
    if step["verb"] == "pcb.place_vias":
        return await adapter.place_vias(args["rows"])
    create = adapter.create_tracks if step["kind"] == "track" else adapter.create_arcs
    return await create(args["rows"])


def acknowledged(step, fields):
    verb, count = step["verb"], len(step["targets"])
    if verb == "rows.delete_rows":
        return fields["matched"] == fields["removed"] == count and fields["left"] == 0
    if fields["failed"] != 0:
        return False
    if verb == "pcb.place_vias":
        return fields["placed"] == count and not (fields["unknown_nets"] or fields["unknown_layers"])
    if fields["rows"] != count:
        return False
    if verb == "rows.create_rows":
        return (
            fields["created"] == count
            and len(fields["ids"]) == count
            and all(isinstance(a, str) and re.fullmatch(r"-?[0-9]+", a) for a in fields["ids"])
            and len(set(fields["ids"])) == count
        )
    expected = {r["id"] for r in step["arguments"]["rows"]}
    results = fields["results"]
    return (
        fields["written"] == count
        and len(results) == count
        and all(isinstance(r, dict) and r.get("ok") is True and isinstance(r.get("id"), str) for r in results)
        and {r["id"] for r in results} == expected
    )


def patch_objects(patch, baseline):
    original = {x["id"]: x for k in ("tracks", "arcs", "vias") for x in baseline["board"][k]}
    desired = {x["id"]: x for k in ("tracks", "arcs", "vias") for x in patch["add_" + k]}
    desired.update({u["id"]: {**original[u["id"]], **u["new"]} for u in patch["updates"]})
    return original, desired


def verify_delta(patch, baseline, final):
    delta = connectivity_delta(
        *(connected_pad_pairs(project(c["board"], patch["task"])) for c in (baseline, final))
    )
    expected = {
        k: sorted(sorted(pair) for pair in v) for k, v in patch["expected_connectivity_delta"].items()
    }
    proven(delta == expected, "Physical connectivity delta differs", observed=delta)
    return delta


async def _execute_patch(adapter, patch, baseline, journal, *, on_verified=None, inspection=None):
    """Accept a patch and its evidence, never a caller-supplied dispatch plan."""
    # Freeze input across awaits. The caller can retain both Python objects.
    patch, baseline = deepcopy(patch), deepcopy(baseline)
    try:
        plan = compile_patch(patch, baseline, await adapter.session_info(refresh=True), inspection=inspection)
    except EdaError as exc:
        journal.record(
            dict(
                operation_id=patch.get("operation_id") if isinstance(patch, dict) else None,
                phase="OUTCOME",
                result=exc.as_dict(),
            )
        )
        raise
    session = baseline["raw_geometry"]["session"]
    task = patch["task"]
    original, desired = patch_objects(patch, baseline)
    mutations = {x["id"]: x for x in patch["updates"] + patch["deletions"]}
    result = dict(
        ok=False,
        backend=plan["backend"],
        operation_id=plan["operation_id"],
        steps=[],
        native_drc="NOT_RUN",
        status="IN_DOUBT",
    )

    def record(phase, **data):
        journal.record(dict(operation_id=plan["operation_id"], phase=phase, **data))

    async def read():
        try:
            check_session(await adapter.session_info(refresh=True), session)
            return await capture(adapter)
        except EdaError:
            raise
        except Exception as exc:
            raise EdaError(
                "CAPTURE_INCOMPLETE", "Native observation failed", cause=type(exc).__name__
            ) from exc

    latest = baseline
    before_dispatch = None
    try:
        for index, step in enumerate(plan["steps"]):
            fresh = await read()
            before_dispatch = fresh
            remaining = {ident for s in plan["steps"][index:] for ident in s["targets"]}
            for ident in sorted(remaining & mutations.keys()):
                m = mutations[ident]
                check_target(m["kind"], fresh["board"], m, task["net"], original[ident]["native"]["address"])
            require(
                fresh["rule_fingerprint"] == latest["rule_fingerprint"],
                "STALE_CONSTRAINTS",
                "Rules changed",
            )
            require(
                digest(fresh["board"]) == digest(latest["board"]),
                "STALE_SNAPSHOT",
                "Board changed before dispatch",
            )
            record("PREPARED", index=index, step=step, before=fresh, before_fingerprint=fresh["fingerprint"])
            record("SENT", index=index)
            entry = dict(index=index, verb=step["verb"], targets=step["targets"])
            result["steps"].append(entry)
            reply = await dispatch(adapter, step)
            record("ACK", index=index, reply=reply.raw)
            entry["native_result"] = reply.raw
            require(reply.backend == plan["backend"], "IN_DOUBT", "Write acknowledgement backend changed")
            require(acknowledged(step, reply.fields), "NATIVE_PARTIAL", "Native step count or result differs")
            latest = await read()
            entry["addresses"] = verify_step(fresh, latest, step, desired, reply.raw)
            if on_verified:
                on_verified(entry, latest)
        # Re-read the final state, including every verified prefix, before issuing the outcome.
        final = await read()
        proven(digest(final["board"]) == digest(latest["board"]), "Final board differs from verified steps")
        delta = verify_delta(patch, baseline, final)
        result.update(
            ok=True,
            status="READBACK_VERIFIED",
            after_fingerprint=final["fingerprint"],
            connectivity_delta=delta,
        )
    except EdaError as exc:
        result["error"] = exc.as_dict()["error"]
        try:
            final = await read()
            result["after_fingerprint"] = final["fingerprint"]
            unchanged_from = baseline if result["steps"] else before_dispatch
            if (
                exc.code != "IN_DOUBT"
                and unchanged_from
                and digest(final["board"]) == digest(unchanged_from["board"])
            ):
                result["status"] = "REJECTED"
        except EdaError as read_error:
            result["readback_error"] = read_error.as_dict()["error"]
    record("OUTCOME", result=result)
    return result


class MachineBExecutor:
    """Operator-local interface. The host binds one board and one persistent state root."""

    def __init__(self, adapter, state_dir, *, journal_io=None):
        from .transaction import Transactions

        self.transactions = Transactions(adapter, state_dir, journal_io)

    @property
    def board_path(self):
        return self.transactions.path

    def native_patch(self, patch, capture, *, durable=False, **lease):
        require(type(durable) is bool, "INVALID_SCHEMA", "Expected boolean durability")
        if durable:
            lease["durable"] = True
        require(isinstance(patch, dict), "INVALID_SCHEMA", "Expected a patch object")
        return asyncio.run(
            self.transactions.run("patch", patch.get("operation_id"), patch=patch, baseline=capture, **lease)
        )

    def _recover(self, action, operation_id, **arguments):
        outcome = asyncio.run(self.transactions.run(action, operation_id, **arguments))
        if outcome.get("classification") in ("RESTORED", "RESOLVED", "NOT_APPLIED"):
            return {**outcome, "ok": True}
        return outcome

    def native_reconcile(self, operation_id, **lease):
        return self._recover("reconcile", operation_id, **lease)

    def native_restore(self, operation_id, ack_board, *, production_override=False, **lease):
        return self._recover(
            "restore",
            operation_id,
            ack_board=ack_board,
            production_override=production_override,
            **lease,
        )

    def native_resolve(self, operation_id, ack_board, reason, **lease):
        return self._recover("resolve", operation_id, ack_board=ack_board, reason=reason, **lease)

    def native_save(self, operation_id, ack_board, **lease):
        return asyncio.run(self.transactions.run("save", operation_id, ack_board=ack_board, **lease))

    def native_reopen(self, operation_id, ack_board, **lease):
        return asyncio.run(self.transactions.run("reopen", operation_id, ack_board=ack_board, **lease))

    def native_drc(self, operation_id, ack_board, **lease):
        return asyncio.run(self.transactions.run("drc", operation_id, ack_board=ack_board, **lease))

    def native_verify(self, operation_id, patch_operation_id, ack_board, **lease):
        return asyncio.run(
            self.transactions.run(
                "verify",
                operation_id,
                patch_operation_id=patch_operation_id,
                ack_board=ack_board,
                **lease,
            )
        )
