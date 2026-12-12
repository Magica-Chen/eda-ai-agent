"""Read the declarations and unqualified references in our DelphiScript dialect.

Regenerate the pinned name inventory by running this file on scripts/altium
from the revision named in the fixture. Normal test runs use only the fixture.
"""

from dataclasses import dataclass, field
from pathlib import Path
import re
import sys


TOKEN = re.compile(
    r"//[^\n]*|\{[^}]*\}|\(\*.*?\*\)|'(?:''|[^'])*'|\$[0-9A-Fa-f]+|[a-zA-Z_]\w*|\d+|:=|\.\.|\S",
    re.S,
)
ROUTINES = {"procedure", "function"}
SECTIONS = {"const", "var", "type"}


def tokens(text):
    return [word.lower() if word.isidentifier() else word for word in TOKEN.findall(text)
            if not word.startswith(("//", "{", "(*"))]


@dataclass
class Symbol:
    kind: str
    position: int
    body: list = field(default_factory=list)


@dataclass
class Scope:
    symbols: dict = field(default_factory=dict)
    forwards: dict = field(default_factory=dict)
    references: list = field(default_factory=list)

    def define(self, name, kind, position):
        assert name.isidentifier() and name not in self.symbols, f"duplicate definition: {name}"
        self.symbols[name] = Symbol(kind, position)

    def check_order(self, name, i, unit_name):
        symbol = self.symbols.get(name)
        if symbol and symbol.kind in ROUTINES and i < symbol.position:
            # Utils overrides this DelphiScript intrinsic after its first use.
            if (unit_name, name) == ("EdaAiUtils.pas", "strtointdef"):
                return
            forward = self.forwards.get(name)
            assert forward and forward[0] < i, f"{unit_name}: call before definition: {name}"


class Unit:
    def __init__(self, text):
        self.words = tokens(text)
        self.i = 0
        self.scope = Scope()
        self.declarations(self.scope)
        assert self.i == len(self.words), f"unparsed top-level declaration: {self.words[self.i:self.i + 8]}"

    def use(self, scope):
        word = self.words[self.i]
        if word.isidentifier() and self.words[self.i - 1] != ".":
            scope.references.append(self.i)
        self.i += 1

    def expect(self, word):
        assert self.words[self.i] == word, f"expected {word}, found {self.words[self.i:self.i + 8]}"
        self.i += 1

    def names(self, scope, kind):
        while True:
            scope.define(self.words[self.i], kind, self.i)
            self.i += 1
            if self.words[self.i] != ",":
                return
            self.i += 1

    def record_fields(self, scope):
        # Field declarations belong to this record. Their types resolve in the enclosing scope.
        fields = Scope()
        self.expect("record")
        while self.words[self.i] != "end":
            self.names(fields, "field")
            self.expect(":")
            if self.words[self.i] == "record":
                self.record_fields(scope)
            else:
                while self.words[self.i] not in {";", "end"}:
                    self.use(scope)
            if self.words[self.i] == ";":
                self.i += 1
        self.expect("end")

    def declarations(self, scope):
        while self.i < len(self.words):
            kind = self.words[self.i]
            if kind in ROUTINES:
                self.routine(scope, kind)
            elif kind in SECTIONS:
                self.i += 1
                while self.i < len(self.words) and self.words[self.i] not in ROUTINES | SECTIONS | {"begin"}:
                    self.names(scope, kind)
                    if kind == "type" and self.words[self.i:self.i + 2] == ["=", "record"]:
                        self.i += 1
                        self.record_fields(scope)
                    else:
                        while self.words[self.i] != ";":
                            self.use(scope)
                    self.expect(";")
            else:
                break
        for name in scope.forwards:
            assert name in scope.symbols and scope.symbols[name].kind in ROUTINES, f"unresolved forward: {name}"

    def routine(self, parent, kind):
        start = self.i
        name = self.words[start + 1]
        self.i += 2
        local = Scope()
        if self.words[self.i] == "(":
            self.i += 1
            while self.words[self.i] != ")":
                if self.words[self.i] in {"var", "const", "out"}:
                    self.i += 1
                self.names(local, "parameter")
                while self.words[self.i] not in {";", ")"}:
                    self.use(local)
                if self.words[self.i] == ";":
                    self.i += 1
            self.i += 1
        while self.words[self.i] != ";":
            self.use(local)
        self.i += 1
        signature = self.words[start:self.i]
        if self.words[self.i:self.i + 2] == ["forward", ";"]:
            assert name not in parent.forwards and name not in parent.symbols, f"duplicate forward: {name}"
            parent.forwards[name] = (start, signature)
            self.i += 2
        else:
            if name in parent.forwards:
                assert signature == parent.forwards[name][1], f"incompatible forward: {name}"
            parent.define(name, kind, start)
            self.declarations(local)
            body_start = self.i
            self.expect("begin")
            depth = 1
            while depth:
                word = self.words[self.i]
                if self.words[self.i - 1] != ".":
                    if word in {"begin", "try", "case"}:
                        depth += 1
                    elif word == "end":
                        depth -= 1
                self.use(local)
            self.expect(";")
            parent.symbols[name].body = self.words[body_start:self.i]
        for i in local.references:
            identifier = self.words[i]
            if identifier in local.symbols:
                local.check_order(identifier, i, name)
            else:
                parent.references.append(i)

    def check_references(self, available, externals, unit_name):
        for i in self.scope.references:
            name = self.words[i]
            assert name in available or name in externals, f"{unit_name}: unresolved identifier: {name}"
            self.scope.check_order(name, i, unit_name)


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    files = sorted(directory.glob("*.pas"))
    assert files, f"no Pascal sources in {directory}"
    symbols = set()
    for path in files:
        try:
            symbols.update(Unit(path.read_text(encoding="utf-8-sig")).scope.symbols)
        except (AssertionError, IndexError) as exc:
            raise ValueError(f"cannot index {path.name}") from exc
    print("\n".join(sorted(symbols)))
