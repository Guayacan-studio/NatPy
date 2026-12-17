# natpy-test: kind=error expect=error error-stage=check
# summary: `C.x = v` for an instance attribute with a class-body value would change what every instance without its own x reads -- rejected, with the ClassVar spelling suggested
# expect-error: is an instance attribute: assigning it on the class is not supported
from __future__ import annotations


class Config:
    timeout: int = 30


def __main__() -> int:
    Config.timeout = 5
    return Config().timeout
