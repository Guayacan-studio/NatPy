# natpy-test: kind=error expect=error
# summary: `None in c`, with a `__contains__` whose parameter is a non-nullable `object`, is rejected like None passed
#          to any non-nullable parameter
# expect-error: None cannot be tested for in 'Bag': its '__contains__' takes a non-nullable 'object'
from __future__ import annotations


class Bag:
    def __contains__(self, o: object) -> bool:
        return True


def __main__() -> int:
    print(None in Bag())
    return 0
