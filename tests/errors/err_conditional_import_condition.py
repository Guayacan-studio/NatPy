# natpy-test: kind=error expect=error
# summary: a conditional import condition may not call functions or do arithmetic (modules.md §9)
# expect-error: unsupported expression in a conditional import condition
if len("ab") + 1 > 2:
    import math


def __main__() -> int:
    return 0
