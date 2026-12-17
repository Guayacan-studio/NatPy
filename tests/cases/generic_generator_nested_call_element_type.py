# natpy-test: kind=case expect=run
# summary: a generic *generator* call nested as the argument to another generic generator call
#   (`enumerate(zip(a, b))`) must still substitute the outer generator's own type params from the
#   inner call's element type. infer_generator_element_type (commit 3f9c8ba, PR #68) already handled
#   a single generic-generator call's own element-type substitution, but the outer call's argument-type
#   inference (infer_generic_return_type) matched the *declared* `_Iterable[T]` parameter shape against
#   the inner call's resolved type structurally -- and a generator call's resolved type is already its
#   bare element type (type_of_bound_call's generator branch), not wrapped in an `_Iterable[...]`, so the
#   match silently bound nothing and the outer element type stayed unresolved. A flat-target,
#   separate-unpack `for i, cr in enumerate(zip(a, b)): x, y = cr` surfaced this as "tuple/list-unpacking
#   assignment requires a tuple/list display or a tuple-typed value on the right-hand side" -- `cr` never
#   resolved to a real tuple type. (A directly nested-tuple for-loop target, `for i, (x, y) in
#   enumerate(zip(a, b)):`, is a separate, deliberate, documented scope boundary --
#   control-flow.md §1b -- not this bug; not exercised here.)
# exercises: 01-type-system/generics.md, 03-semantics/control-flow.md, 05-stdlib/builtins.md

from __future__ import annotations
from test_registry import ITestRegistry
from dataclasses import dataclass


@dataclass
class Camera:
    name: str


@dataclass
class RenderTarget:
    label: str


def nested_generic_generator_enumerate_zip__main() -> None:
    cameras = [Camera("left"), Camera("right"), Camera("center")]
    targets = [RenderTarget("a"), RenderTarget("b"), RenderTarget("c")]

    seen = 0
    labels: list[str] = []
    for i, cr in enumerate(zip(cameras, targets)):
        camera, render_target = cr
        labels.append(camera.name + ":" + render_target.label + ":" + str(i))
        seen += i + 1

    assert labels == ["left:a:0", "right:b:1", "center:c:2"]
    assert seen == 1 + 2 + 3


# a three-deep nesting: filter(...) wraps zip(...), then enumerate(...) wraps that --
# each level's own element-type substitution must feed the next level correctly.
def nested_generic_generator_triple__main() -> None:
    cameras = [Camera("left"), Camera("right"), Camera("center")]
    targets = [RenderTarget("a"), RenderTarget("b"), RenderTarget("c")]

    def keep_all(pair: tuple[Camera, RenderTarget]) -> bool:
        return True

    seen = 0
    labels: list[str] = []
    for i, cr in enumerate(filter(keep_all, zip(cameras, targets))):
        camera, render_target = cr
        labels.append(camera.name + ":" + render_target.label + ":" + str(i))
        seen += i + 1

    assert labels == ["left:a:0", "right:b:1", "center:c:2"]
    assert seen == 1 + 2 + 3


def test_generic_generator_nested_call_element_type() -> None:
    nested_generic_generator_enumerate_zip__main()
    nested_generic_generator_triple__main()


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(test_generic_generator_nested_call_element_type,
                             test_generic_generator_nested_call_element_type.__name__)
