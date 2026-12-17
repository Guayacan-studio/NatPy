from __future__ import annotations


class Base:
    tag: int

    def __init__(self, tag: int) -> None:
        self.tag = tag


class Derived(Base):
    pass


def unwrap(b: Base) -> int:
    return b.tag + 1


def is_none(b: Base) -> int:
    return b.tag + 2


def box(b: Base) -> int:
    return b.tag + 3


def unbox(b: Base) -> int:
    return b.tag + 4


def to_object(b: Base) -> int:
    return b.tag + 5


def make_ref(b: Base) -> int:
    return b.tag + 6


def make_init(b: Base) -> int:
    return b.tag + 7


def downcast_ref(b: Base) -> int:
    return b.tag + 8


def late_init_value(b: Base) -> int:
    return b.tag + 9


def variance_convert(b: Base) -> int:
    return b.tag + 10


def reversed_fallback(b: Base) -> int:
    return b.tag + 11


def normalize_slice(b: Base) -> int:
    return b.tag + 12


def normalize_and_check_index(b: Base) -> int:
    return b.tag + 13


def bound_method_trampoline(b: Base) -> int:
    return b.tag + 14


def make_bound_method_thunk(b: Base) -> int:
    return b.tag + 15


def set_storage_begin(b: Base) -> int:
    return b.tag + 16


def set_storage_end(b: Base) -> int:
    return b.tag + 17


def downcast_nullable_ref(b: Base | None) -> int:
    if b is None:
        return -1
    return b.tag + 100
