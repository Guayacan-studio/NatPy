# Names itself through its package.
import pkg


def four() -> int:
    return 4


def own() -> int:
    return pkg.user.four()
