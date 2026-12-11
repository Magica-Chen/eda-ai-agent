"""Convert one complete native read into a reproducible, loss-aware routing snapshot."""

from collections import Counter
from copy import deepcopy
import ntpath

from ..errors import EdaError, require
from ..model import GROUPS, validate_board
from ..storage import digest
from .abi import ABI, FIELDS, SECTIONS, same_path
from .adapter import parse
from .bridge import PIN
from .native_geometry import add_copper, add_pads, add_text, issue, loop
from .native_rules import UNITS, complete, consistent, counted, domain_fields, normalize_rules


def checked_payload(payload, backend, *, paged=False):
    complete(
        isinstance(payload, dict)
        and not any(payload.get(k) for k in ("truncated", "capped", "has_more", "omitted", "failed"))
        and (paged or not payload.get("more")),
        "Incomplete native section",
        section=payload.get("section") if isinstance(payload, dict) else None,
    )
    consistent(payload.get("backend", backend) == backend, "Native capture mixes backend evidence")


def pages(records, key, backend, *, section=None, kind=None):
    complete(isinstance(records, list) and records, "Missing native pages", section=section or kind)
    result = []
    for i, p in enumerate(records):
        checked_payload(p, backend, paged=True)
        complete(
            p["units"] == "coord"
            and type(p["count"]) is int
            and p["count"] == len(p[key])
            and type(p["offset"]) is int
            and p["offset"] == len(result)
            and p["more"] is (i < len(records) - 1)
            and (not p["more"] or p["count"] > 0),
            "Unfinished or discontinuous native pagination",
            section=section or kind,
        )
        if kind:
            projection = parse(ABI["rows.read_rows"], {"kind": kind, "offset": len(result)}, p)
            result.extend(projection["rows"])
        else:
            complete(
                p["section"] == section and p["coord_per_mil"] == 10000,
                "Wrong layout page units or section",
            )
            result.extend(p[key])
    return result


def normalize_capture(raw):
    try:
        return _normalize(raw)
    except EdaError as exc:
        if exc.code not in ("INVALID_SCHEMA", "INVALID_SPAN", "INVALID_NATIVE_RESPONSE"):
            raise
        raise EdaError("CAPTURE_INCOMPLETE", exc.message, **exc.details) from exc
    except (KeyError, TypeError, ValueError, IndexError, AttributeError) as exc:
        raise EdaError("CAPTURE_INCOMPLETE", f"Malformed native field: {exc}") from exc


def layer_evidence(raw):
    # PCB.pas:7135-7177,8714-8755,8858-8869. Only handler fields
    # describe the stack. Dispatch and bridge notes remain in raw_geometry.
    source = raw["layer_info"]
    info = domain_fields(
        source, "board_path library signal_layer_count electrical_layer_count plane_layer_count"
    )
    fields = "id token layer name plane used"
    info["electrical_layers"] = [domain_fields(r, fields) for r in source["electrical_layers"]]
    info["names"] = [domain_fields(r, fields + " asked unknown matches") for r in source["names"]]
    stack = domain_fields(raw["stackup"], "board_name layer_count")
    stack["layers"] = [
        domain_fields(
            r,
            "name order layer_id copper_thickness_mils dielectric_type dielectric_height_mils dielectric_constant",
        )
        for r in raw["stackup"]["layers"]
    ]
    return info, stack


