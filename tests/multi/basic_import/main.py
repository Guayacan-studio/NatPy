# Entry module of `basic_import`: `import core_math` and use its type by
# fully-qualified name (no alias), per modules.md §1.
from __future__ import annotations
import core_math

t: core_math.Token = core_math.Token(42)

def __main__() -> int:
    assert t.id == 42
    return 0
