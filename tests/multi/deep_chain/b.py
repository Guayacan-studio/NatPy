# `deep_chain`: a factory over `c` (which itself depends on `d`).
from __future__ import annotations
from c import C


def make_c(v: int) -> C:
    return C(v)
