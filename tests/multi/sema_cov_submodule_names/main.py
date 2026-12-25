# Entry module: `pkg` re-exports the function `tool`, so `from pkg import tool` is that and not the module `pkg.tool`;
# `helper` is the package's function though a module `pkg.helper` stands beside it.
from __future__ import annotations

import pkg
from pkg import helper, tool


def __main__() -> int:
    assert tool() == "function"
    assert helper() == "of the package" and pkg.helper() == "of the package"
    return 0
