# natpy-test: kind=error expect=error error-stage=check
# summary: every field is declared in the class body (classes-inheritance.md §4b) -- assigning an
#   undeclared attribute in __init__ never declares it and is a compile error stating the rule
# exercises: 01-type-system/classes-inheritance.md §4b
# expect-error: 'C' declares no field 'total' -- declare 'total: T' in the class body (classes-inheritance.md §4b)


class C:
    n: int

    def __init__(self, n: int) -> None:
        self.n = n
        self.total = 0


def __main__() -> int:
    print(C(1).n)
    return 0
