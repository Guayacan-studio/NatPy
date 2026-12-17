# natpy-test: kind=error expect=error
# summary: an import following a non-import top-level statement is rejected
#          -- imports must precede every other module-level statement, no
#          late or lazy imports (modules.md §6)
# expect-error: late import
from __future__ import annotations

x: int = 5

import math
