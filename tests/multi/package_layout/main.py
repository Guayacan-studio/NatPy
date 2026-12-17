# Entry module: import a symbol from a nested package via its dotted path.
from __future__ import annotations
from security.auth import TokenManager

tm: TokenManager = TokenManager(3)

def __main__() -> int:
    assert tm.count == 3
    return 0
