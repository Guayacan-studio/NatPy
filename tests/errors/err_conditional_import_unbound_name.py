# natpy-test: kind=error expect=error
# summary: a conditional import condition name must be a constant imported earlier (modules.md §9)
# expect-error: must be a constant imported earlier
if ENABLED:
    import math


def __main__() -> int:
    return 0
