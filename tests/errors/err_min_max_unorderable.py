# natpy-test: kind=error expect=error error-stage=check
# summary: min()/max() of elements with no '<', directly, inside a tuple or as a key's result, and default=None
# exercises: 05-stdlib/builtins.md
# expect-error: '<' not supported between instances of 'Plain' and 'Plain': min() compares the elements themselves
# expect-error: '<' not supported between instances of 'Plain' and 'Plain': max() compares the elements themselves
# expect-error: '<' not supported between instances of 'Plain' and 'Plain': max() compares the results of its key
# expect-error: 'default=None' is not supported by max()
from __future__ import annotations


class Plain:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n


def __main__() -> int:
    objs = [Plain(1)]
    print(min(objs).n)
    print(max([(1, Plain(2))])[0])
    print(max([1, 2], key=lambda i: Plain(i)))
    print(max([1], default=None))
    return 0
