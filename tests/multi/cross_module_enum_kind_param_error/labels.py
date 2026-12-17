from __future__ import annotations
from kinds import Mode


# A concrete erased enum parameter: the .ntpi carries `Mode`'s own identity, so
# the one-way conversion rule is enforced on the importing side too.
def label(m: Mode) -> str:
    return m.value + "!"
