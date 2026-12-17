# natpy-test: kind=error expect=error
# summary: a module-level conditional import block may hold only imports (modules.md §9)
# expect-error: is not allowed in a module-level conditional import block
if True:
    import math
    x: int = 1


def __main__() -> int:
    return 0
