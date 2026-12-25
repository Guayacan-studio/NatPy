# natpy-test: kind=error expect=error
# summary: a method of a native container takes the arguments primitives.md §3 lists, no more and no fewer
# expect-error: 'vector.push_back' takes 1 argument, 2 given
# expect-error: 'vector.push_back' takes 1 argument, 0 given
# expect-error: 'vector.size' takes 0 arguments, 1 given
# expect-error: 'vector.__getitem__' takes 1 argument, 2 given
# expect-error: 'vector.__setitem__' takes 2 arguments, 1 given
# expect-error: 'vector_iterator.__add__' takes 1 argument, 0 given
# expect-error: 'unordered_map.insert' takes 2 arguments, 1 given
# expect-error: 'unordered_set.insert' takes 1 argument, 0 given
from __future__ import annotations

from cython.libcpp import unordered_map, unordered_set, vector


def __main__() -> int:
    v: vector[int] = vector[int]()
    v.push_back(1, 2)
    v.push_back()
    v.size(1)
    v.__getitem__(0, 1)
    v.__setitem__(0)
    v.begin().__add__()
    m: unordered_map[int, int] = unordered_map[int, int]()
    m.insert(1)
    s: unordered_set[int] = unordered_set[int]()
    s.insert()
    return 0
