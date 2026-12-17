# natpy-test: kind=error expect=error
# summary: a conditional import block after a declaration is a late import (modules.md §9)
# expect-error: late import: a conditional import block
x: int = 5

if True:
    import math


def __main__() -> int:
    return 0
