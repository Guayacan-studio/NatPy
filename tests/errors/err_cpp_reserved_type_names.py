# natpy-test: kind=error expect=error
# summary: a class or a PEP 695 type parameter named like a C++ reserved word is rejected -- both are spelled in
#          every type the program writes, so they keep their source spelling (variables, functions and
#          parameters are renamed instead)
# expect-error: class 'new' is named like a reserved word in C++
# expect-error: class 'int64_t' is named like a reserved word in C++
# expect-error: type parameter 'auto' is a reserved word in C++
# expect-error: type parameter 'friend' is a reserved word in C++


class new:
    pass


class int64_t:
    pass


def first[auto](xs: list[auto]) -> auto:
    return xs[0]


class Box[friend]:
    pass
