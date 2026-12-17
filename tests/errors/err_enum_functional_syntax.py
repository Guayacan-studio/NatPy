# natpy-test: kind=error expect=error
# summary: functional (call-style) enum syntax is not supported -- module top
#   level requires an annotated declaration, so this is already rejected by
#   the general "module top level is declarations-only" rule (modules.md §6)
# expect-error: annotation
from __future__ import annotations
from enum import Enum

Color = Enum('Color', ['RED', 'GREEN', 'BLUE'])
