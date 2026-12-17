"""`string.templatelib` (PEP 750): the `Template`/`Interpolation` values a
t-string evaluates to. A `t"..."` literal is desugared by the frontend into a
`Template(...)` call (strings.md §9); interpolated values are `object | None`,
the static type of an arbitrary expression's value."""

from __future__ import annotations

from typing import Iterator


class Interpolation:
    value: object | None
    expression: str
    conversion: str | None
    format_spec: str

    def __init__(self, value: object | None, expression: str = "", conversion: str | None = None,
                 format_spec: str = "") -> None:
        self.value = value
        self.expression = expression
        self.conversion = conversion
        self.format_spec = format_spec

    def __repr__(self) -> str:
        return ("Interpolation(" + repr(self.value) + ", " + repr(self.expression) + ", " + repr(self.conversion) +
                ", " + repr(self.format_spec) + ")")


class Template:
    strings: tuple[str, ...]
    interpolations: tuple[Interpolation, ...]

    def __init__(self, *args: object) -> None:
        self.strings = tuple()
        self.interpolations = tuple()
        # Consecutive strings join; a string slot is always present between and around interpolations.
        strings: list[str] = []
        interpolations: list[Interpolation] = []
        pending: str = ""
        for arg in args:
            if isinstance(arg, str):
                pending = pending + arg
            elif isinstance(arg, Interpolation):
                strings.append(pending)
                interpolations.append(arg)
                pending = ""
            else:
                raise TypeError("Template.__new__ *args need to be of type 'str' or 'Interpolation', got " +
                                type(arg).__name__)
        strings.append(pending)
        self.strings = tuple(strings)
        self.interpolations = tuple(interpolations)

    @property
    def values(self) -> tuple[object | None, ...]:
        out: list[object | None] = []
        for interpolation in self.interpolations:
            out.append(interpolation.value)
        return tuple(out)

    def __iter__(self) -> Iterator[object]:
        # The non-empty strings and the interpolations, in source order.
        parts: list[object] = []
        n: int = len(self.interpolations)
        i: int = 0
        while i <= n:
            s: str = self.strings[i]
            if s != "":
                parts.append(s)
            if i < n:
                parts.append(self.interpolations[i])
            i = i + 1
        return iter(parts)

    def __add__(self, other: Template) -> Template:
        parts: list[object] = []
        for s_or_i in self._parts():
            parts.append(s_or_i)
        for s_or_i in other._parts():
            parts.append(s_or_i)
        return _template_from_parts(parts)

    # Every string slot (empty ones included) interleaved with the interpolations.
    def _parts(self) -> list[object]:
        parts: list[object] = []
        n: int = len(self.interpolations)
        i: int = 0
        while i <= n:
            parts.append(self.strings[i])
            if i < n:
                parts.append(self.interpolations[i])
            i = i + 1
        return parts

    def __repr__(self) -> str:
        return "Template(strings=" + repr(self.strings) + ", interpolations=" + repr(self.interpolations) + ")"


def _template_from_parts(parts: list[object]) -> Template:
    result: Template = Template()
    strings: list[str] = []
    interpolations: list[Interpolation] = []
    pending: str = ""
    for part in parts:
        if isinstance(part, str):
            pending = pending + part
        elif isinstance(part, Interpolation):
            strings.append(pending)
            interpolations.append(part)
            pending = ""
    strings.append(pending)
    result.strings = tuple(strings)
    result.interpolations = tuple(interpolations)
    return result


def convert(obj: object | None, conversion: str | None) -> object | None:
    """Applies a t-string conversion flag: `None` returns `obj` unchanged."""
    if conversion is None:
        return obj
    if conversion == "r":
        return repr(obj)
    if conversion == "s":
        return str(obj)
    if conversion == "a":
        return ascii(obj)
    raise ValueError("invalid conversion specifier: " + conversion)
