# natpy-test: kind=error expect=error
# summary: only a docstring may stand first in a module without declaring anything
# expect-error: statement of kind 'Expr' is not allowed at module top level
print("a")


def __main__() -> int:
    return 0
