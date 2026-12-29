# natpy-test: kind=case expect=run
# summary: `w, h = obj.size(...)` -- tuple-return unpacking from a plain (non-@property) method
#   call. check_tuple_target_assign's "any other tuple-typed RHS expression, e.g. a function
#   call" fast path (checker.cpp) covers a bound method call's resolved `tuple[T0, ..., Tn]`
#   return type just like a free function call; `Sizer.size` exercises the method-call path.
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
