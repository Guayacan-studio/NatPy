# natpy-test: kind=error expect=error
# summary: an import of a module nothing provides is reported at the import, also in the arm a conditional import selects
# expect-error: unknown module 'nonexistent_module' imported by 'err_sema_cov_unknown_module'
# expect-error: unknown module 'selected_module' imported by 'err_sema_cov_unknown_module'
from __future__ import annotations

import nonexistent_module

if not False:
    from selected_module import x


def __main__() -> int:
    return 0
