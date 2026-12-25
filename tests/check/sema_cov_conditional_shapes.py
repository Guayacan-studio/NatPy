# The shapes a conditional import's condition may have: each line's exact diagnostics (modules.md §9).
from __future__ import annotations

import os.path
from sys import maxsize

if ~3:  # ERR unsupported expression in a conditional import condition
    import math
if maxsize is 3:  # ERR unsupported expression in a conditional import condition
    import math
if -maxsize == 3:  # ERR unsupported expression in a conditional import condition
    import math
if 1.5 and True:  # ERR unsupported expression in a conditional import condition
    import math
if not None:  # ERR unsupported expression in a conditional import condition
    import math
if os.path.x[3]:  # ERR unsupported expression in a conditional import condition
    import math
if os.f().x:  # ERR unsupported expression in a conditional import condition
    import math
if True:
    from natpy import value_type  # ERR 'natpy' cannot be imported inside a conditional import block
    import math, natpy  # ERR 'natpy' cannot be imported inside a conditional import block
from .... import far  # ERR relative import beyond the top-level package
