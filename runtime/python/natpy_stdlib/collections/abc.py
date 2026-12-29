"""collections.abc -- abstract base classes for containers.

The concrete implementations live in `builtins.py` under underscore-prefixed
names (they are not part of `builtins`' public surface -- CPython has no
`builtins.Sequence`). This module re-exports them under their real public
names, exactly where CPython's `collections.abc` puts them, so
`from collections.abc import Sequence` works identically on both engines.
`typing` in turn re-exports these from here.
"""
from __future__ import annotations

from builtins import (
    _Sized as Sized,
    _Iterable as Iterable,
    _Iterator as Iterator,
    _Reversible as Reversible,
    _Container as Container,
    _Collection as Collection,
    _Sequence as Sequence,
    _MutableSequence as MutableSequence,
    _Mapping as Mapping,
    _MutableMapping as MutableMapping,
    _Set as Set,
    _MutableSet as MutableSet,
    _KeysView as KeysView,
    _ItemsView as ItemsView,
    _ValuesView as ValuesView,
)

# `_Generator` (builtins.py) is deliberately not re-exported: NatPy's is a
# concrete one-type-parameter class, not CPython's three-parameter
# `Generator[YieldType, SendType, ReturnType]` protocol. A compiled
# generator function's result type is inferred; user code never names it.


class Callable:
    """Callable-type marker (`Callable[[int], str]`): recognized structurally by name in any type
    position (sema/types.cpp), declared here -- where CPython defines it -- only so `from
    collections.abc import Callable` resolves; `typing` re-exports it."""
