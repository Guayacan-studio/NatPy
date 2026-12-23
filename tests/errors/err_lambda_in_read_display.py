# natpy-test: kind=error expect=error error-stage=check
# summary: a display that is read where it stands has no slot that types its lambdas
# expect-error: cannot infer the type of a lambda inside a dict literal
# expect-error: 'ident' is generic, so as a value it needs the signature to use it at
# expect-error: cannot infer the type of the lambda ':=' gives 'w'
# expect-error: cannot infer the type of a lambda that is a branch next to another one
# expect-error: a function or lambda has no type of its own to be an 'object'
# expect-error: cannot infer element type of empty list literal '[]'
from __future__ import annotations


def ident[T](x: T) -> T:
    return x


def __main__() -> int:
    for _, z in {"a": (lambda q: q * 2)}.items():
        print(z)
    for f in ((ident if n > 0 else (lambda s: s)) for n in range(2)):
        print(f)
    (a, b), *c = ([], 2), 3, 4
    print(a, b, c)
    if (w := (lambda s: s + 1)) is not None:
        print("w")
    v = (lambda s: s) if len(c) > 0 else (lambda s: s + 1)
    print(v(1))
    held: object = ("l", lambda z: z)
    print(held is None)
    return 0
