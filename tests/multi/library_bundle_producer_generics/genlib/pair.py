# Fixture for tests/harness/test_library_bundle_generics_kwonly_e2e.py --
# exercises PEP 695 generics combined with keyword-only parameters (the `*`
# marker, functions-and-calls.md's keyword-only-parameter section; see
# known-gaps.md #5 for the two narrow shapes still excluded) across a
# --emit library / --lib bundle boundary. generics.md §2/§4 and
# library-bundles.md §2 both document that a generic class's/function's
# body ships as inline header source, never precompiled object code --
# this fixture is the regression test proving that source actually reaches
# a real consumer and correctly instantiates/compiles/runs there, for every
# keyword-only-bundling shape the compiler supports: a generic free
# function (required kwonly param referencing its own type parameter), a
# method using only its class's own type parameter, and a generic method
# (its own extra type parameter) on that same generic class. Built with
# `--emit library` and consumed by library_bundle_consumer_generics/main.py
# via `--lib`, never by natpy-test.toml/run_tests.py directly (this
# directory deliberately has no natpy-test.toml, so the ordinary multi/
# harness discovery in run_tests.py skips it) -- same convention as
# library_bundle_producer/mypkg/shapes.py.
from __future__ import annotations


def make_pair[T](first: T, *, second: T) -> tuple[T, T]:
    return (first, second)


class Box[T]:
    value: T

    def __init__(self, value: T) -> None:
        self.value = value

    def combine(self, *, extra: T, factor: int = 1) -> T:
        return self.value

    def zip_with[U](self, *, other: U) -> tuple[T, U]:
        return (self.value, other)


# Generic static and class methods, called through an instance of a class that another project may derive from.
class Echo:
    @staticmethod
    def same[T](a: T) -> T:
        return a

    @classmethod
    def also[T](cls, a: T) -> T:
        return a


def echoed(e: Echo) -> int:
    return e.same(1) + e.also(2)
