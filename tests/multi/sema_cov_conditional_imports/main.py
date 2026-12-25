# Entry module: each condition selects the arm that exists; the other names a module that does not.
from __future__ import annotations

import pkg.flags
import pkg.flags as flags
import relay
from csv import QUOTE_ALL, QUOTE_MINIMAL
from relay import LEVEL

if pkg.flags.ON and flags.LEVEL != 3:
    from arms import a
else:
    from missing import a
if 1 != 2 and not (1 == 2) and 3 > 2 and 2 >= 2 and not 0:
    from arms import b
else:
    from missing import b
if False or LEVEL >= 2:
    from arms import c
else:
    from missing import c
if (True or 3) and not (False and 3):
    from arms import d
else:
    from missing import d
if QUOTE_ALL > QUOTE_MINIMAL >= 1:
    from missing import e
elif relay.LEVEL <= 1:
    from missing import e
else:
    from arms import e
if False:
    import missing


def __main__() -> int:
    assert a() + b() + c() + d() + e() == "abcde"
    return 0
