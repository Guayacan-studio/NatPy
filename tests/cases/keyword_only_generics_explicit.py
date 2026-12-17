# natpy-test: kind=native-only expect=run
# summary: explicit call-site type instantiation (`f[T](...)`,
#   known-gaps.md gap #2/generics.md §5) combined with keyword-only
#   arguments -- the companion of keyword_only_generics.py's *inferred*-call
#   coverage for the same underlying feature (formerly known-gaps.md gap #6,
#   now closed -- see known-gaps.md #5 for the narrow residual case).
#   `f[int](...)` isn't valid against a real CPython `function` object (no
#   `__getitem__`), so this is `kind=native-only` rather than a differential
#   `kind=case` -- same precedent as explicit_generics.py.
# exercises: 01-type-system/generics.md §5; 03-semantics/functions-and-
#   calls.md's keyword-only-parameter section; src/codegen/emit_source.cpp's
#   explicit-call-site-generics branch (the `node.annotations.
#   explicit_call_type_args` handling in emit_call) now threading a real
#   `kwonly_call_struct_type` result through instead of a hardcoded ""

def make_pair[T](first: T, *, second: T) -> tuple[T, T]:
    return (first, second)


def test_explicit_call_site_generic_with_required_kwonly() -> None:
    p1: tuple[int, int] = make_pair[int](1, second=2)
    p2: tuple[str, str] = make_pair[str]("a", second="b")
    assert p1 == (1, 2)
    assert p2 == ("a", "b")


def __main__() -> int:
    test_explicit_call_site_generic_with_required_kwonly()
    return 0
