# Exception classes defined in another module.
from __future__ import annotations


class NetError(Exception):
    code: int

    def __init__(self, code: int) -> None:
        super().__init__("net")
        self.code = code


class DiskError(Exception):
    pass


class NetTimeout(NetError):
    pass
