# Fixture for tests/harness/test_library_bundle_chain_e2e.py -- a "library
# consumer that produces another library": this module imports mypkg.shapes
# via a `--lib` bundle (library_bundle_producer's own output, built and
# registered before this producer runs), and is itself built with `--emit
# library`. Never given a natpy-test.toml, so run_tests.py's own multi/
# discovery skips it, same as library_bundle_producer/.
from __future__ import annotations

from mypkg.shapes import Point


class Rectangle:
    top_left: Point
    bottom_right: Point

    def __init__(self, top_left: Point, bottom_right: Point) -> None:
        self.top_left = top_left
        self.bottom_right = bottom_right

    def area(self) -> int:
        width: int = self.bottom_right.x - self.top_left.x
        height: int = self.bottom_right.y - self.top_left.y
        return width * height
