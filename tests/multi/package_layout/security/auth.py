# `package_layout`: a module inside a nested package. Its dotted name
# `security.auth` maps to the path `security/auth.py` and the namespace
# `NatPy::security::auth` (modules.md §1).
from __future__ import annotations


class TokenManager:
    count: int

    def __init__(self, count: int) -> None:
        self.count = count
