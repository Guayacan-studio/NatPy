# natpy-test: kind=error expect=error
# summary: array.array is final (collections.md §4a), like bytes/bytearray -- its element store is the native
#   non-virtual `setitem`, so subclassing it, subscripted or module-qualified, is a compile-time error
# expect-error: class 'IntBuf' cannot inherit from 'array', which is marked @final
# expect-error: class 'FloatBuf' cannot inherit from 'array', which is marked @final
from __future__ import annotations

import array as array_module
from array import array


class IntBuf(array[int]):
    pass


class FloatBuf(array_module.array[float]):
    pass
