# natpy-test: kind=error expect=error
# summary: the builtin containers, str, bytes and bytearray are final (collections.md §4a) -- subclassing
#   any of them, bare, subscripted or module-qualified, is a compile-time error naming the composition remedy
# expect-error: class 'L' cannot inherit from 'list'
# expect-error: class 'BareL' cannot inherit from 'list'
# expect-error: class 'D' cannot inherit from 'dict'
# expect-error: class 'O' cannot inherit from 'OrderedDict'
# expect-error: class 'QO' cannot inherit from 'OrderedDict'
# expect-error: class 'S' cannot inherit from 'set'
# expect-error: class 'F' cannot inherit from 'frozenset'
# expect-error: class 'T' cannot inherit from 'tuple'
# expect-error: class 'Text' cannot inherit from 'str'
# expect-error: class 'B' cannot inherit from 'bytes'
# expect-error: class 'BA' cannot inherit from 'bytearray'
# expect-error: hold a 'list' field instead
from __future__ import annotations

import collections
from collections import OrderedDict


class L(list[int]):
    pass


class BareL(list):
    pass


class D(dict[str, int]):
    pass


class O(OrderedDict[str, int]):
    pass


class QO(collections.OrderedDict[str, int]):
    pass


class S(set[int]):
    pass


class F(frozenset[int]):
    pass


class T(tuple[int, ...]):
    pass


class Text(str):
    pass


class B(bytes):
    pass


class BA(bytearray):
    pass
