"""enum -- Enum / IntEnum / StrEnum base classes.

NatPy's ``enum`` module (value-vs-reference.md §7). ``Enum``/``IntEnum``/
``StrEnum`` are recognized directly by their literal, module-empty base-class
spelling in the compiler's own type-check layer (sema/types.cpp's
``is_enum_base_name``), the same mechanism used for the seven builtin
exception classes -- never resolved as an ordinary compiled class body. An
``IntEnum`` erases to ``int64_t`` and a ``StrEnum`` to ``Ref<str>``: no C++
type is emitted for either, and a member read folds to its underlying literal
at the use site. A plain ``Enum`` cannot erase (its members may be int, str or
mixed) and keeps a flat, `final` C++ value type with a nested ``Value``
discriminant. This module exists purely so
user code can `from enum import Enum` without triggering an unresolved-import
error; these bodies are never instantiated or executed by NatPy.

``auto()`` is recognized directly by its literal call shape (a bare, no-arg
`auto()` on the right-hand side of a member assignment) in
sema/interface.cpp's enum-member resolution -- substituted at compile time
with CPython's own default `_generate_next_value_` result (running
"previous value + 1", starting at 1, for `Enum`/`IntEnum`; the lowercased
member name for `StrEnum`) rather than carried through as a real call. Like
`Enum`/`IntEnum`/`StrEnum` above, this class body is never instantiated.

``enum.Flag``/``enum.IntFlag`` are deliberately not provided -- NatPy rejects
those bases with a diagnostic (value-vs-reference.md §7, "won't implement").
"""
from __future__ import annotations


class Enum:
    """Recognized by literal base-class spelling; see module docstring."""


class IntEnum:
    """Recognized by literal base-class spelling; see module docstring."""


class StrEnum:
    """Recognized by literal base-class spelling; see module docstring."""


# `auto` deliberately has NO declaration here, unlike Enum/IntEnum/StrEnum
# above: `auto` is a reserved C++ keyword, so a real `class auto: ...`
# would emit ill-formed C++ the moment any backend tried to compile this
# module (even though an enum class's own `auto()` call sites are never
# reached as ordinary code -- see module docstring -- this file itself is
# still emitted and compiled like any other NatPy module). `enum` is
# already in outline.cpp's `is_recognized_external_module` whitelist, so
# `from enum import auto` resolves as a no-op import with no declaration
# needed.
