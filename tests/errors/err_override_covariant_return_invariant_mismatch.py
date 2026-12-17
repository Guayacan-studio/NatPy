# natpy-test: kind=error expect=error
# summary: an override narrowing its return type at an INVARIANT generic slot (list[T] stays
#   invariant, generic-variance.md/known-gaps.md #5) is not a sound covariant override -- unlike
#   err_generic_variance_invariant_mismatch.py's plain expression-to-typed-slot case, this is the
#   same variance table applied to a whole *method signature*
#   (interface.cpp's resolve_override_covariant_returns) and must be rejected the same way: a
#   caller holding the base-typed reference could still `.append()` an unrelated Base into what
#   was declared list[Node], a real type-safety hole, so this is correctly left to fail with a
#   clear diagnostic rather than silently widened or left to a raw C++ "different return type"
#   compile error.
# exercises: 03-semantics/generic-variance.md, 04-compiler-internals/known-gaps.md #5
# expect-error: is invariant
from __future__ import annotations


class ocrim__Base:
    pass


class ocrim__Node(ocrim__Base):
    pass


class ocrim__Parent:
    def items(self) -> list[ocrim__Base]:
        return [ocrim__Base()]


# list[T] is invariant (known-gaps.md #5) -- this override is NOT a sound covariant narrowing,
# unlike the Iterable[T] case in override_covariant_return.py.
class ocrim__Child(ocrim__Parent):
    def items(self) -> list[ocrim__Node]:
        return [ocrim__Node()]


def __main__() -> int:
    p: ocrim__Parent = ocrim__Child()
    print(len(p.items()))
    return 0
