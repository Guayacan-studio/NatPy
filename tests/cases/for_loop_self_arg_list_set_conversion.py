# natpy-test: kind=case expect=run
# summary: a for-loop whose iterable is an inline list(self.<set-field>) conversion passes self correctly as a Ref<T> call argument inside the loop body
# exercises: value-vs-reference.md, functions-and-calls.md, control-flow.md

from __future__ import annotations
from test_registry import ITestRegistry


class IGroup:

    def remove(self, sprite: ISprite) -> None:
        raise NotImplementedError('remove')


class ISprite:

    def kill(self) -> None:
        raise NotImplementedError('kill')


class RecordingGroup(IGroup):
    removed_count: int

    def __init__(self) -> None:
        self.removed_count = 0

    def remove(self, sprite: ISprite) -> None:
        self.removed_count = self.removed_count + 1


class SpriteBase(ISprite):
    __groups: set[IGroup]

    def __init__(self, groups: set[IGroup]) -> None:
        self.__groups = groups

    def kill(self) -> None:
        for group in list(self.__groups):
            group.remove(self)


def test_for_loop_self_arg_list_set_conversion() -> None:
    g1: RecordingGroup = RecordingGroup()
    g2: RecordingGroup = RecordingGroup()
    group1: IGroup = g1
    group2: IGroup = g2
    groups: set[IGroup] = {group1, group2}
    s: SpriteBase = SpriteBase(groups)
    s.kill()
    assert g1.removed_count == 1
    assert g2.removed_count == 1


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_for_loop_self_arg_list_set_conversion,
                              test_for_loop_self_arg_list_set_conversion.__name__)
