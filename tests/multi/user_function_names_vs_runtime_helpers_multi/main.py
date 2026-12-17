from __future__ import annotations
from helpers import Base, Derived
from helpers import unwrap
from helpers import is_none
from helpers import box
from helpers import unbox
from helpers import to_object
from helpers import make_ref
from helpers import make_init
from helpers import downcast_ref
from helpers import late_init_value
from helpers import variance_convert
from helpers import reversed_fallback
from helpers import normalize_slice
from helpers import normalize_and_check_index
from helpers import bound_method_trampoline
from helpers import make_bound_method_thunk
from helpers import set_storage_begin
from helpers import set_storage_end
from helpers import downcast_nullable_ref


def generic_fn[T](item: T, d: Derived) -> int:
    return unwrap(d) + is_none(d) + box(d) + unbox(d) + to_object(d) + make_ref(d) + make_init(d) + downcast_ref(d) + late_init_value(d) + variance_convert(d) + reversed_fallback(d) + normalize_slice(d) + normalize_and_check_index(d) + bound_method_trampoline(d) + make_bound_method_thunk(d) + set_storage_begin(d) + set_storage_end(d) + downcast_nullable_ref(d)


class Holder[T]:
    item: T

    def __init__(self, item: T) -> None:
        self.item = item

    def run(self, d: Derived) -> int:
        return unwrap(d) + is_none(d) + box(d) + unbox(d) + to_object(d) + make_ref(d) + make_init(d) + downcast_ref(d) + late_init_value(d) + variance_convert(d) + reversed_fallback(d) + normalize_slice(d) + normalize_and_check_index(d) + bound_method_trampoline(d) + make_bound_method_thunk(d) + set_storage_begin(d) + set_storage_end(d) + downcast_nullable_ref(d)


def __main__() -> int:
    d = Derived(7)
    assert generic_fn(1, d) == 379
    assert generic_fn("s", d) == 379
    assert Holder[int](3).run(d) == 379
    return 0
