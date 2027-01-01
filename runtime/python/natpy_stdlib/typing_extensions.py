"""typing_extensions -- extended typing support.

NatPy's ``typing_extensions`` module (scope-triage.md). This is a **no-op
whitelist** entry: all types and annotations are recognized by the compiler's own
type system and do not need runtime representations.  The module exists purely so
user code can import from it without triggering an unresolved-import error.

Every name below is re-exported from ``typing.py`` -- the canonical
definition of each marker lives there, not duplicated here, so the two
modules cannot drift out of sync. Real CPython's `typing_extensions`
genuinely re-exports most of `typing` too, so this mirrors that shape.
"""
from __future__ import annotations

from typing import (
    Iterable,
    Iterator,
    Sequence,
    Mapping,
    Literal,
    LiteralString,
    NoReturn,
    Never,
    ClassVar,
    Final,
    ParamSpec,
    TypeVar,
    Protocol,
    ContextManager,
    SupportsIndex,
    IO,
    Callable,
    Optional,
    Union,
    Any,
    final,
    assert_never,
    cast,
)
