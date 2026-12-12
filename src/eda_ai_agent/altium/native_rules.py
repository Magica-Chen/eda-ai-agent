"""Join the independent, pinned rule readers by name. Lengths come from typed coord fields."""

from fractions import Fraction
from itertools import combinations_with_replacement

from ..errors import require
from ..model import board_outline_descriptor
from ..storage import digest

UNITS = {"name": "altium_coord", "per_mil": 10000}
CLEARANCE_KINDS = ("Track", "Arc", "SMDPad", "THPad", "Via", "Fill", "Poly", "Region", "Text")


def complete(ok, message, **details):
    require(ok, "CAPTURE_INCOMPLETE", message, **details)


def consistent(ok, message, **details):
    require(ok, "CAPTURE_INCONSISTENT", message, **details)


def named(records):
    complete(isinstance(records, list), "Expected a native record list")
    result = {}
    for record in records:
        name = record["name"]
        complete(
            isinstance(name, str) and name.strip() and name not in result,
            "Missing or duplicate native record name",
            name=name,
        )
        result[name] = record
    return result


def counted(payload, field, count="count"):
    rows = payload[field]
    complete(
        isinstance(rows, list) and type(payload[count]) is int and len(rows) == payload[count],
        "Native count differs from returned records",
        field=field,
    )
    return rows


def uniform_cells(cells, gap):
    expected = {f"{a}-{b}" for a, b in combinations_with_replacement(CLEARANCE_KINDS, 2)}
    return (
        isinstance(cells, dict)
        and cells.keys() == expected
        and all(type(v) in (int, float) and Fraction(str(v)) * 10000 == gap for v in cells.values())
    )


def domain_fields(record, fields):
    return {k: record[k] for k in fields.split() if k in record}


# altium_scripts/EdaAiPCB.pas:145-165 and 1403-1437. Bridge envelope notes are audit-only.
RULE_HEADER = "name rule_kind descriptor enabled priority scope_1 scope_2 comment"


def normalize_rules(raw, section, classes, top):
    sheet = named(section["rules"])
    design = named(counted(raw["design_rules"], "rules"))
    props = raw["rule_properties"]
    typed = named(section["typed"])
    rooms = named(section["rooms"])
    room_details = named(counted(raw["room_rules"], "room_rules"))
    pair_rules = named(counted(raw["diff_pair_rules"], "diff_pair_rules"))
    consistent(
        sheet.keys() == design.keys() == props.keys()
        and rooms.keys() == room_details.keys()
        and (typed.keys() | rooms.keys() | pair_rules.keys()) <= sheet.keys(),
        "Native rule enumerations disagree",
    )
    pairs = named(counted(raw["differential_pairs"], "pairs"))
    members = named(classes["diff_pairs"])
    consistent(pairs.keys() == members.keys(), "Differential-pair enumeration differs")
    for name, pair in pairs.items():
        consistent(
            (pair["positive_net"], pair["negative_net"])
            == (members[name]["positive"], members[name]["negative"]),
            "Pair member nets differ",
            pair=name,
        )
    result = []
    for name in sorted(sheet):
        header = sheet[name]
        detail = domain_fields(
            props[name], RULE_HEADER + " gap_mm object_clearances clearance_to_exposed_copper settings"
        )
        layout_keys = {
            "name": "name",
            "rule_kind": "kind",
            "descriptor": "descriptor",
            "priority": "priority",
            "enabled": "enabled",
            "scope_1": "scope1",
            "scope_2": "scope2",
        }
        for record in (design[name], detail, room_details.get(name, {}), pair_rules.get(name, {})):
            consistent(
                all(record[k] == header[h] for k, h in layout_keys.items() if k in record),
                "Rule readers disagree",
                rule=name,
            )
        complete(
            layout_keys.keys() <= design[name].keys() and type(header["kind"]) is int,
            "Missing native rule identity or precedence",
            rule=name,
        )
        t = {k: v for k, v in typed.get(name, {}).items() if k != "name"}
        complete(
            all(type(v) is int for v in t.values()), "Typed native length must be integer coord", rule=name
        )
        desc = header["descriptor"].lower()
        evidence = {
            "ordinal": header["kind"],
            "descriptor": header["descriptor"],
            "typed": t,
            "design_rule": domain_fields(design[name], RULE_HEADER + " from_schematic drc_enabled gap_mm"),
            "properties": detail,
        }
        kind, values, supported = "unresolved_native_rule", {}, False
        if board_outline_descriptor(desc):
            kind = "edge_clearance"
            values = {"clearance": t["gap"]} if "gap" in t else {}
            evidence["per_object_clearance"] = "unknown"
        elif desc.startswith("hole to hole clearance"):
            # layout/rules.py:39 identifies the rule by descriptor. altium_scripts/EdaAiPCB.pas:3380-3392
            # uses the ordinal to read a typed TCoord gap for several rule classes.
            kind, values, supported = (
                "hole_clearance",
                ({"clearance": t["gap"]} if "gap" in t else {}),
                "gap" in t,
            )
        elif name in rooms:
            kind = "room"
            evidence.update(room=rooms[name], room_rule=room_details[name])
        elif name in pair_rules:
            kind = "differential_pair"
            evidence["pair_rule"] = pair_rules[name]
        elif desc.startswith("width constraint") and {"min", "max", "preferred"} <= t.keys():
            kind, values, supported = "width", t, True
            evidence.update(known_width_layers=[top], other_layer_width="unknown")
        elif desc.startswith("clearance constraint") and "gap" in t:
            kind, values = "clearance", {"clearance": t["gap"]}
            supported = uniform_cells(detail.get("object_clearances"), t["gap"])
        else:
            for prefix, tag in (
                ("routing via", "unresolved_via_style"),
                ("routing layers", "unresolved_routing_layers"),
                ("length", "length"),
                ("matched length", "matched_length"),
                ("impedance", "impedance"),
            ):
                if desc.startswith(prefix):
                    kind = tag
                    break
            values = t
        result.append(
            dict(
                name=name,
                scope1=header["scope1"],
                scope2=header["scope2"],
                priority=header["priority"],
                enabled=header["enabled"],
                mandatory=True,
                origin="native_rule",
                source_revision=digest([raw["session"]["commit"], evidence]),
                kind=kind,
                values=values,
                native=evidence,
                supported=supported
                and all(header[k].strip().casefold() == "all" for k in ("scope1", "scope2")),
            )
        )
    # The kernel still enforces containment when the enumerated sheet has no edge rule.
    evidence = dict(
        backend=raw["session"]["backend"],
        boundary_only=not any(r["enabled"] and r["kind"] == "edge_clearance" for r in result),
        classes={k: sorted(classes[k], key=lambda v: v["name"]) for k in ("net_classes", "diff_pairs")},
        pairs=[pairs[k] for k in sorted(pairs)],
        drill_pairs=counted(raw["drill_pairs"], "pairs"),
    )
    return dict(schema="eda-ai-agent.constraints.v1", units=UNITS, rules=result, native_evidence=evidence)
