# A bare `Final` takes the type of its initializer, which a lambda of untyped parameters does not have.
from __future__ import annotations

from typing import Final

IDENTITY: Final = lambda q: q  # ERR cannot infer the type of bare 'Final' variable 'IDENTITY' from its initializer -- annotate it 'Final[T]'


def __main__() -> int:
    return 0
