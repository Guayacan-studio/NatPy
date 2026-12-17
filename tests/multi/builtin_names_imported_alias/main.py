from __future__ import annotations

import alias_len
import alias_len_bound
import alias_list
import alias_range
import alias_tuple_len


def __main__() -> int:
    print(alias_len.grows_then_reads())
    print(alias_len_bound.bound_in_loop([1, 2, 3]), alias_len_bound.bound_hoisted([1, 2, 3]))
    print(alias_tuple_len.over_tuple((1, 2, 3)))
    print(alias_range.indexes([1, 2, 3]))
    print(alias_list.report())
    return 0
