# natpy-test: kind=error expect=error error-stage=resolve
# summary: __init_subclass__ (and the other dunders CPython calls only from its dynamic class-creation, attribute-lookup and pickle machinery) would never be called -- rejected rather than silently ignored
# expect-error: 'Plugin.__init_subclass__' would never be called
from __future__ import annotations


class Plugin:
    def __init_subclass__(cls) -> None:
        print("registered")


class Alpha(Plugin):
    pass


def __main__() -> int:
    return 0
