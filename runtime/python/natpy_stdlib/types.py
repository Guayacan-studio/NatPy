"""types -- type-related helper functions and classes.

NatPy's ``types`` module (scope-triage.md). This is a **no-op whitelist**
entry: the compiler recognizes these names as valid types/constructs and does
not need runtime representations for them.  The module exists purely so user
code can import from it without triggering an unresolved-import error.

It defines nothing: `types.NoneType` and `types.TracebackType` are names the
compiler knows.
"""
from __future__ import annotations
