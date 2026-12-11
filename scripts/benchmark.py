"""Compare deterministic solvers on the same synthetic inputs, including execution faults."""

# ruff: noqa: E402 -- this source-checkout script adds src before importing the package.
import argparse
import asyncio
from collections import Counter
from copy import deepcopy
import json
import math
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from eda_ai_agent.altium.faults import FaultPlan
from eda_ai_agent.altium.native_executor import MachineBExecutor
from eda_ai_agent.altium.qualification_fixtures import fixture_adapter, fixture_patch, track
from eda_ai_agent.contracts import convert_length
from eda_ai_agent.errors import EdaError
from eda_ai_agent.native import capture
from eda_ai_agent.routing import propose
from eda_ai_agent.service import inspect_patch
from eda_ai_agent.storage import atomic_json, digest, read_json

SUITE = read_json(ROOT / "fixtures/adversarial.json")
METRICS = (
    "protected_geometry",
    "supported_constraints",
    "target_connectivity",
    "existing_connectivity",
    "save_reload",
    "wire_length",
    "vias",
    "edit_churn",
    "expansions",
)
BOARD = r"C:\Fixtures\benchmark_eda_ai_test.PcbDoc"


def design(case):
    docs = {key: read_json(ROOT / SUITE[key]) for key in ("board", "task")}
    for path, value in case.get("changes", {}).items():
        node = docs
        parts = path.split(".")
        for field in parts[:-1]:
            node = node[int(field) if isinstance(node, list) else field]
        key = parts[-1]
        node[int(key) if isinstance(node, list) else key] = deepcopy(value)
    return docs["board"], docs["task"]


def patch_metrics(row, patch):
    row.update(
        expansions=patch["evidence"]["expansions"],
        units=patch["units"]["name"],
        wire_length=sum(math.dist(t["a"], t["b"]) for t in patch["add_tracks"]),
        vias=len(patch["add_vias"]),
        edit_churn=sum(len(patch[k]) for k in ("add_tracks", "add_arcs", "add_vias", "deletions", "updates")),
    )
    return digest(patch)


def run_native(case, algo, root, row):
    name = case["id"]
    scenario = {"layer-name-unit": "B02", "partial-batch": "partial"}.get(name, name)
    peer, adapter = fixture_adapter(scenario, BOARD)
    cap = asyncio.run(capture(adapter))
    patch = fixture_patch(scenario, cap, algo, **SUITE["budgets"])
    identity = patch_metrics(row, patch)
    verb = "rows.create_rows"
    faults = {
        "wrong-document": ("application.get_active_document", "wrong_document"),
        "modal-dialog": (verb, "modal"),
        "timeout": (verb, "timeout_before_consume"),
        "lost-response": (verb, "lost_response"),
        "partial-batch": (verb, "partial"),
    }
    plan = FaultPlan(
        wire=[faults[name]] if name in faults else [],
        checkpoint_full=name == "checkpoint-full",
        fsync_at="SENT" if name == "journal-fsync" else None,
    )
    plan.attach(peer)
    host = MachineBExecutor(adapter, root, journal_io=plan)
    if name == "layer-name-unit":
        layer = next(layer for layer in cap["board"]["layers"] if layer["id"] == "TopLayer")
        distance = convert_length(50000, cap["board"]["units"], {"name": "um"})
        if layer["name"] != "Signal face" or distance["value"] != 127:
            raise EdaError("MAPPING_MISMATCH", "Layer name or exact coordinate conversion differs")
    if name == "stale-snapshot":
        patch["base_fingerprint"] = "0" * 64
    if name == "human-edit":
        from eda_ai_agent.altium.native_edits import compile_patch

        compile_patch(patch, cap)
        plan.after["PREPARED"] = lambda: track(peer, [150000, 520000], [300000, 520000], net="GND")
    if name == "lock-race":
        with host.transactions.journal.locked():
            host.native_patch(patch, cap)
    try:
        result = host.native_patch(patch, cap)
    except RuntimeError as exc:
        if name != "journal-fsync" or not isinstance(exc.__cause__, OSError):
            raise
        result = dict(status="IN_DOUBT", error={"code": "JOURNAL_IO_FAILURE"})
    row["observed_track_count"] = len(peer.rows["track"])
    if result["status"] != "ACCEPTED":
        code = result.get("error", {}).get("code", result["status"])
        row.update(outcome="in-doubt" if result["status"] == "IN_DOUBT" else "refused", code=code)
    else:
        checks = {r["name"]: r["status"] for r in result["receipt"]["checks"]["checks"]}
        row.update(
            protected_geometry=checks["protected_geometry"],
            supported_constraints=checks["required_rule_coverage"],
            target_connectivity=checks["target_connectivity"],
            existing_connectivity=checks["target_connectivity"],
        )
    return identity


