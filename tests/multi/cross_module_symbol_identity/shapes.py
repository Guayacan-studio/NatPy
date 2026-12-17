# A user-defined class that happens to share its name with one of the
# compiler's hardcoded runtime exception types (runtime/include/natpy_rt/
# exceptions.h's ValueError). This module's own bare `ValueError(...)`
# calls must resolve to THIS class, never the runtime builtin -- the
# "identity, not spelling" rule checker.cpp's type_of_call and
# emit_source.cpp's emit_call apply to it (classify_class_by_name /
# class_id_for_name are checked *before* the hardcoded-exception-name
# fallback, exactly mirroring the precedent already established for the
# Iterable/Iterator/Sequence/Mapping generic-interface names). Found while
# implementing builtins.py's `min`/`max` (05-stdlib/scope-triage.md), whose
# raising a *real* ValueError from stdlib Python surfaced that the
# hardcoded-name branch had originally been written to fire unconditionally
# on the spelling alone.
from __future__ import annotations


class ValueError:
    code: int

    def __init__(self, code: int) -> None:
        self.code = code

    def describe(self) -> str:
        return "shape-value-error"


def make_local_value_error(code: int) -> ValueError:
    return ValueError(code)


class Box:
    value: int

    def __init__(self, value: int) -> None:
        self.value = value

    def describe(self) -> str:
        return "box"
