from __future__ import annotations
from typing import Final

# Mirrors a real game's engine/limits.py::INT_H_MAX -- the constant this
# test's consumer module imports (not declares) and uses bare as a param default.
_COUNT: Final[int] = 42
