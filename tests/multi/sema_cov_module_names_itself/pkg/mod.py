# Imports a sibling by its full name, which binds `pkg`, and reaches itself through it.
import pkg.other


def one() -> int:
    return 1


def two() -> int:
    return pkg.mod.one() + pkg.other.one()
