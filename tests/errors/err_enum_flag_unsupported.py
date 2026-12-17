# natpy-test: kind=error expect=error
# summary: enum.Flag is not supported
# expect-error: Flag
from __future__ import annotations
from enum import Flag


class Perm(Flag):
    READ = 1
    WRITE = 2
