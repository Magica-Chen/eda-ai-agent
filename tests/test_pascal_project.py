"""Check the flat DelphiScript project against a pinned, offline symbol inventory."""

from configparser import ConfigParser
import json
from pathlib import Path
import re
import shutil

import pytest

from eda_ai_agent.altium.abi import ABI
from eda_ai_agent.altium.bridge import PIN
from pascal_symbols import Unit, tokens


PROJECT = Path(__file__).resolve().parents[1] / "altium_scripts"
PINNED_NAMES = Path(__file__).parent / "fixtures/altium-symbols-ba0a114.txt"
EXTERNAL_NAMES = Path(__file__).parent / "fixtures/delphiscript-externals.json"


def project_definitions(units):
    symbols = {}
    for filename, unit in units.items():
        for name, symbol in unit.scope.symbols.items():
            assert name not in symbols, f"{filename}: duplicate project definition: {name}"
            symbols[name] = symbol
    return symbols


def check_form(text, owner):
    words = tokens(text)
    assert words[0] == "object" and words[3] == "t" + words[1], "invalid DFM root class"
    definitions = {words[3]}  # Altium supplies the form type and each named component.
    for i, word in enumerate(words):
        if word == "object":
            name, separator, form_class = words[i + 1:i + 4]
            assert separator == ":" and form_class.isidentifier()
            assert name not in definitions, f"duplicate DFM object: {name}"
            definitions.add(name)
        if word.startswith("on") and words[i + 1:i + 2] == ["="]:
            handler = words[i + 2]
            definition = owner.scope.symbols.get(handler)
            assert definition and definition.kind == "procedure", f"undefined DFM event: {handler}"
    references = {word for i, word in enumerate(words) if word.isidentifier() and words[i - 1] != "."}
    return definitions, references - definitions


def check_project_file(text, units, members):
    project = ConfigParser()
    project.read_string(text)
    paths = []
    for section in project.sections():
        fields = project[section]
        if re.fullmatch(r"Document\d+", section):
            assert set(fields) == {"documentpath"}, f"unknown project field in {section}"
            paths.append(fields["DocumentPath"])
        elif section == "Design":
            assert set(fields) == {"version"} and re.fullmatch(r"\d+(?:\.\d+)*", fields["Version"])
        else:
            assert section == "Generic_ScriptingSystem" and set(fields) == {"startprocname"}, (
                f"unrecognized project references in {section}"
            )
    assert sorted(paths) == sorted(members), "project members differ from the packaged scripts"
    start = tokens(project["Generic_ScriptingSystem"]["StartProcName"])
    assert len(start) == 5 and start[1:4] == [".", "pas", ">"], "malformed project entry point"
    filename = next((name for name in units if name.casefold() == start[0] + ".pas"), None)
    symbol = units[filename].scope.symbols.get(start[4]) if filename else None
    assert symbol and symbol.kind == "procedure", f"undefined project entry point: {start[4]}"


def check_wires(symbols, wires):
    # Match the complete allow predicate so an accidental "or True" fails too.
    allowed = " ".join(symbols["edaaiallowed"].body)
    comparison = r"\( command = '([^']+)' \)"
    assert re.fullmatch(fr"begin result := {comparison}(?: or {comparison})* ; end ;", allowed), allowed
    allowed_wires = re.findall(comparison, allowed)

    dispatch = " ".join(symbols["edaaidispatch"].body)
    branches = re.fullmatch(r"begin case command of (.+?) else result := .+? ; end ; end ;", dispatch)
    assert branches, "malformed dispatch"
    dispatched = []
    for arm in branches[1].removesuffix(" ;").split(" ; "):
        match = re.fullmatch(r"'([^']+)' : result := (\w+) \( [^;]+ \)", arm)
        assert match and match[2] in symbols and symbols[match[2]].kind == "function", arm
        dispatched.append(match[1])
    assert sorted(allowed_wires) == sorted(wires) == sorted(dispatched), "wire sets differ"


def check_owned_project(directory):
    # Generated with tests/pascal_symbols.py on scripts/altium at this commit.
    assert PIN["commit"] == "ba0a11494a9f870b0640615fe6f0758451e41467"
    upstream = set(PINNED_NAMES.read_text(encoding="utf-8").splitlines())
    assert len(upstream) == 2371
    # These reviewed names are test inputs. A changed project cannot expand its own allowlist.
    externals = json.loads(EXTERNAL_NAMES.read_text(encoding="utf-8"))
    pascal_externals, dfm_externals = set(externals["pascal"]), set(externals["dfm"])
    units = {file.name: Unit(file.read_text(encoding="utf-8-sig")) for file in directory.glob("*.pas")}
    forms = {file.name: file.read_text(encoding="utf-8-sig") for file in directory.glob("*.dfm")}
    symbols = project_definitions(units)
    available = set(symbols)
    dfm_references = set()
    for filename, text in forms.items():
        definitions, references = check_form(text, units[Path(filename).with_suffix(".pas").name])
        available.update(definitions)
        dfm_references.update(references)
    project, = directory.glob("*.PrjScr")
    check_project_file(project.read_text(encoding="utf-8-sig"), units, units.keys() | forms.keys())
    assert (pascal_externals | dfm_externals).isdisjoint(upstream | available), "project symbol in external allowlist"
    assert dfm_references - available == dfm_externals, "DFM external references differ from the allowlist"
    for name, unit in units.items():
        unit.check_references(available, pascal_externals, name)
    referenced = {unit.words[i] for unit in units.values() for i in unit.scope.references}
    assert referenced - available == pascal_externals, "unused Pascal external in allowlist"
    check_wires(symbols, {verb.wire for verb in ABI.values()})


