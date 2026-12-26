# The bare name `pkg.mod.<name>` would be read as is bound in a function or a comprehension of the module, is
# missing, or is stored to: it is left as written, and reported.
import pkg.other

total: int = 0


def by_parameter() -> int:
    return 1


def by_local() -> int:
    return 1


def by_nested() -> int:
    return 1


def by_item() -> int:
    return 1


def one(by_parameter: int) -> int:
    return pkg.mod.by_parameter()


def two() -> int:
    by_local = 2
    return pkg.mod.by_local() + by_local


def three() -> int:
    def by_nested() -> int:
        return 3
    return pkg.mod.by_nested() + by_nested()


def four() -> int:
    return sum([pkg.mod.by_item() for by_item in [1]])


def five() -> int:
    return pkg.mod.missing()


def six() -> None:
    pkg.mod.total = 7
