"""copy -- deep-copy utilities (stub).

NatPy's ``copy`` module (05-stdlib/modules.md's `copy` row). ``deepcopy`` is a
leaf compiler intrinsic (like ``dataclasses``' ``is_dataclass``/``astuple``/
``asdict``/``replace``, see 01-type-system/dataclasses.md), recognized purely
by its bare call-site name (``sema/checker.cpp``'s ``type_of_call``) -- a real
call to it never reaches this module's own body at all. CPython's own
``deepcopy`` is runtime-polymorphic over an arbitrary object graph; NatPy has
no such dynamic dispatch, so each call site's concrete static argument type
drives a type-specific recursive-copy synthesized at compile time instead
(``emit_source.cpp``'s ``emit_deepcopy_value``), reusing the same
constructor field-order primitive (``collect_dataclass_fields``/
``collect_value_type_fields``) ``asdict``/``astuple``/``replace`` already use
for ``@dataclass`` instances.

This module itself is still an ordinary stdlib module compiled like any
other, so the stub's *declaration* is genuinely emitted as a real C++
function (just never called from generated code); a bare `...` body compiles
to an empty function with a non-`bool`/non-`object` return type, which MSVC
rejects outright (C4716 "must return a value") -- hence the `raise`
below. It exists so `from copy import deepcopy` resolves for readability
(`copy` is already in outline.cpp's `is_recognized_external_module`
whitelist, so none of this is strictly required for import resolution
either).
"""
from __future__ import annotations


def deepcopy[T](x: T) -> T:
    raise NotImplementedError("copy.deepcopy is a compiler intrinsic")
