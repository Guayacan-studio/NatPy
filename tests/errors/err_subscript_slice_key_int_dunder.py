# natpy-test: kind=error expect=error error-stage=check
# summary: slice syntax on a user class whose __getitem__ only accepts an int key is rejected with a
#   diagnostic naming the mismatched key parameter (the key is the dunder's first argument)
# expect-error: subscript key of type 'slice' does not match
from __future__ import annotations


class Row:
    cells: list[int]

    def __init__(self) -> None:
        self.cells = [1, 2, 3]

    def __getitem__(self, i: int) -> int:
        return self.cells[i]


def __main__() -> int:
    r = Row()
    print(r[0:2])
    return 0
