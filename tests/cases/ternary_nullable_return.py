# natpy-test: kind=case expect=run
# summary: a value-producing ternary (`c[0] if c else None`) whose result must fit a
#   NullableRef<T>-shaped function return type -- formerly known-gaps.md #6. Both branches of
#   emit_ifexp's plain (non-narrowed) `?:` path now get wrapped into the function's own
#   NullableRef<T> type explicitly, since C++ has no `?:` common-type rule pairing a bare
#   `Ref<T>`/subclass operand against a raw `nullptr` operand. Matches a real game's
#   presentation_host_node.py `content`/`top_modal` getters, which had been rewritten to an
#   explicit `if len(c) > 0: return c[0]; return None` workaround to avoid this. Also exercises
#   the strict-subclass-upcast shape (a `Modal | None`-returning ternary whose true branch is a
#   `ConfirmModal`), since that upcast path shares codegen with the ordinary `return` statement.
from __future__ import annotations
from test_registry import ITestRegistry


class Modal:
    name: str

    def __init__(self, name: str) -> None:
        self.name = name


class ConfirmModal(Modal):
    confirmed: bool

    def __init__(self, name: str, confirmed: bool) -> None:
        super().__init__(name)
        self.confirmed = confirmed


class Host:
    _stack: list[Modal]

    def __init__(self) -> None:
        self._stack = []

    def push(self, m: Modal) -> None:
        self._stack.append(m)

    @property
    def top_modal(self) -> Modal | None:
        c = self._stack
        return c[0] if c else None


def top_confirm_modal(stack: list[ConfirmModal]) -> Modal | None:
    return stack[0] if stack else None


def test_ternary_nullable_return_property_getter() -> None:
    h = Host()
    assert h.top_modal is None
    h.push(Modal("a"))
    top = h.top_modal
    assert top is not None
    assert top.name == "a"


def test_ternary_nullable_return_subclass_upcast() -> None:
    empty: list[ConfirmModal] = []
    assert top_confirm_modal(empty) is None
    filled: list[ConfirmModal] = [ConfirmModal("b", True)]
    top = top_confirm_modal(filled)
    assert top is not None
    assert top.name == "b"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_ternary_nullable_return_property_getter,
                              test_ternary_nullable_return_property_getter.__name__)
    registry.add_test_method(test_ternary_nullable_return_subclass_upcast,
                              test_ternary_nullable_return_subclass_upcast.__name__)
