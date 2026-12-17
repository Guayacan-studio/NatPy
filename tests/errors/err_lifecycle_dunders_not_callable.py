# natpy-test: kind=error expect=error
# summary: `__init__` is not callable on an existing object (dunder-methods.md §1): it runs once, as part of
#   constructing an object, and `super().__init__(...)` is the one spelling that reaches it. A reference class's own
#   `__del__` stays an ordinary, callable method.
# exercises: 03-semantics/dunder-methods.md §1, 01-type-system/classes-inheritance.md §4a
# expect-error: not callable
class Resource:
    size: int

    def __init__(self, size: int) -> None:
        self.size = size

    def __del__(self) -> None:
        pass


def __main__() -> int:
    r = Resource(1)
    r.__del__()
    r.__init__(2)
    return 0
