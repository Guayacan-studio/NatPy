# natpy-test: kind=error expect=error
# summary: a static or class method cannot take the name of a base's instance method (nor the reverse): instance
#          methods dispatch through C++ virtual functions and static ones do not, so a call through the base would
#          never reach the replacement CPython calls
# expect-error: the static method 'f' of class 'B' replaces the instance method 'f' of base class 'A'
# expect-error: the class method 'f' of class 'C' replaces the instance method 'f' of base class 'A'
# expect-error: the instance method 'make' of class 'D' replaces the static method 'make' of base class 'A'


class A:
    def f(self) -> int:
        return 1

    @staticmethod
    def make() -> int:
        return 0


class B(A):
    @staticmethod
    def f() -> int:
        return 2


class C(A):
    @classmethod
    def f(cls) -> int:
        return 3


class D(A):
    def make(self) -> int:
        return 4
