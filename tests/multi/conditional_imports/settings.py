# Part of `conditional_imports`: re-exports a constant through its own conditional import.
from typing import Final
from config import FEATURE

if FEATURE:
    from config import LEVEL
else:
    from config import NEG as LEVEL

MODE: Final = 1
