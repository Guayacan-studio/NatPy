# natpy-test: kind=error expect=error
# summary: what `__emit_cpp__` arguments and options reject
# expect-error: names the local variable 'other', which is not among its arguments
# expect-error: __emit_cpp__() argument 'register' is a reserved word or a macro in C++
# expect-error: takes its C++ arguments by name, not from a '**' mapping
# expect-error: 'stores' and 'nothrow' take a literal True or False
# expect-error: __emit_cpp__() argument 'data' may be None; narrow it before passing its buffer
# expect-error: __emit_cpp__() argument 'flags' is a list[bool], which has no contiguous buffer
# expect-error: __emit_cpp__() argument 'nothing' has no value C++ can read
from __future__ import annotations

from natpy import __emit_cpp__


def glue(n: int, other: int, data: bytes | None, flags: list[bool], more: dict[str, int], quiet: bool) -> int:
    __emit_cpp__("(void)data;", data=data)
    __emit_cpp__("(void)flags;", flags=flags)
    __emit_cpp__("(void)nothing;", nothing=None)
    __emit_cpp__("(void)register;", register=n)
    __emit_cpp__("f();", **more)
    __emit_cpp__("f();", stores=quiet)
    return __emit_cpp__[int]("n + other", n=n)


def __main__() -> int:
    return glue(1, 2, None, [], {}, True)