def _normalize(raw):
    session = raw["session"]
    backend, path = session["backend"], session["board_path"]
    complete(
        backend in ("contract_fake", "pinned_upstream") and session["commit"] == PIN["commit"],
        "Unknown native capture provenance",
    )
    # Raw bridge diagnostics may vary between reads without changing the board stamp.
    stamps = []
    for stamp in (raw["stamp_before"], raw["stamp_after"]):
        checked_payload(stamp, backend)
        require(same_path(stamp["file"], path), "WRONG_DOCUMENT", "Stamp names another board")
        stamps.append(parse(ABI["pcb.get_layout_model"], {"section": "stamp"}, stamp))
    consistent(stamps[0] == stamps[1], "Native capture stamps differ")
    sections = {}
    for s in SECTIONS.keys() - {"stamp"}:
        entries = raw["sections"][s]
        if s in ("copper", "pads"):
            sections[s] = pages(entries, s, backend, section=s)
        else:
            complete(len(entries) == 1, "Missing or extra layout section", section=s)
            p = entries[0]
            checked_payload(p, backend)
            complete(
                p["section"] == s and p["units"] == "coord" and p["coord_per_mil"] == 10000,
                "Invalid layout section",
                section=s,
            )
            sections[s] = p
    source = sections["board"]
    for probe in (
        "layer_info",
        "stackup",
        "drill_pairs",
        "differential_pairs",
        "design_rules",
        "room_rules",
        "diff_pair_rules",
    ):
        checked_payload(raw[probe], backend)
    for p in raw["rule_properties"].values():
        checked_payload(p, backend)
    require(
        all(
            same_path(observed, path)
            for observed in (
                source["file"],
                raw["layer_info"]["board_path"],
                raw["design_rules"]["board_path"],
            )
        )
        and ntpath.basename(path).casefold() == ntpath.basename(raw["stackup"]["board_name"]).casefold()
        and raw["layer_info"]["library"] is False,
        "WRONG_DOCUMENT",
        "Board evidence does not identify the bound PCB",
    )
    physical = counted(raw["stackup"], "layers", "layer_count")
    layers = sorted(
        ({k: r[k] for k in ("id", "name", "order", "kind")} for r in source["layers"]),
        key=lambda r: r["order"],
    )
    complete(layers and layers[0]["kind"] == "signal", "Missing top signal layer")
    electrical = raw["layer_info"]["electrical_layers"]
    complete(
        len(electrical) < 1024
        and len(electrical) == raw["layer_info"].get("electrical_layer_count", len(electrical)),
        "Capped or incomplete electrical layer enumeration",
    )
    physical = sorted(physical, key=lambda l: l["order"])
    consistent(
        len(physical) == len(layers) == len(electrical)
        and [p["name"] for p in physical] == [l["name"] for l in layers]
        and [(l["id"], l["kind"] == "plane") for l in layers]
        == [(e["layer"], e["plane"]) for p in physical for e in electrical if e["id"] == p["layer_id"]],
        "Layer enumerations disagree",
    )
    complete(physical[0]["layer_id"] == 1, "Top-layer width cannot be attributed to the stack")
    rows = {k: pages(raw["rows"][k], "rows", backend, kind=k) for k in FIELDS}
    constraints = normalize_rules(raw, sections["rules"], sections["classes"], layers[0]["id"])
    coverage = dict(
        unknown=[],
        unsupported=[],
        identity=[],
        limitations=[
            "A manual copper drag can leave the native stamp unchanged. Recheck the full fingerprint before editing.",
            "Native pad shape labels may default to round in the pinned reader.",
            "Via lock state and per-kind keepout restrictions are unavailable in these reads.",
        ],
    )
    copper = list(sections["copper"])
    # Retain fingerprints of source-only shape and mask details, including rejected primitives.
    row_evidence = sorted(
        digest([kind, {k: v for k, v in row.items() if k not in ("id", "selected")}])
        for kind, records in rows.items()
        for row in records
    )
    text_rows = rows.pop("text")
    layer_info, stackup = layer_evidence(raw)
    setup = dict(
        row_records=row_evidence,
        layers=sorted(source["layers"], key=lambda l: l["order"]),
        mech_layers=source["mech_layers"],
        components=sorted(sections["components"]["components"], key=digest),
        layer_info=layer_info,
        stackup=stackup,
        pad_records=sorted(map(digest, sections["pads"])),
        copper_records=sorted(map(digest, copper)),
        split_planes=sorted(source["split_planes"], key=digest),
    )
    board = dict(
        schema="eda-ai-agent.board.v2",
        board_id=ntpath.normcase(ntpath.normpath(path)),
        revision=0,
        units=UNITS,
        y_axis="up",
        origin=source["origin"],
        backend=backend,
        native_setup=setup,
        layers=layers,
        outline=dict(vertices=loop(source["outline"]), cutouts=[]),
        protected_nets=[],
        constraints=constraints,
        coverage=coverage,
        **{g: [] for g in GROUPS},
    )
    counts = raw["stamp_before"]["counts"]
    observed = Counter(o["k"] for o in copper)
    expected = (
        [observed[k] for k in ("track", "arc", "via")]
        + [len(sections["pads"])]
        + [observed[k] for k in ("region", "fill", "polygon")]
        + [len(setup["components"])]
    )
    setup["primitive_counts"] = counts
    if counts:
        complete(
            len(counts) == 9 and all(type(c) is int and c >= 0 for c in counts) and counts[:8] == expected,
            "Primitive counts do not reconcile with the layout pages",
            stamp_counts=counts,
            observed=expected,
        )
        complete(
            len(text_rows) == counts[8],
            "Native text rows differ from primitive count",
            expected=counts[8],
            observed=len(text_rows),
        )
    else:
        issue(board, "unknown", "primitive-counter", "board", "Native primitive counts unavailable")
    if any(len(p) == 7 for p in source["outline"]):
        issue(
            board,
            "unsupported",
            "board_outline",
            "outline",
            "Native arc interval retained; traversal direction unresolved",
        )
    for split in source["split_planes"]:
        if not split["regions"]:
            issue(board, "unknown", "split-" + digest(split), "split_plane", "Missing split-plane boundary")
        for shape in split["regions"]:
            copper.append(
                dict(
                    k="region",
                    layer=split["layer"],
                    net=split["net"],
                    comp="",
                    pour="",
                    pour_net="",
                    keepout=False,
                    in_polygon=False,
                    split_plane=True,
                    cutout=False,
                    copper=True,
                    kind=0,
                    **shape,
                )
            )
    text_ids = [row["id"] for row in text_rows]
    complete(
        all(text_ids) and len(set(text_ids)) == len(text_ids), "Missing or duplicate native text address"
    )
    add_text(board, text_rows)
    add_pads(board, sections["pads"])
    add_copper(board, copper, rows)
    if any(l["kind"] == "plane" for l in layers) and any(
        p["layer"] == "MultiLayer" for p in sections["pads"]
    ):
        coverage["limitations"].append(
            "Multilayer pad stacks describe signal-layer copper. Plane reliefs are unknown."
        )
    for category in ("unknown", "unsupported", "identity"):
        coverage[category].sort(key=lambda x: (x["id"], x["reason"]))
    validate_board(board)
    stable = deepcopy(board)
    for group in GROUPS:
        for obj in stable[group]:
            obj["native"].pop("address", None)
    fingerprint = digest(stable)
    return dict(
        board=board,
        constraints=constraints,
        coverage=coverage,
        backend=backend,
        board_path=path,
        units="coord",
        native_drc="NOT_RUN",
        source_commit=session["commit"],
        raw_geometry=raw,
        raw_capture_digest=digest(raw),
        fingerprint=fingerprint,
        geometry_fingerprint=fingerprint,
        rule_fingerprint=digest(constraints),
    )
