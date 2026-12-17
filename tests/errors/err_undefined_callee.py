# natpy-test: kind=error expect=error error-stage=check
# summary: calling a name bound nowhere is a NameError-style diagnostic
# expect-error: name 'no_such_function' is not defined
from __future__ import annotations




def __main__() -> int:
    x = no_such_function(1)
    return 0
