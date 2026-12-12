"""Batch HTML evidence and one-to-one comparison of Altium violation markers."""

from collections import Counter
import hashlib
from html.parser import HTMLParser
import ntpath
import os
import re
import uuid

from ..errors import EdaError, require
from ..storage import digest
from ..model import RULE_KINDS
from .abi import same_path
from .journal import exclusive_lock, sync_directory

TOLERANCE = 100  # coord on each axis (0.01 mil)


def valid(condition, message):
    require(condition, "INCOMPLETE_REPORT", message)


class ReportTables(HTMLParser):
    """Keep cell text, including nested anchors. Altium nests its header tables."""

    def __init__(self):
        super().__init__()
        self.stack = []
        self.tables = []

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.stack.append([])
        elif self.stack:
            table = self.stack[-1]
            if tag == "tr":
                table.append([])
            elif tag in ("td", "th") and table:
                table[-1].append([tag, dict(attrs).get("class"), ""])

    def handle_endtag(self, tag):
        if tag == "table" and self.stack:
            self.tables.append(self.stack.pop())

    def handle_data(self, data):
        if self.stack and self.stack[-1] and self.stack[-1][-1]:
            self.stack[-1][-1][-1][2] += data


def parse_report(data):
    try:
        page = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        page = data.decode("cp1252")
    parser = ReportTables()
    parser.feed(page)
    parser.close()
    counts, sheets, filenames = {}, [], []
    labels = {"warnings:": "warnings", "rule violations:": "violations", "waived violations:": "waived"}
    for table in parser.tables:
        for row in table:
            cells = {cls: val.strip() for _, cls, val in row}
            label = cells.get("DRC_summary_header_col1", "").casefold()
            if label in labels:
                value = cells.get("DRC_summary_header_col3", "")
                valid(value.isdecimal() and labels[label] not in counts, "Malformed summary count")
                counts[labels[label]] = int(value)
            if cells.get("front_matter_column1", "").casefold() == "filename:":
                filenames.append(cells.get("front_matter_column3", ""))
        if (
            table
            and table[0]
            and table[0][0][:2] == ["th", "column1"]
            and table[0][0][2].strip().casefold() == "rule violations"
        ):
            rules = []
            for row in table[1:]:
                valid(
                    len(row) == 2 and [c[1] for c in row] == ["column1", "column2"],
                    "Unreadable rule row",
                )
                label, value = [c[2].strip() for c in row]
                valid(label and value.isdecimal(), "Malformed rule count")
                rules.append(dict(descriptor=label, violations=int(value)))
            sheets.append(rules)
    valid(not parser.stack and len(filenames) == len(sheets) == 1, "Missing or ambiguous report tables")
    rules = sheets[0]
    valid("warnings" in counts and "violations" in counts and rules, "Missing summary or rule total")
    total = rules.pop()
    valid(rules, "The batch report lists no checked rules")
    valid(
        total["descriptor"].casefold() == "total"
        and not any(r["descriptor"].casefold() == "total" for r in rules)
        and total["violations"] == counts["violations"] == sum(r["violations"] for r in rules),
        "Rule totals disagree",
    )
    stop = re.search(r"More than\s+(\d+)\s+violations detected,\s*DRC was stopped", page, re.I)
    return dict(
        board_path=filenames[0],
        counts=counts,
        checked_rules=rules,
        stopped_at_limit=bool(stop),
        violation_limit=int(stop[1]) if stop else None,
    )


def norm(s):
    return " ".join(s.casefold().split())


def rule_coverage(capture, report):
    sheet = capture["constraints"]["rules"]
    named = Counter(norm(r["native"]["descriptor"]) for r in sheet if r["enabled"])
    listed = Counter(norm(r["descriptor"]) for r in report.get("checked_rules", []))
    rows = []
    electrical = {"clearance", "width"}
    for r in sheet:
        if r["enabled"] and (
            r["kind"] in electrical or (r["mandatory"] and (not r["supported"] or r["kind"] in RULE_KINDS))
        ):
            desc = r["native"]["descriptor"]
            checked = bool(
                report["complete"]
                and desc
                and r["native"]["design_rule"].get("drc_enabled") is True
                and named[norm(desc)] == listed[norm(desc)] == 1
            )
            rows.append(dict(name=r["name"], kind=r["kind"], descriptor=desc, checked=checked))
    missing = sorted(electrical - {r["kind"] for r in rows})
    complete = report["complete"] and bool(listed) and not missing and all(r["checked"] for r in rows)
    return dict(status="COMPLETE" if complete else "INCOMPLETE", rules=rows, missing_enabled_kinds=missing)


def marker_key(v):
    valid(
        isinstance(v, dict)
        and isinstance(v.get("rule"), str)
        and v["rule"].strip()
        and isinstance(v.get("layer"), str),
        "Malformed marker rule or layer",
    )
    primitives = []
    for k in ("primitive1", "primitive2"):
        p = v.get(k)
        valid(
            isinstance(p, dict) and all(isinstance(p.get(a), str) for a in ("type", "net")),
            "Malformed marker primitive",
        )
        primitives.append((p["type"], p["net"]))
    # altium_scripts/EdaAiPCB.pas:594-667 leaves both primitive records empty for board-level markers.
    description = ""
    if any(t for t, _ in primitives):
        valid(v["layer"].strip(), "Marker has no layer")
    else:
        description = v.get("description")
        valid(isinstance(description, str) and description.strip(), "Board-level marker has no description")
    coords = [v.get(k) for k in ("x_mils", "y_mils")]
    valid(
        all(type(n) in (int, float) and abs(n) < 2**31 for n in coords),
        "Malformed marker location",
    )
    return (v["rule"], tuple(sorted(primitives)), v["layer"], description), tuple(
        round(n * 10000) for n in coords
    )


