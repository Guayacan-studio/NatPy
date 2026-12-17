"""collections -- container datatypes.

`OrderedDict` is a real class, implemented in `builtins.py` as `_OrderedDict`
(it is not part of `builtins`' public surface -- CPython puts it here) and
re-exported below under its public name, so `from collections import
OrderedDict` resolves to the same class on both engines.

`Counter`, `defaultdict`, `deque`, `UserList`, `UserDict` remain unimplemented
(blocked on compiler support for field-in-__init__ resolution -- see AGENTS.md).
The collection ABCs live in `collections.abc`.
"""
from __future__ import annotations

from builtins import _OrderedDict as OrderedDict
