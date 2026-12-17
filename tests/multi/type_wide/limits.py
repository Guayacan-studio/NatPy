# `type_wide`: a small module reached only transitively. `leaf` imports the
# `circle_area` function from here, but `main` never imports `limits` directly
# -- so `Circle.area()` using it proves the transitive import/init chain ran.
from __future__ import annotations


def circle_area(radius: float) -> float:
    return 3.0 * radius * radius
