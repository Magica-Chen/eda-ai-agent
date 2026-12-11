"""Render coverage for all implemented registry commands and their advertised capabilities."""

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from eda_ai_agent.capabilities import COMMANDS  # noqa: E402

# These are pytest selectors, including parameter ids for shared contract tests.
SUCCESS = {
    "capabilities": "contracts::capabilities_deferred_and_readable_without_workspace",
    "init": "qualification::fixture_command_lifecycle",
    "upgrade": "qualification::fixture_command_lifecycle",
    "snapshot": "qualification::fixture_command_lifecycle",
    "decision": "service::decision_is_public_summary",
    "route.propose": "qualification::registered_search_algorithms",
    "plan.create": "planning::budget_prim_persistence_and_untrusted_status",
    "plan.status": "planning::budget_prim_persistence_and_untrusted_status",
    "plan.next": "planning::budget_prim_persistence_and_untrusted_status",
    "plan.reserve": "planning::reservations_at_search_preview_apply_and_expiry",
    "plan.release": "planning::authorized_reservation_exception_is_local_and_expires",
    "plan.authorize": "planning::bounded_repair_restores_neighbour_and_cycles_stop",
    "plan.record": "planning::native_plan_requires_journaled_a10_evidence",
    "route.repair_propose": "planning::bounded_repair_restores_neighbour_and_cycles_stop",
    "route.preview": "qualification::fixture_command_lifecycle",
    "route.apply": "service::apply_verify_and_idempotency",
    "verify": "service::apply_verify_and_idempotency",
    "checkpoint.create": "service::restore_stale",
    "checkpoint.restore": "service::checkpoint_restore_does_not_repeat_old_operation",
    "history": "service::decision_is_public_summary",
    "bundle.native_export": "jobs::bound_plan_exchange_and_exact_replay",
    "bundle.evidence_import": "jobs::bound_plan_exchange_and_exact_replay",
    "bundle.evidence_replay": "qualification::qualification_cli_and_portable_replay",
    "bundle.export": "service::replay_bundle",
    "bundle.run": "service::replay_bundle",
    "native.session": "altium_adapter::frontend_reads_through_adapter",
    "native.capture": "native_normalization::capture_init_route",
    "native.preview": "N/A — retired waypoint probe always returns NATIVE_PROBE_DEPRECATED.",
    "native.drc": "native_verification::operator_commands_produce_source_bound_fake_evidence",
    "native.verify": "native_verification::operator_commands_produce_source_bound_fake_evidence",
    "edit.native_compile": "native_edits::addition_and_offline_plan",
    "edit.native_patch": "native_verification::apply_archives_checks_and_replays_without_another_check",
    "native.reconcile": "native_recovery::consumed_write_without_ack_globally_blocks_then_reconciles",
    "native.restore": "native_recovery::partial_replacement_preserves_unsaved_checkpoint_and_restores",
    "native.resolve": "native_recovery::restore_mismatch_and_explicit_operator_resolution",
    "native.save": "native_recovery::disk_save_reopen_recaptures_new_identities",
    "native.reopen": "native_recovery::disk_save_reopen_recaptures_new_identities",
}
FAULT = {
    "route.propose": "planning::interrupted_search_preserves_attempt_charge",
    "bundle.run": "qualification::fixture_replay_lock",
    "bundle.evidence_import": "qualification::evidence_import_lock",
    "bundle.evidence_replay": "qualification::missing_replay_export",
    "native.capture": "qualification::native_probe_fault[native.capture]",
    "native.session": "qualification::native_probe_fault[native.session]",
    "native.drc": "native_verification::lost_drc_reply_archives_report_without_trusting_it",
    "native.verify": "native_verification::verify_journaled_scope_rejects_drift_and_preserves_restore",
    "native.reopen": "native_recovery::dirty_reopen_refusal_leaves_board_available_for_explicit_save",
    "native.save": "native_recovery::unchanged_disk_after_save_is_uncertain",
    "native.restore": "native_recovery::crash_in_restore_never_unblocks_and_can_resume",
    "native.resolve": "qualification::recovery_writer_contention[resolve]",
    "native.reconcile": "qualification::recovery_writer_contention[reconcile]",
    "edit.native_compile": "native_edits::compile_rejects_forged_capture_or_changed_session",
    "edit.native_patch": "native_recovery::crash_after_each_patch_transition[SENT-NOT_APPLIED]",
}
REFUSAL = {
    "route.propose": "routing::unsupported_signal_intent_refused",
    "route.repair_propose": "planning::repair_scope_and_durable_attempts",
    "route.apply": "service::collision_rejection_is_nonmutating",
    "route.preview": "qualification::fixture_command_lifecycle",
    "native.preview": "interfaces::configured_native_preview_checks_document_before_opening_port",
    "bundle.evidence_import": "jobs::import_round_two_regressions",
    "bundle.evidence_replay": "qualification::tampered_qualification_refused",
    "edit.native_compile": "native_edits::refuse_existing_target",
    "checkpoint.restore": "service::restore_stale",
    "init": "service::no_workspace_overwrite",
}


def selectors(c):
    refusal = REFUSAL.get(c.name, f"qualification::command_refusal[{c.name}]")
    fault = FAULT.get(c.name)
    if not fault:
        if c.effect == "fixture_write" or c.name in ("bundle.export", "bundle.native_export"):
            fault = f"qualification::workspace_writer_contention[{c.name}]"
        elif c.read_only:
            fault = "N/A — read-only operation has no durable transition to recover."
        else:
            raise ValueError(f"Missing interruption coverage for {c.name}")

    def expand(node):
        if node.startswith("N/A — "):
            return node
        module, function = node.split("::")
        return f"tests/test_{module}.py::test_{function}"

    return [expand(node) for node in (SUCCESS[c.name], refusal, fault)]


# Named feature aliases share the indicated command's tested implementation.
FEATURES = {
    "snapshot": ("snapshot",),
    "decision": ("decision_log",),
    "route.propose": ("local_astar", "local_dijkstra"),
    "route.preview": ("patch_preview",),
    "route.apply": ("patch_apply",),
    "verify": ("verify_subset",),
    "checkpoint.create": ("checkpoint",),
    "checkpoint.restore": ("restore",),
    "bundle.run": ("replay_bundle",),
    "edit.native_patch": ("native_patch_transaction",),
}


def matrix():
    commands = [c for c in COMMANDS if c.state in ("implemented", "partial")]
    if SUCCESS.keys() != {c.name for c in commands}:
        raise ValueError("Coverage and implemented registry differ")
    if FEATURES != {c.name: c.features for c in commands if c.features}:
        raise ValueError("Named capabilities have changed; review their test coverage")
    return {c.name: (c.features, selectors(c)) for c in commands}


def render():
    lines = [
        "# Command and capability coverage",
        "",
        "Generated by `python scripts/test_matrix.py`. "
        "The selectors run from the repository root. Native execution uses the contract fake.",
        "",
        "| Command and capabilities | Success | Refusal | Interruption or fault |",
        "|---|---|---|---|",
    ]
    for name, (features, cells) in matrix().items():
        label = ", ".join(f"`{s}`" for s in (name, *features))
        lines.append(
            "| " + " | ".join([label, *[s if s.startswith("N/A") else f"`{s}`" for s in cells]]) + " |"
        )
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    (ROOT / "docs/TEST_MATRIX.md").write_text(render(), encoding="utf-8")
