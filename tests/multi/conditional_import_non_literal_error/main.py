# Entry module of `conditional_import_non_literal_error`.
from config import LEVEL

if LEVEL == 2:
    import math


def __main__() -> int:
    return 0
