# `diamond`: right arm; imports the shared base.
from __future__ import annotations
from base import Base


def right_make() -> Base:
    return Base(2)
