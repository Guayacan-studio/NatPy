# natpy-test: kind=case expect=check
# natpy-flags: --emit library --lib-name sema_cov_static_methods
# summary: a class of a library, which others may derive from, calls its generic static methods through an instance as they are
from __future__ import annotations


class Base:
    @staticmethod
    def same[T](a: T) -> T:
        return a

    @classmethod
    def also[T](cls, a: T) -> T:
        return a


def called(b: Base) -> int:
    return b.same(1) + b.also(2)
