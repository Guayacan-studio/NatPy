# natpy-test: kind=error expect=error
# summary: a virtual member shape a synthesized view cannot forward makes the WHOLE class
#   view-ineligible, with that member named (03-semantics/generic-variance.md, audit #16) -- a
#   `**kwargs` parameter has no view-forwarding shape (its per-item conversion would need a
#   dict-keyed rebuild emit_header.cpp's emit_variance_view doesn't generate), so
#   src/sema/variance.cpp's view_ineligibility_reason reports it explicitly through the same
#   maybe_mark_variance_conversion call site every other ineligibility reason (a field, an opaque
#   @__cpp_include__ base, @final) already goes through -- never a silently-abstract view (an
#   abstract `**kwargs` method would make the view class itself abstract, failing `make_ref` with
#   no readable diagnostic at all) or a silently-wrong one.
# exercises: 03-semantics/generic-variance.md
# expect-error: cannot forward
from __future__ import annotations


class evvu__Animal:
    def speak(self) -> str:
        return "..."


class evvu__Cat(evvu__Animal):
    def speak(self) -> str:
        return "meow"


class evvu__Producer[T]:
    def get(self) -> T: ...

    def configure(self, **opts: str) -> None:
        pass


class evvu__CatProducer(evvu__Producer[evvu__Cat]):
    def get(self) -> evvu__Cat:
        return evvu__Cat()

    def configure(self, **opts: str) -> None:
        pass


def __main__() -> int:
    p = evvu__CatProducer()
    # evvu__Producer[T] is otherwise a perfectly ordinary covariant class (no field, no @final,
    # no opaque C++ base) -- only its own `configure(**opts)` blocks the view a
    # gvm__Producer[Cat] -> gvm__Producer[Animal] widening would otherwise need.
    widened: evvu__Producer[evvu__Animal] = p
    print(widened.get())
    return 0
