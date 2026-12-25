# natpy-test: kind=error expect=error
# summary: the options and the functions @lru_cache takes
# expect-error: @lru_cache on 'static': only a plain function or instance method can be cached (no static/class/property/overload/abstract or custom decorator)
# expect-error: @lru_cache on 'typed': maxsize must be an int literal >= 0 or None, and `typed` may only be False
from __future__ import annotations

from functools import lru_cache


@lru_cache(typed=True)
def typed(x: int) -> int:
    return x


class Holder:
    @staticmethod
    @lru_cache
    def static(x: int) -> int:
        return x


def __main__() -> int:
    return 0
