"""dataclasses -- dataclass utilities (stub).

NatPy's ``dataclasses`` module (scope-triage.md). ``@dataclass`` itself is
recognized directly by its literal decorator spelling in the compiler's
outline stage (``outline.cpp``'s ``interpret_dataclass_decorator``) -- it
needs no declaration here.

``is_dataclass``/``astuple``/``replace``/``asdict`` are leaf compiler
intrinsics (docs/01-type-system/dataclasses.md), recognized purely by their
bare call-site name (``sema/checker.cpp``'s ``type_of_call``) -- a real call
to any of them never reaches this module's own body at all. But this
module itself is still an ordinary stdlib module compiled like any other,
so each stub's *declaration* is genuinely emitted as a real C++ function
(just never called from generated code); a bare `...` body compiles to an
empty function with a non-`bool`/non-`object` return type, which MSVC
rejects outright (C4716 "must return a value" -- stricter than Clang/GCC's
matching case, which only warns) -- hence the `raise` in each one below. They exist so `from dataclasses import ...` resolves each name for
readability (`dataclasses` is already in outline.cpp's
`is_recognized_external_module` whitelist, so none of this is strictly
required for import resolution either).
"""
from __future__ import annotations


def is_dataclass(x: object) -> bool:
    raise NotImplementedError("dataclasses.is_dataclass is a compiler intrinsic")


def astuple(x: object) -> object:
    raise NotImplementedError("dataclasses.astuple is a compiler intrinsic")


def asdict(x: object) -> object:
    raise NotImplementedError("dataclasses.asdict is a compiler intrinsic")


def replace(x: object) -> object:
    raise NotImplementedError("dataclasses.replace is a compiler intrinsic")
