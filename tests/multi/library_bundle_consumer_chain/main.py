# Fixture for tests/harness/test_library_bundle_chain_e2e.py -- "a consumer
# that uses both": registers bundle A (library_bundle_producer, mypkg.shapes)
# and bundle B (library_bundle_producer_b, pkgb.rect) together via two
# `--lib` flags, since Rectangle's own fields need Point resolved too.
from __future__ import annotations

from mypkg.shapes import Point
from pkgb.rect import Rectangle


def __main__() -> int:
    r: Rectangle = Rectangle(Point(0, 0), Point(3, 4))
    assert r.area() == 12
    print(r.area())
    return 0
