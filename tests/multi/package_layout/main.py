# Entry module: import a symbol from a nested package via its dotted path, and a package whose relative
# imports name modules that also exist at the top level.
from __future__ import annotations
import area
import shapes
from security.auth import TokenManager
from shapes import sides
from shapes.util.names import sides_text

tm: TokenManager = TokenManager(3)

def __main__() -> int:
    assert tm.count == 3
    assert area.origin() == "area"
    assert shapes.describe() == "shapes.area 4"
    assert sides_text() == "4" and sides.count() == 4
    return 0
