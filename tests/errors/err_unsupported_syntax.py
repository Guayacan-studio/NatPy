# natpy-test: kind=error expect=error error-stage=parse
# summary: syntax NatPy has no lowering for is rejected up front instead of being dropped or rewritten --
#          `match`, every async form (`async def`/`for`/`with`, async comprehensions, `await`), and an
#          import or a class declared inside a function
# exercises: 03-semantics/pattern-matching.md, 03-semantics/dunder-methods.md, 03-semantics/modules.md
# expect-error: 'match' statements are not supported
# expect-error: 'async def' is not supported
# expect-error: 'async for' is not supported
# expect-error: 'async with' is not supported
# expect-error: async comprehensions are not supported
# expect-error: 'await' is not supported
# expect-error: imports are only allowed at module level
# expect-error: a class cannot be declared inside a function
from __future__ import annotations


class Ctx:
    def __enter__(self) -> int:
        return 1

    def __exit__(self, a: object, b: object, c: object) -> None:
        pass


def matcher(x: int) -> int:
    match x:
        case 3:
            return 1
        case _:
            return 0


async def coroutine(xs: list[int]) -> int:
    async with Ctx() as c:
        pass
    async for x in xs:
        pass
    ys = [y async for y in xs]
    return await coroutine(xs)


def local_import() -> float:
    import math
    return math.sqrt(4.0)


def local_class() -> int:
    class Inner:
        v: int

        def __init__(self) -> None:
            self.v = 5

    return Inner().v


def __main__() -> int:
    return 0
