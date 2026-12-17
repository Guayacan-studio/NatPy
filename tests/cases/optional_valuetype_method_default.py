# natpy-test: kind=case expect=run
# summary: a @value_type's own replace()-style method taking an Optional[SomeValueType]
#   parameter defaulting to None -- formerly known-gaps.md "Optional[value_type] parameter
#   default on a METHOD hits a header-ordering bug". Root cause: topo_order_classes (emit_
#   header.cpp) only ordered same-module value-type structs by inheritance, and iface.classes
#   is a std::map keyed by name -- two value types with no base relationship (KinematicModel
#   embedding Vec as a plain field, and defaulting an Optional[Vec] method parameter to None)
#   emitted in alphabetical order ('K' < 'V') regardless of which one depends on the other.
#   KinematicModel's plain `Vec position`/`Vec velocity` fields need Vec complete immediately
#   (field storage), and `replace`'s `Optional[Vec] = None` parameters need Vec complete by
#   the time KinematicModel's own class body closes (C++'s complete-class-context rule for
#   member-function default arguments) -- both need Vec emitted first, which alphabetical
#   std::map order doesn't guarantee. Fixed by adding a same_module_value_type_deps edge
#   (composition + default-argument completeness, not just bases) to the value-type pass of
#   topo_order_classes_into. Matches a real game's kinematic_model.py::replace(), which had to
#   drop all `= None` defaults and require every caller to pass all 7 parameters positionally.
from __future__ import annotations
from natpy import value_type
from dataclasses import dataclass
from test_registry import ITestRegistry


@value_type
@dataclass(frozen=True)
class Vec:
    x: float = 0.0
    y: float = 0.0


@value_type
@dataclass(frozen=True)
class KinematicModel:
    position: Vec = Vec()
    velocity: Vec = Vec()

    def replace(self, position: Vec | None = None, velocity: Vec | None = None) -> KinematicModel:
        new_position = position if position is not None else self.position
        new_velocity = velocity if velocity is not None else self.velocity
        return KinematicModel(new_position, new_velocity)


def test_replace_with_all_defaults_omitted() -> None:
    m = KinematicModel(Vec(1.0, 2.0), Vec(3.0, 4.0))
    m2 = m.replace()
    assert m2.position.x == 1.0
    assert m2.position.y == 2.0
    assert m2.velocity.x == 3.0
    assert m2.velocity.y == 4.0


def test_replace_with_one_parameter_omitted() -> None:
    m = KinematicModel(Vec(1.0, 2.0), Vec(3.0, 4.0))
    m2 = m.replace(velocity=Vec(9.0, 9.0))
    assert m2.position.x == 1.0
    assert m2.position.y == 2.0
    assert m2.velocity.x == 9.0
    assert m2.velocity.y == 9.0


def test_replace_with_both_parameters_given() -> None:
    m = KinematicModel(Vec(1.0, 2.0), Vec(3.0, 4.0))
    m2 = m.replace(Vec(5.0, 6.0), Vec(7.0, 8.0))
    assert m2.position.x == 5.0
    assert m2.position.y == 6.0
    assert m2.velocity.x == 7.0
    assert m2.velocity.y == 8.0
    # the original is untouched -- @value_type is frozen, replace() returns a new instance
    assert m.position.x == 1.0
    assert m.velocity.x == 3.0


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_replace_with_all_defaults_omitted,
                              test_replace_with_all_defaults_omitted.__name__)
    registry.add_test_method(test_replace_with_one_parameter_omitted,
                              test_replace_with_one_parameter_omitted.__name__)
    registry.add_test_method(test_replace_with_both_parameters_given,
                              test_replace_with_both_parameters_given.__name__)
