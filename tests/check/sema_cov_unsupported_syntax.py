# Syntax NatPy rejects before anything else: each line's exact diagnostics.
from __future__ import annotations


class Imports:
    import math  # ERR imports are only allowed at module level
