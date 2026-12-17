# `diamond`: left arm; imports the shared base.
from __future__ import annotations
from base import Base


def left_make() -> Base:
    return Base(1)
