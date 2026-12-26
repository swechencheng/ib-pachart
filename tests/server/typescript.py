"""Reads the types of web/src/protocol.ts, to hold them against what the server sends and accepts.

It knows just enough TypeScript for that file: interfaces, type aliases, unions, intersections, literals,
arrays, tuples, `Readonly` and `Record`. A form it does not know stops the test instead of passing.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Final

PROTOCOL: Final = Path(__file__).resolve().parents[2] / "web" / "src" / "protocol.ts"
_COMMENT: Final = re.compile(r"/\*.*?\*/|//[^\n]*", re.DOTALL)
_TOKEN: Final = re.compile(r'\s*(?:("[^"]*")|(-?\d+)|([A-Za-z_]\w*)|([{}()\[\]<>|&,;:?=]))')
_PRIMITIVES: Final = {"number", "string", "boolean", "null"}


@dataclass(frozen=True, slots=True)
class Literal:
    value: object


@dataclass(frozen=True, slots=True)
class Name:
    name: str


@dataclass(frozen=True, slots=True)
class Array:
    item: Type


@dataclass(frozen=True, slots=True)
class Row:
    items: tuple[Type, ...]


@dataclass(frozen=True, slots=True)
class Field:
    type: Type
    is_optional: bool


@dataclass(frozen=True, slots=True)
class Shape:
    fields: Mapping[str, Field]


@dataclass(frozen=True, slots=True)
class Record:
    values: Type


@dataclass(frozen=True, slots=True)
class Either:
    options: tuple[Type, ...]


@dataclass(frozen=True, slots=True)
class Merged:
    parts: tuple[Type, ...]


Type = Literal | Name | Array | Row | Shape | Record | Either | Merged


class Types:
    """The declarations of the file."""

    def __init__(self, source: str) -> None:
        self.constants: dict[str, object] = {}
        self._types: dict[str, Type] = {}
        parser = _Parser(source)
        while parser.has_more():
            kind, name, found = parser.declaration()
            if kind == "const":
                self.constants[name] = found
            else:
                self._types[name] = found

    def resolve(self, kind: Type) -> Type:
        """The type behind a name, and the one shape an intersection of shapes stands for."""
        while isinstance(kind, Name) and kind.name not in _PRIMITIVES:
            kind = self._types[kind.name]
        if not isinstance(kind, Merged):
            return kind
        shapes = [self.resolve(part) for part in kind.parts]
        assert all(isinstance(item, Shape) for item in shapes)
        return Shape({name: item for part in shapes for name, item in part.fields.items()})

    def shape(self, name: str) -> Mapping[str, Field]:
        found = self.resolve(Name(name))
        assert isinstance(found, Shape), f"{name} is no interface"
        return found.fields

    def options(self, kind: Type | str) -> tuple[Type, ...]:
        """The members of a union, or the type alone."""
        found = self.resolve(Name(kind) if isinstance(kind, str) else kind)
        if not isinstance(found, Either):
            return (found,)
        return tuple(option for part in found.options for option in self.options(part))

    def literals(self, kind: Type | str) -> list[object]:
        return [option.value for option in self.options(kind) if isinstance(option, Literal)]

    # --- checking ---------------------------------------------------------------------------------------

    def problems(self, value: object, kind: Type | str, where: str = "") -> list[str]:
        """Why `value` is not of this type; empty when it is."""
        found = self.resolve(Name(kind) if isinstance(kind, str) else kind)
        match found:
            case Literal(expected):
                fits = value == expected and type(value) is type(expected)
                return [] if fits else [f"{where}: {value!r} is not {expected!r}"]
            case Name(name):
                return [] if _is_primitive(value, name) else [f"{where}: {value!r} is no {name}"]
            case Either(options):
                return min((self.problems(value, option, where) for option in options), key=len)
            case Array(item):
                if not isinstance(value, list):
                    return [f"{where}: {value!r} is no array"]
                return [p for i, part in enumerate(value) for p in self.problems(part, item, f"{where}[{i}]")]
            case Row(items):
                if not isinstance(value, list) or len(value) != len(items):
                    return [f"{where}: {value!r} is no row of {len(items)}"]
                pairs = enumerate(zip(value, items, strict=True))
                return [p for i, (part, item) in pairs for p in self.problems(part, item, f"{where}[{i}]")]
            case Record(values):
                if not isinstance(value, dict):
                    return [f"{where}: {value!r} is no record"]
                return [
                    p for key, part in value.items() for p in self.problems(part, values, f"{where}.{key}")
                ]
            case Shape(fields):
                return self._shape_problems(value, fields, where)
        raise AssertionError(f"cannot check {found}")

    def _shape_problems(self, value: object, fields: Mapping[str, Field], where: str) -> list[str]:
        if not isinstance(value, dict):
            return [f"{where}: {value!r} is no object"]
        needed = {name for name, item in fields.items() if not item.is_optional}
        found = [f"{where}: {name} is missing" for name in sorted(needed - value.keys())]
        found += [f"{where}: {name} is not in protocol.ts" for name in sorted(value.keys() - fields.keys())]
        for name in value.keys() & fields.keys():
            found += self.problems(value[name], fields[name].type, f"{where}.{name}")
        return found

    # --- examples ---------------------------------------------------------------------------------------

    def example(self, kind: Type | str, values: Mapping[str, object]) -> object:
        """Some value of this type. `values` overrides fields by their name, on every level."""
        found = self.options(kind)[0]
        match found:
            case Literal(value):
                return value
            case Name(name):
                return {"number": 1, "string": "x", "boolean": False, "null": None}[name]
            case Array(item):
                return [self.example(item, values)]
            case Row(items):
                return [self.example(item, values) for item in items]
            case Shape(fields):
                return {
                    name: values[name] if name in values else self.example(item.type, values)
                    for name, item in fields.items()
                }
        raise AssertionError(f"no example for {found}")


@cache
def protocol() -> Types:
    return Types(PROTOCOL.read_text(encoding="utf-8"))


def _is_primitive(value: object, name: str) -> bool:
    if name == "number":
        return isinstance(value, int | float) and not isinstance(value, bool)
    return isinstance(value, {"string": str, "boolean": bool, "null": type(None)}[name])


class _Parser:
    def __init__(self, source: str) -> None:
        self._tokens = list(_tokens(_COMMENT.sub(" ", source)))
        self._at = 0

    def has_more(self) -> bool:
        return self._at < len(self._tokens)

    def declaration(self) -> tuple[str, str, object]:
        self._skip("export")
        kind, name = self._next(), self._next()
        if kind == "interface":
            return kind, name, self._shape()
        self._expect("=")
        found = self._union()
        self._expect(";")
        if kind == "const":
            assert isinstance(found, Literal)
            return kind, name, found.value
        assert kind == "type", f"unknown declaration {kind}"
        return kind, name, found

    # --- types, loosest binding first -------------------------------------------------------------------

    def _union(self) -> Type:
        self._skip("|")
        options = [self._intersection()]
        while self._skip("|"):
            options.append(self._intersection())
        return options[0] if len(options) == 1 else Either(tuple(options))

    def _intersection(self) -> Type:
        parts = [self._postfix()]
        while self._skip("&"):
            parts.append(self._postfix())
        return parts[0] if len(parts) == 1 else Merged(tuple(parts))

    def _postfix(self) -> Type:
        found = self._primary()
        while self._skip("["):
            self._expect("]")
            found = Array(found)
        return found

    def _primary(self) -> Type:
        token = self._next()
        if token == "readonly":
            return self._postfix()
        if token == "{":
            self._at -= 1
            return self._shape()
        if token == "(":
            found = self._union()
            self._expect(")")
            return found
        if token == "[":
            return Row(tuple(self._list("]")))
        if token.startswith('"'):
            return Literal(token[1:-1])
        if token.lstrip("-").isdigit():
            return Literal(int(token))
        if token == "Readonly":
            return self._arguments(1)[0]
        if token == "Record":
            return Record(self._arguments(2)[1])
        return Name(token)

    def _arguments(self, count: int) -> list[Type]:
        self._expect("<")
        found = self._list(">")
        assert len(found) == count
        return found

    def _list(self, end: str) -> list[Type]:
        found = [self._union()]
        while self._skip(","):
            found.append(self._union())
        self._expect(end)
        return found

    def _shape(self) -> Shape:
        self._expect("{")
        fields = {}
        while not self._skip("}"):
            self._skip("readonly")
            name = self._next()
            is_optional = self._skip("?")
            self._expect(":")
            fields[name] = Field(self._union(), is_optional)
            self._skip(";")
        return Shape(fields)

    # --- tokens -----------------------------------------------------------------------------------------

    def _next(self) -> str:
        self._at += 1
        return self._tokens[self._at - 1]

    def _skip(self, token: str) -> bool:
        if self.has_more() and self._tokens[self._at] == token:
            self._at += 1
            return True
        return False

    def _expect(self, token: str) -> None:
        found = self._next()
        assert found == token, f"expected {token!r}, got {found!r}"


def _tokens(source: str) -> Iterator[str]:
    position, source = 0, source.rstrip()
    while position < len(source):
        match = _TOKEN.match(source, position)
        assert match is not None, f"cannot read {source[position : position + 40]!r}"
        yield match[match.lastindex or 0]
        position = match.end()
