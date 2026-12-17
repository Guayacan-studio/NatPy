# natpy-test: kind=error expect=error error-stage=check
# summary: a CPython builtin NatPy lowers as an intrinsic (`abs`, `int`, `pow`, `divmod`, ...) in a call
#          shape none of its intrinsic forms accepts is rejected, never emitted as an unresolved C++ call
# expect-error: 'divmod()' with 1 positional argument and keyword arguments is not supported by NatPy
from __future__ import annotations


def __main__() -> int:
    q = divmod(7, b=2)  # type: ignore[call-arg]
    print(q)
    return 0