def confirm_batch_source(raw, path, workspace):
    valid(
        raw is not None
        and raw.get("mode") == "batch"
        and raw["drc_triggered"]
        and raw["drc_confirmed"]
        and raw["report_present"]
        and same_path(raw["board_path"], path)
        and same_path(raw["report_path"], ntpath.join(workspace, "eda_ai_drc_batch_report.html")),
        "Unconfirmed batch source",
    )


def confirm_report(capture, evidence):
    raw = evidence["response"]
    valid(
        same_path(evidence["board_path"], capture["board_path"]) and not evidence["stopped_at_limit"],
        "Wrong board or stopped at limit",
    )
    count = raw["violation_count"]
    valid(
        count == evidence["counts"]["violations"] and len(raw["violations"]) == min(100, count),
        "Marker and report counts disagree",
    )
    descriptors = {r["name"]: norm(r["native"]["descriptor"]) for r in capture["constraints"]["rules"]}
    visible = Counter()
    for marker in raw["violations"]:
        marker_key(marker)
        valid(marker["rule"] in descriptors, "Marker refers to an unknown rule")
        visible[descriptors[marker["rule"]]] += 1
    valid(visible <= rule_counts(evidence), "Per-rule marker counts disagree with the report")


async def batch(tx, capture):
    workspace = capture["raw_geometry"]["session"]["workspace_dir"]
    evidence = dict(backend=capture["backend"], capture_fingerprint=capture["fingerprint"], complete=False)
    try:
        valid(ntpath.isabs(workspace), "Batch workspace path is not absolute")
        lock = "drc-" + digest(ntpath.normcase(ntpath.normpath(workspace))) + ".lock"
        with exclusive_lock(tx.journal.directory.parent / lock):
            evidence["before"] = tx.files.report_metadata(workspace)
            raw = None
            try:
                raw = (await tx.adapter.run_drc()).fields
                evidence["response"] = raw
            except EdaError as exc:
                evidence["response_error"] = exc.as_dict()["error"]
            after = tx.files.report_metadata(workspace)
            evidence["after"] = after
            valid(after and after != evidence["before"], "Missing or stale batch report")
            data = tx.files.read_report(workspace)
            valid(
                len(data) == after["size"] and tx.files.report_metadata(workspace) == after,
                "Report changed during collection",
            )
            archive = tx.journal.directory / ("drc-" + uuid.uuid4().hex + ".html")
            with archive.open("xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            sync_directory(archive.parent)
            evidence.update(archive=archive.name, sha256=hashlib.sha256(data).hexdigest())
        confirm_batch_source(raw, tx.path, workspace)
        evidence.update(parse_report(data))
        confirm_report(capture, evidence)
        evidence["complete"] = True
    except (EdaError, OSError, ValueError) as exc:
        evidence["error"] = str(exc)
    evidence["coverage"] = rule_coverage(capture, evidence)
    return evidence


def rule_counts(report):
    totals = Counter()
    for row in report["checked_rules"]:
        totals[norm(row["descriptor"])] += row["violations"]
    return totals


def violation_delta(before, after):
    result = dict(status="UNKNOWN", tolerance_coord=TOLERANCE, new=[], resolved=[], preexisting=[])
    if not all(r["complete"] for r in (before, after)):
        return result
    old_count, new_count = (r["response"]["violation_count"] for r in (before, after))
    if max(old_count, new_count) > 100:
        # altium_scripts/EdaAiPCB.pas:679-689 caps embedded details only. Use complete HTML counts for
        # rules checked in both runs; an unlisted rule did not receive a baseline check.
        old_rules, new_rules = rule_counts(before), rule_counts(after)
        increases = {
            k: new_rules[k] - old_rules[k]
            for k in sorted(old_rules.keys() & new_rules.keys())
            if new_rules[k] > old_rules[k]
        }
        result.update(truncated=True, total_change=new_count - old_count, rule_count_increases=increases)
        if new_count > old_count or increases:
            result["status"] = "FAIL"
        if old_count == 0:
            result["new"] = after["response"]["violations"]
        return result
    old, new = (r["response"]["violations"] for r in (before, after))
    a, b = ([marker_key(v) for v in records] for records in (old, new))
    edges = [
        [
            j
            for j, (key, pos) in enumerate(b)
            if key == k and all(abs(x - y) <= TOLERANCE for x, y in zip(loc, pos))
        ]
        for k, loc in a
    ]
    paired = {}

    def match(i, seen):
        for j in edges[i]:
            if j not in seen:
                seen.add(j)
                if j not in paired or match(paired[j], seen):
                    paired[j] = i
                    return True
        return False

    for i in range(len(old)):
        match(i, set())
    result.update(
        new=[v for j, v in enumerate(new) if j not in paired],
        resolved=[v for i, v in enumerate(old) if i not in paired.values()],
        preexisting=[dict(before=old[i], after=new[j]) for j, i in sorted(paired.items())],
    )
    result["status"] = "FAIL" if result["new"] else "PASS"
    if result["status"] == "PASS" and (
        any(r["coverage"]["status"] != "COMPLETE" for r in (before, after))
        or any(r["counts"].get("waived", 0) for r in (before, after))
    ):
        result["status"] = "UNKNOWN"
    return result
