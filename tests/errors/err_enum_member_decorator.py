# natpy-test: kind=error expect=error
# summary: @enum.member/@enum.nonmember/@verify/@global_enum are unsupported
#   enum decorators
# expect-error: unsupported enum decorator
from __future__ import annotations
import enum
from enum import Enum


@enum.verify
class Color(Enum):
    RED = "red"
    GREEN = "green"
