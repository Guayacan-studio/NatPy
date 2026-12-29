# natpy-test: kind=error expect=error error-stage=check
# summary: the 'copy' module has only 'deepcopy': each other name it is asked for is reported where it is imported
# exercises: 05-stdlib/scope-triage.md
# expect-error: NatPy's 'copy' has no 'copy', only 'deepcopy': use the container's own copy() or dataclasses.replace(x)
# expect-error: NatPy's 'copy' has no 'error', only 'deepcopy'
from __future__ import annotations

from copy import copy, error


def __main__() -> int:
    return len("a")
