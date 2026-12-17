# natpy-test: kind=error expect=error
# summary: enum.IntFlag is not supported
# expect-error: Flag
# expect-error: declare an IntEnum with power-of-two literals
from __future__ import annotations
from enum import IntFlag


class Perm(IntFlag):
    READ = 1
    WRITE = 2
