# natpy-test: kind=error expect=error error-stage=check
# summary: the module attribute spelling is the same intrinsic, so its typecode is checked too
# expect-error: array() unsupported typecode
from __future__ import annotations

import array


def __main__() -> int:
    a = array.array("u", [1])
    return 0
