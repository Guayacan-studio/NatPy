# natpy-test: kind=error expect=error error-stage=check
# natpy-flags: --no-stdlib
# summary: without the stdlib there are no builtin classes: each construction or method of one is a diagnostic, never a
#   crash or C++ that names a class nobody declares
# exercises: 05-stdlib/module-resolution.md, cli.md
# expect-error: name 'tuple' is not defined
# expect-error: 'list()' with 1 positional argument is not supported by NatPy
# expect-error: 'set()' with 1 positional argument is not supported by NatPy
# expect-error: 'range()' with 1 positional argument is not supported by NatPy
# expect-error: 'int' object has no attribute 'bit_length'
from __future__ import annotations


def __main__() -> int:
    a = tuple([1])
    b = list([1])
    c = set([1])
    d = range(3)
    e = (5).bit_length()
    return 0
