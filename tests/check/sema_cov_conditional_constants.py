# The names a conditional import's condition may read: each line's exact diagnostics (modules.md §9).
from __future__ import annotations

import math
import nonexistent
import os.path
from csv import QUOTE_ALL
from math import pi
from nonexistent import X
from tempfile import rmtree

if QUOTE_ALL > 0:
    import json
if pi:  # ERR 'math.pi' is not an int/bool 'Final' literal constant usable in a conditional import condition
    import json
if rmtree:  # ERR 'shutil.rmtree' is not an int/bool 'Final' literal constant
    import json
if X:  # ERR unknown module 'nonexistent' in a conditional import condition
    import json
if nonexistent.X:  # ERR unknown module 'nonexistent' in a conditional import condition
    import json
if os.path.sep:  # ERR 'os.path.sep' is not an int/bool 'Final' literal constant
    import json
if missing.X:  # ERR 'missing' in a conditional import condition must be a module imported earlier with 'import'
    import json
if os.missing.X:  # ERR 'os.missing' in a conditional import condition must be a module imported earlier
    import json
if not MISSING:  # ERR 'MISSING' in a conditional import condition must be a constant imported earlier
    import json
if MISSING and True:  # ERR 'MISSING' in a conditional import condition must be a constant imported earlier
    import json
if 1 == MISSING:  # ERR 'MISSING' in a conditional import condition must be a constant imported earlier
    import json
