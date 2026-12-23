# natpy-test: kind=error expect=error
# summary: a field() option NatPy does not implement is rejected, not ignored
# expect-error: field() option 'kw_only' on 'Bag.count' is not supported
from __future__ import annotations
from dataclasses import dataclass, field


@dataclass
class Bag:
    count: int = field(default=0, kw_only=True)
