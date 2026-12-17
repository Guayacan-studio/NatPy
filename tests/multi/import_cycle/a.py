# `import_cycle` (NEGATIVE): module `a` imports `b`, and `b` imports `a`. In v1
# NatPy rejects import cycles during import-graph assembly (pipeline S3), because
# the `import` -> `#include` lowering cannot express a header cycle.
from __future__ import annotations
from b import b_value


def a_value() -> int:
    return b_value() + 1
