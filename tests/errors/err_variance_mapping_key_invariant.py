# natpy-test: kind=error expect=error
# summary: `_Mapping[K, V]`'s K stays invariant even after V infers covariant (audit #11,
#   docs/03-semantics/generic-variance.md's "Mixed-variance contracts"): `keys()`/`items()` both
#   *produce* K (`_Iterator[K]`/`_Iterator[tuple[K, V]]`), and `__getitem__`/`__contains__`
#   *consume* K -- an output use meeting an input use lands on invariant, not bivariant, so
#   `Mapping[Cat, int]` must not convert to `Mapping[Animal, int]` in either direction (a caller
#   holding the wider view could `.keys()` an Animal that isn't a Cat back out). `get`'s own
#   `key: K` occurrence no longer participates at all -- `get` is `@final` (§3.1's
#   is_virtual_for_variance), so K's invariance here comes purely from `__getitem__`/
#   `__contains__` meeting `keys`/`items`.
# exercises: 03-semantics/generic-variance.md
# expect-error: cannot convert
from __future__ import annotations
from collections.abc import Mapping


class evmki__Animal:
    def speak(self) -> str:
        return "..."


class evmki__Cat(evmki__Animal):
    def speak(self) -> str:
        return "meow"


def __main__() -> int:
    cat_keyed: dict[evmki__Cat, int] = {}
    animal_keyed: Mapping[evmki__Animal, int] = cat_keyed  # unsound: K is invariant
    print(animal_keyed)
    return 0
