# natpy-test: kind=error expect=error
# summary: a function parameter without a type annotation is rejected
# expect-error: annotation
from __future__ import annotations


# Local variables can be inferred from their initializer, but a parameter type
# cannot be inferred (the signature is the cross-module interface), so an
# unannotated parameter is a strict-typing error.
def f(x) -> int:
    return x + 1