def run_case(case, algorithm, directory):
    row = dict(
        case=case["id"],
        algorithm=algorithm,
        outcome="solved",
        code=None,
        units=None,
        **dict.fromkeys(METRICS[:5], "NOT_RUN"),
        **dict.fromkeys(METRICS[5:]),
    )
    identity = None
    try:
        if case["procedure"] == "native":
            identity = run_native(case, algorithm, directory, row)
        else:
            board, task = design(case)
            tasks = [task]
            if "next_task" in case:
                tasks.append(dict(task, **case["next_task"]))
            limits = dict(SUITE["budgets"])
            identity = []
            row["connections_completed"] = 0
            for request in tasks:
                patch = propose(board, request, algorithm, **limits)
                if case["procedure"] == "overlap":
                    patch["add_tracks"].append(dict(patch["add_tracks"][0], id="overlap"))
                metrics = {}
                identity.append(patch_metrics(metrics, patch))
                for field in ("wire_length", "vias", "edit_churn", "expansions"):
                    row[field] = (row[field] or 0) + metrics[field]
                row["units"] = metrics["units"]
                board, _ = inspect_patch(board, patch)
                row["connections_completed"] += 1
                limits["max_expansions"] -= metrics["expansions"]
                row.update(dict.fromkeys(METRICS[:4], "PASS"))
    except EdaError as err:
        row.update(outcome="unsupported" if err.code.startswith("UNSUPPORTED_") else "refused", code=err.code)
        if "expanded" in err.details:
            row["expansions"] = (row["expansions"] or 0) + err.details["expanded"]
        if row.get("connections_completed", 0):
            row["target_connectivity"] = "FAIL"
    row["determinism_hash"] = digest([identity, row])
    return row


def benchmark():
    rows = []
    with TemporaryDirectory() as tmp:
        for case in SUITE["cases"]:
            for algorithm in ("astar", "dijkstra"):
                rows.append(run_case(case, algorithm, Path(tmp) / case["id"] / algorithm))
    counts = {
        alg: dict(Counter(row["outcome"] for row in rows if row["algorithm"] == alg))
        for alg in ("astar", "dijkstra")
    }
    return dict(backend="contract_fake", budgets=SUITE["budgets"], counts=counts, rows=rows)


def markdown(report):
    fields = ("case", "algorithm", "outcome", "code", *METRICS, "units", "determinism_hash")
    lines = ["# Synthetic routing benchmark", "", "Solver budgets: " + json.dumps(report["budgets"]), ""]
    for algo, counts in report["counts"].items():
        lines.append(
            f"- {algo}: "
            + ", ".join(
                f"{counts.get(label, 0)} {label}"
                for label in ("solved", "unsupported", "refused", "in-doubt")
            )
        )
    lines.extend(["", "| " + " | ".join(fields) + " |", "|" + "---|" * len(fields)])
    for row in report["rows"]:
        lines.append("| " + " | ".join(str(row[k]) if row[k] is not None else "—" for k in fields) + " |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--json-out", type=Path, default=Path("benchmark.json"))
    parser.add_argument("--markdown-out", type=Path, default=Path("benchmark.md"))
    args = parser.parse_args()
    results = benchmark()
    atomic_json(args.json_out, results)
    args.markdown_out.write_text(markdown(results), encoding="utf-8")
