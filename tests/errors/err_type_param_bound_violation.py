# natpy-test: kind=error expect=error
# summary: a `type[T]` argument whose class does not satisfy T's declared bound
#          is rejected by the checker -- the C++ side cannot constrain that slot
#          (T is deduced as the class's descriptor type), so this is the only
#          place the bound is enforced
# expect-error: does not satisfy the bound
from __future__ import annotations


class Base:
    pass


class Unrelated:
    pass


def check[T: Base](item: Base, item_type: type[T]) -> bool:
    return isinstance(item, item_type)


def __main__() -> int:
    if check(Base(), Unrelated):
        return 1
    return 0
