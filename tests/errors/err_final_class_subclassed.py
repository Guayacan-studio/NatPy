# natpy-test: kind=error expect=error
# summary: subclassing a @final class is a compile-time error
# expect-error: final
from __future__ import annotations
from typing import final


@final
class Base:
    pass


class Derived(Base):
    pass
