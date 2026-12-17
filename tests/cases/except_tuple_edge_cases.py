# natpy-test: kind=case expect=run
# summary: `except (A, B)` edge cases -- repeated members, a base with its subclass, the raised class (not the clause's) through type(e)/e.__class__/isinstance, a handler body with its own try/finally and a jump, a tuple handler in a loop whose handler body `continue`s or `break`s, and one under a try with else/finally
# exercises: 02-runtime-library/exceptions.md §2

from __future__ import annotations
from test_registry import ITestRegistry


class Base(Exception):
    pass


class Derived(Base):
    pass


class Other(Exception):
    pass


def raiser(n: int) -> None:
    if n == 0:
        raise Base("base")
    if n == 1:
        raise Derived("derived")
    if n == 2:
        raise Other("other")
    if n == 3:
        raise KeyError("key")


def repeated(n: int) -> str:
    try:
        raiser(n)
    except (Base, Base, Other) as e:
        return "hit:" + str(e)
    return "none"


def base_and_derived(n: int) -> str:
    try:
        raiser(n)
    except (Base, Derived) as e:
        return "bd:" + str(e)
    except Other:
        return "other"
    return "none"


def caught_class(n: int) -> str:
    try:
        raiser(n)
    except (Derived, Other) as e:
        if isinstance(e, Derived):
            return "derived"
        return "other:" + str(e)
    return "none"


def which_type(n: int) -> bool:
    try:
        raiser(n)
    except (Derived, Other) as e:
        return type(e) is Derived
    return False


def raised_class_via_base_clause(n: int) -> str:
    # A clause naming a base class catches a subclass instance; `type(e)` and `e.__class__` are the class
    # that was raised, as in CPython, not the class the clause names.
    try:
        raiser(n)
    except (Base, Other) as e:
        return type(e).__name__ + ":" + e.__class__.__name__ + ":" + str(type(e) is Derived) + str(e.__class__ is Base)
    return "none"


def raised_class_via_single_base_clause(n: int) -> str:
    try:
        raiser(n)
    except Base as e:
        return type(e).__name__ + ":" + str(type(e) is Derived) + str(e.__class__ is Derived) + str(isinstance(e, Derived))
    except Other as e:
        return type(e).__name__
    return "none"


def nested_try_with_jumps(n: int) -> list[str]:
    log: list[str] = []
    for i in range(n):
        try:
            raiser(1 + (i % 2))
        except (Derived, Other):
            try:
                if i == 1:
                    continue
                log.append("body" + str(i))
            finally:
                log.append("fin" + str(i))
            if i == 2:
                break
        log.append("after" + str(i))
    return log


def with_else_and_finally(n: int) -> str:
    out = ""
    try:
        try:
            raiser(n)
        except (Derived, Other):
            out += "h"
        else:
            out += "e"
        finally:
            out += "f"
    except (Base, KeyError):
        out += "o"
    return out


def across_handlers(n: int) -> str:
    # The same class in two handlers (a tuple member and a single class): the second is unreachable.
    try:
        raiser(n)
    except (Base, Other):
        return "first"
    except Base:
        return "second"
    except Other:
        return "third"
    except KeyError:
        return "key"
    return "none"


def test_same_class_in_several_handlers() -> None:
    assert across_handlers(0) == "first"
    assert across_handlers(1) == "first"
    assert across_handlers(2) == "first"
    assert across_handlers(3) == "key"
    assert across_handlers(4) == "none"


def test_repeated_member() -> None:
    assert repeated(0) == "hit:base"
    assert repeated(2) == "hit:other"
    assert repeated(4) == "none"


def test_base_and_derived_member() -> None:
    assert base_and_derived(0) == "bd:base"
    assert base_and_derived(1) == "bd:derived"
    assert base_and_derived(2) == "other"


def test_caught_class_is_visible() -> None:
    assert caught_class(1) == "derived"
    assert caught_class(2) == "other:other"
    assert which_type(1)
    assert not which_type(2)


def test_raised_class_not_clause_class() -> None:
    assert raised_class_via_base_clause(1) == "Derived:Derived:TrueFalse"
    assert raised_class_via_base_clause(0) == "Base:Base:FalseTrue"
    assert raised_class_via_base_clause(2) == "Other:Other:FalseFalse"
    assert raised_class_via_single_base_clause(1) == "Derived:TrueTrueTrue"
    assert raised_class_via_single_base_clause(0) == "Base:FalseFalseFalse"
    assert raised_class_via_single_base_clause(2) == "Other"


def test_handler_body_with_try_finally_and_jumps() -> None:
    assert nested_try_with_jumps(5) == ["body0", "fin0", "after0", "fin1", "body2", "fin2"]


def test_tuple_handler_with_else_and_finally_around_it() -> None:
    assert with_else_and_finally(1) == "hf"
    assert with_else_and_finally(4) == "ef"
    assert with_else_and_finally(0) == "fo"
    assert with_else_and_finally(3) == "fo"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_same_class_in_several_handlers, test_same_class_in_several_handlers.__name__)
    registry.add_test_method(test_repeated_member, test_repeated_member.__name__)
    registry.add_test_method(test_base_and_derived_member, test_base_and_derived_member.__name__)
    registry.add_test_method(test_caught_class_is_visible, test_caught_class_is_visible.__name__)
    registry.add_test_method(test_raised_class_not_clause_class, test_raised_class_not_clause_class.__name__)
    registry.add_test_method(test_handler_body_with_try_finally_and_jumps, test_handler_body_with_try_finally_and_jumps.__name__)
    registry.add_test_method(test_tuple_handler_with_else_and_finally_around_it, test_tuple_handler_with_else_and_finally_around_it.__name__)
