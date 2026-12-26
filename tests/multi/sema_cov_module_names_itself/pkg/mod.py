# Imports a sibling by its full name, which binds `pkg`, and reaches itself through it.
import pkg.other


def one() -> int:
    return 1


def two() -> int:
    ones = [pkg.mod.one, pkg.other.one]
    return pkg.mod.one() + ones[1]()
