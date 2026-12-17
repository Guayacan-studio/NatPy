# natpy-test: kind=case expect=run
# summary: `w, h = obj.size(...)` -- tuple-return unpacking from a plain (non-@property) method
#   call, matching a real game's `font.size(t)` shape. NATPY_MIGRATION.md previously documented this
#   as unsupported ("a @property return unpacks fine, but a plain method call returning a tuple
#   doesn't destructure at the call site" -- bind to a local, index it instead). Re-verified
#   2026-09-13 (Fase 3 stdlib-gaps session): this already works on the current compiler with no
#   change needed -- check_tuple_target_assign's "any other tuple-typed RHS expression, e.g. a
#   function call" fast path (checker.cpp) already covers a bound method call's resolved
#   `tuple[T0, ..., Tn]` return type just like a free function call. Likely fixed as a side effect
#   of one of the many other generic-substitution/tuple fixes landed earlier in this migration
#   (zip/enumerate destructuring, bare-generic-constructor context inference, etc.) -- no single
#   commit specifically targets this shape. Confirmed genuinely exercising the method-call path
#   (not just a free function) via `Sizer.size`, mirroring `font.size(t)`.
from __future__ import annotations
from test_registry import ITestRegistry


class Sizer:
    def size(self, text: str) -> tuple[int, int]:
        return len(text), len(text) * 2


def test_tuple_unpack_from_method_call() -> None:
    s: Sizer = Sizer()
    w, h = s.size("abc")
    assert w == 3
    assert h == 6


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_tuple_unpack_from_method_call, test_tuple_unpack_from_method_call.__name__)
