"""types -- type-related helper functions and classes.

NatPy's ``types`` module (scope-triage.md). This is a **no-op whitelist**
entry: the compiler recognizes these names as valid types/constructs and does
not need runtime representations for them.  The module exists purely so user
code can import from it without triggering an unresolved-import error.

All classes/functions here are compile-time only -- no instances are ever
created at runtime by generated code.
"""
from __future__ import annotations


def new_class_qualname(tp: object) -> str:
    """Return the qualified name of a class (no-op for NatPy).

    NatPy's compiler emits fully-qualified names at codegen time; this
    runtime function is never actually called by generated code.
    """
    return ""


def wrapper_class(tp: object) -> object:
    """No-op for user code compatibility (no VM, nothing to wrap).

    NatPy has no embedded interpreter or bytecode objects -- this module's
    purpose in CPython is to support dynamic type synthesis/introspection,
    which is itself excluded project-wide.
    """
    return tp


def get_type_hints(obj: object) -> dict[str, object]:
    """Return type hints for *obj* (no-op for NatPy).

    NatPy's compiler resolves all annotations at compile time; runtime
    introspection of type hints is not needed and never invoked by generated code.
    """
    return {}


def get_origin(tp: object) -> object | None:
    """Return the origin of a generic alias (no-op for NatPy).

    Same rationale as ``get_type_hints`` above -- compile-time only.
    """
    return None


def get_args(tp: object) -> object | None:
    """Return the type arguments of a generic alias (no-op for NatPy).

    Same rationale as ``get_type_hints`` above -- compile-time only.
    """
    return None