def test_owned_pascal_project_is_complete():
    check_owned_project(PROJECT)


@pytest.mark.parametrize(("filename", "pattern", "replacement", "unresolved"), [
    ("EdaAiHost.pas", r"^Procedure StartEdaAiPump\b.*?^End;\n", "", "startedaaipump"),
    ("EdaAiHost.dfm", r"object EdaAiPoll:", "object EdaAiPoll2:", "edaaipoll"),
    ("EdaAiApplication.pas", r"EscapeJsonString\(WorkspaceDir\)", "EscapeJsonStrng(WorkspaceDir)", "escapejsonstrng"),
    ("EdaAiUtils.pas", r"^Function EscapeJsonString\b.*?^End;\n", "", "escapejsonstring"),
    ("EdaAiMain.pas", r"^    BRIDGE_ID = .*?;\n", "", "bridge_id"),
])
def test_closed_world_rejects_mutated_project(tmp_path, filename, pattern, replacement, unresolved):
    project = shutil.copytree(PROJECT, tmp_path / "project")
    path = project / filename
    changed, count = re.subn(pattern, replacement, path.read_text(encoding="utf-8-sig"), flags=re.M | re.S)
    assert count == 1
    path.write_text(changed, encoding="utf-8")
    with pytest.raises(AssertionError, match=f"unresolved identifier: {unresolved}\\b"):
        check_owned_project(project)


@pytest.mark.parametrize(("source", "problem"), [
    ("procedure Run; begin Lost; end;", "unresolved identifier: lost"),
    ("var G: Lost; procedure Run; begin end;", "unresolved identifier: lost"),
    ("procedure Lost; forward;", "unresolved forward: lost"),
    ("procedure Lost; forward; function Lost: Integer; begin end;", "incompatible forward: lost"),
    ("procedure Run; begin Lost; end; procedure Lost; begin end;", "call before definition: lost"),
])
def test_broken_pascal_dependency_is_detected(source, problem):
    with pytest.raises(AssertionError, match=problem):
        unit = Unit(source)
        unit.check_references(set(unit.scope.symbols), {"end"}, "Unit.pas")


def test_resolved_forwards_and_scoped_pascal_names():
    unit = Unit("""
        procedure Later; forward;
        procedure Run;
          function Nested(Lost: Integer): Integer; begin Result := Lost; end;
        begin Later; Board.Lost := Nested(0); Log('It''s Lost'); { Lost } end;
        procedure Later; begin end;
    """)
    assert set(unit.scope.symbols) == {"run", "later"}
    unit.check_references(set(unit.scope.symbols), {"integer", "result", "end", "board", "log"}, "Unit.pas")


def test_hex_literals_and_record_fields_are_scoped():
    assert tokens("$F $aBcD $01ef 0..Last") == ["$F", "$aBcD", "$01ef", "0", "..", "last"]
    source = ("type TPoint = record X, Y: Integer; end; var P: TPoint; "
              "procedure Run; begin P.X := $F; end;")
    externals = {"integer", "end"}
    unit = Unit(source)
    unit.check_references(set(unit.scope.symbols), externals, "Point.pas")
    for typo in ("X", "F"):
        unit = Unit(source.replace("$F;", typo + ";"))
        with pytest.raises(AssertionError, match=f"unresolved identifier: {typo.lower()}"):
            unit.check_references(set(unit.scope.symbols), externals, "Point.pas")


@pytest.mark.parametrize("declaration", ["var First, Lost: Integer;", "const Lost = 1;",
                                         "type Lost = Integer;", "function Lost: Integer; begin end;"])
def test_duplicate_flat_names_are_detected(declaration):
    with pytest.raises(AssertionError, match="duplicate project definition: lost"):
        project_definitions({"A.pas": Unit("procedure LOST; begin end;"), "B.pas": Unit(declaration)})


def test_event_and_start_must_be_procedures_in_their_declared_unit():
    owner = Unit("var Ready: Boolean;")
    with pytest.raises(AssertionError, match="undefined DFM event: ready"):
        check_form("object Form: TForm\n  OnClose = Ready\nend", owner)
    with pytest.raises(AssertionError, match="undefined project entry point: ready"):
        check_project_file("[Document1]\nDocumentPath=Form.pas\n[Generic_ScriptingSystem]\n"
                           "StartProcName=Form.pas>Ready", {"Form.pas": owner}, {"Form.pas"})


def test_project_cannot_add_an_unchecked_procedure_reference():
    text = ("[Document1]\nDocumentPath=Form.pas\n[Generic_ScriptingSystem]\n"
            "StartProcName=Form.pas>Start\nOtherProcName=Lost")
    with pytest.raises(AssertionError, match="unrecognized project references"):
        check_project_file(text, {"Form.pas": Unit("procedure Start; begin end;")}, {"Form.pas"})


@pytest.mark.parametrize("changed", ["allow", "dispatch", "abi", "unconditional"])
def test_each_wire_list_binds_the_project(changed):
    allowed = "'other'" if changed == "allow" else "'test'"
    condition = " Or True" if changed == "unconditional" else ""
    dispatch = "'other'" if changed == "dispatch" else "'test'"
    source = f"""
        function Handler(p: String): String; begin end;
        function EdaAiAllowed(Command: String): Boolean;
        begin Result := (Command = {allowed}){condition}; end;
        function EdaAiDispatch(Command: String): String;
        begin case Command of {dispatch}: Result := Handler(Command);
          else Result := 'failure'; end; end;
    """
    with pytest.raises(AssertionError):
        check_wires(Unit(source).scope.symbols, {"other" if changed == "abi" else "test"})
