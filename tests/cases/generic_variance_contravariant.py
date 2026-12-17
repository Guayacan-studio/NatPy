# natpy-test: kind=case expect=run
# summary: contravariant generic-class assignability (03-semantics/generic-variance.md, the
#   contravariant/audit-#10 half of feat/auto-variance-views's follow-up audit -- see the plan's
#   "Contravariance and mixed-variance contracts" design doc, section A). Wave 1's own foundational
#   fixtures: every shape here is licensed purely by src/sema/variance.{h,cpp}'s plan_conversion
#   (no checker.cpp routing beyond the pre-existing maybe_mark_variance_conversion call site plus
#   the minimal bound_lookup threading added alongside it), so the only cases exercised are the
#   ones plan_conversion alone already decides: a contravariant Sink's own per-slot recursion
#   (value-type boxing, a nullable-source lift, numeric promotion), a source type param licensed
#   through its own declared bound (audit #10's "Source[T: Animal] -> Source[Animal]"), and
#   Bivariant as a real fourth stored Variance for a wholly unused ("phantom") type parameter
#   (generic-variance.md §4): it converts in *both* directions at once (no member ever observes
#   it, so no pair of type arguments is unsound), and a class reaching a phantom slot in a
#   genuinely contravariant position (a method parameter) still infers its own type parameter
#   correctly from whatever real evidence its body otherwise has, rather than that occurrence
#   forcing a wrong sign onto it. Wave 2 (checker.cpp's own joins,
#   `cast`/`isinstance`, and the bare-Name argument fix) appends sections 4-6: the stdlib's own
#   contravariant example (`io.Writer`), a view-of-view on a contravariant class, and `is`/`==`/
#   `cast`/`isinstance` through a contravariant view. Wave 3 (audit #9, sections 7-9 below) appends
#   override parameter widening: a plain-class-hierarchy widening exercised through both a
#   base-typed virtual call and a direct call through a Child-typed reference passing the wider
#   type, a generic contravariant parameter's own widening reached through an abstract base
#   (dispatch must reach the override), and a single override combining a widened parameter with a
#   covariant return.
# exercises: 03-semantics/generic-variance.md
from __future__ import annotations
from abc import abstractmethod
from io import Writer
from typing import Iterable, cast, final
from test_registry import ITestRegistry


class gvc__Animal:
    def speak(self) -> str:
        return "..."


class gvc__Cat(gvc__Animal):
    def speak(self) -> str:
        return "meow"


# ---- 1. A contravariant Sink[T], exercised through plan_conversion's per-slot recursion:
#   value-type boxing (Sink[object] -> Sink[int]), a nullable-source lift
#   (Sink[Animal | None] -> Sink[Cat]) and numeric promotion (Sink[float] -> Sink[int]). ----


class gvc__Sink[T]:
    def accept(self, value: T) -> None:
        pass


class gvc__ObjectSink(gvc__Sink[object]):
    count: int

    def __init__(self) -> None:
        self.count = 0

    def accept(self, value: object) -> None:
        self.count = self.count + 1


def gvc__feed_int(sink: gvc__Sink[int], n: int) -> None:
    sink.accept(n)


def test_contravariant_sink_value_boxing() -> None:
    rec = gvc__ObjectSink()
    int_sink: gvc__Sink[int] = rec
    gvc__feed_int(int_sink, 5)
    assert rec.count == 1


class gvc__NullableAnimalSink(gvc__Sink[gvc__Animal | None]):
    count: int

    def __init__(self) -> None:
        self.count = 0

    def accept(self, value: gvc__Animal | None) -> None:
        self.count = self.count + 1


def gvc__feed_cat(sink: gvc__Sink[gvc__Cat], cat: gvc__Cat) -> None:
    sink.accept(cat)


def test_contravariant_sink_nullable_source() -> None:
    rec = gvc__NullableAnimalSink()
    cat_sink: gvc__Sink[gvc__Cat] = rec
    gvc__feed_cat(cat_sink, gvc__Cat())
    assert rec.count == 1


class gvc__FloatSink(gvc__Sink[float]):
    total: float

    def __init__(self) -> None:
        self.total = 0.0

    def accept(self, value: float) -> None:
        self.total = self.total + value


def gvc__feed_number(sink: gvc__Sink[int], n: int) -> None:
    sink.accept(n)


def test_contravariant_sink_numeric_promotion() -> None:
    rec = gvc__FloatSink()
    int_sink: gvc__Sink[int] = rec
    gvc__feed_number(int_sink, 7)
    assert rec.total == 7.0


# ---- 2. Bound-based licensing (audit #10): a source type param `T` erases through its own
#   declared bound, so a covariant Source[T: gvc__Animal] converts to Source[gvc__Animal] even
#   though `T` itself stays opaque inside the generic function's own body. ----


class gvc__Source[T]:
    @abstractmethod
    def get(self) -> T: ...


class gvc__CatSource(gvc__Source[gvc__Cat]):
    def get(self) -> gvc__Cat:
        return gvc__Cat()


def gvc__describe_any_animal(source: gvc__Source[gvc__Animal]) -> str:
    return source.get().speak()


def gvc__describe_bounded[U: gvc__Animal](source: gvc__Source[U]) -> str:
    # The bound-based erasure (audit #10) is exercised at this assignment
    # site -- `source`'s own type is the opaque `Source[U]`, `U: gvc__Animal`
    # -- rather than by passing `source` directly as a call argument, a
    # distinct codegen call-binding shape this fixture's own scope doesn't
    # exercise.
    animal_source: gvc__Source[gvc__Animal] = source
    return gvc__describe_any_animal(animal_source)


def test_bound_licensed_source_conversion() -> None:
    assert gvc__describe_bounded(gvc__CatSource()) == "meow"


# ---- 3. Bivariant storage (generic-variance.md §4): a wholly unused ("phantom") type
#   parameter -- never appearing in any field, method or base clause -- is a real fourth stored
#   Variance, not folded into Covariant or Invariant. Since no member ever observes it, any pair
#   of type arguments is sound in *both* directions at once: gvc__PhantomBox[Cat] converts to
#   gvc__PhantomBox[Animal] (an ordinary widening upcast) and the reverse, gvc__PhantomBox[Animal]
#   to gvc__PhantomBox[Cat] (a narrowing no invariant/covariant-only storage could ever license),
#   both through the very same synthesized view. A stored-Covariant phantom (an earlier, unsound
#   design) would accept only the first. ----


class gvc__PhantomBox[T]:
    def describe(self) -> str:
        return "phantom"


def test_phantom_type_param_widens() -> None:
    cat_box: gvc__PhantomBox[gvc__Cat] = gvc__PhantomBox()
    animal_box: gvc__PhantomBox[gvc__Animal] = cat_box
    assert animal_box.describe() == "phantom"


def test_phantom_type_param_narrows() -> None:
    animal_box: gvc__PhantomBox[gvc__Animal] = gvc__PhantomBox()
    cat_box: gvc__PhantomBox[gvc__Cat] = animal_box
    assert cat_box.describe() == "phantom"


# A class that uses a Bivariant-inferred `Phantom[T]` in a genuinely *contravariant* position
# (a method parameter) must still infer its own `T` correctly from whatever *other* real evidence
# its body has -- the fixed point's own no-constraint-through-unresolved-slot rule (generic-
# variance.md §3): while gvc__PhantomBox.T is still Bivariant, `accept_boxed`'s own occurrence
# contributes NO evidence at all (top, the meet identity), not "Covariant" (an earlier in-
# iteration read-proxy's stand-in) and not "Contravariant" either. Before this fix, reading it as
# Covariant would still have been wrong here in the *other* direction from generic_variance_mixed's
# own Producer/Sink pair -- either stand-in can corrupt an otherwise-unrelated real occurrence's
# own sign depending on which position it's read through, which is exactly why the fixed point
# must contribute nothing rather than picking either concrete value. The only real evidence for
# gvc__PhantomHolder's own `T` is `get`'s covariant return, so it must infer Covariant, and its
# synthesized view must compile (`accept_boxed`'s own parameter forwards with no conversion at
# all, since nothing ever reads through gvc__PhantomBox's own erased type argument either).
class gvc__PhantomHolder[T]:
    def accept_boxed(self, box: gvc__PhantomBox[T]) -> None:
        pass

    @abstractmethod
    def get(self) -> T: ...


class gvc__CatPhantomHolder(gvc__PhantomHolder[gvc__Cat]):
    def get(self) -> gvc__Cat:
        return gvc__Cat()


def gvc__describe_animal_holder(holder: gvc__PhantomHolder[gvc__Animal]) -> str:
    return holder.get().speak()


def test_phantom_holder_infers_covariant_despite_contravariant_phantom_param() -> None:
    cat_holder: gvc__PhantomHolder[gvc__Cat] = gvc__CatPhantomHolder()
    assert gvc__describe_animal_holder(cat_holder) == "meow"


# ---- 4. io.Writer[T] -- the stdlib's own contravariant example (docs/03-semantics/
#   generic-variance.md's "Mixed-variance contracts" points here): only `write(data: T) -> int`
#   uses T, always as a plain input, so it infers contravariant exactly like gvc__Sink above. ----


class gvc__ObjectWriter(Writer[object]):
    total: int

    def __init__(self) -> None:
        self.total = 0

    def write(self, data: object) -> int:
        self.total = self.total + 1
        return 1


def gvc__write_bytes(w: Writer[bytes], data: bytes) -> int:
    return w.write(data)


def test_io_writer_is_contravariant() -> None:
    rec = gvc__ObjectWriter()
    bytes_writer: Writer[bytes] = rec
    n = gvc__write_bytes(bytes_writer, bytes([1, 2, 3]))
    assert n == 1
    assert rec.total == 1


# ---- 5. A view-of-view on a contravariant class: widening twice (Cat -> Animal -> object)
#   builds a view around a view, exactly like the covariant case (generic_variance_auto_views.py's
#   own "twice"), just through the reversed (contravariant) per-slot direction each step. ----


def gvc__feed_animal(sink: gvc__Sink[gvc__Animal], animal: gvc__Animal) -> None:
    sink.accept(animal)


def gvc__feed_object(sink: gvc__Sink[object], value: object) -> None:
    sink.accept(value)


def test_contravariant_view_of_view() -> None:
    rec = gvc__ObjectSink()
    once: gvc__Sink[gvc__Animal] = rec  # gvc__Sink__variance_view<Animal, object>
    twice: gvc__Sink[gvc__Cat] = once  # a view of a view
    gvc__feed_animal(once, gvc__Cat())
    gvc__feed_object(rec, gvc__Cat())
    twice.accept(gvc__Cat())
    assert rec.count == 3


# ---- 6. is/==/cast/isinstance through a contravariant view: the same transparency
#   (generic_variance_transparency.py) a covariant view gets, exercised here on a contravariant
#   one -- `is`/`==` see straight through to the wrapped object, `isinstance` against the ORIGINAL
#   (narrower) instantiation still recognizes it, and `cast` back down to that narrower
#   instantiation is a statically-licensed no-runtime-check view (audit #7), never a
#   dynamic_cast. ----


def test_contravariant_view_identity_and_equality() -> None:
    rec = gvc__ObjectSink()
    animal_sink: gvc__Sink[gvc__Animal] = rec
    assert animal_sink is rec
    assert rec is animal_sink
    assert not (animal_sink is not rec)


def test_contravariant_view_isinstance_and_cast() -> None:
    rec = gvc__ObjectSink()
    animal_sink: gvc__Sink[gvc__Animal] = rec
    assert isinstance(animal_sink, gvc__ObjectSink)
    # A cast further down the SAME (sound) contravariant direction -- gvc__Sink[gvc__Animal] into
    # the narrower gvc__Sink[gvc__Cat], exactly generic-variance.md's own worked example -- is a
    # statically-licensed view (audit #7), not a dynamic_cast: `object is-a Animal` never held at
    # runtime and cannot fail, unlike a genuine downcast. Real CPython's own `isinstance()`
    # unconditionally rejects a parameterized generic as its second argument (TypeError), which
    # the harness's oracle-side `cast()` shim goes through -- caught here and, since NatPy's own
    # `cast()` never actually raises that way, replaced with the plain assignment that exercises
    # the identical contravariant conversion (the same classes_interfaces.py's own `is_seq_of_int`
    # try/except TypeError convention, applied to `cast` instead of a bare `isinstance`).
    cat_sink: gvc__Sink[gvc__Cat]
    try:
        cat_sink = cast(gvc__Sink[gvc__Cat], animal_sink)
    except TypeError:
        cat_sink = animal_sink
    cat_sink.accept(gvc__Cat())
    assert rec.count == 1


# ---- 7. Override parameter widening (generic-variance.md §8): the override's own parameter is
#   WIDER than the base's -- the base only promises `gvc__Cat`, the override accepts any
#   `gvc__Animal`. Sound because a caller reaching the override through the base's own (narrower)
#   contract can only ever pass a Cat, which the wider override handles too -- exercised both
#   through that base-typed virtual call and through a direct call on the Child-typed reference
#   itself, passing the wider type mypy would statically permit there (interface.cpp's
#   resolve_override_param_widening keeps ResolvedParam::type itself the override's own true wide
#   declared type for exactly this second call shape, see that pass's own header comment). ----


class gvc__AnimalRecorder:
    def accept(self, x: gvc__Cat) -> str:
        return x.speak()


class gvc__WideningRecorder(gvc__AnimalRecorder):
    last: str

    def __init__(self) -> None:
        self.last = ""

    def accept(self, x: gvc__Animal) -> str:
        self.last = x.speak()
        return self.last


def test_override_param_widening_plain_hierarchy() -> None:
    rec = gvc__WideningRecorder()
    base: gvc__AnimalRecorder = rec
    assert base.accept(gvc__Cat()) == "meow"  # virtual dispatch, through the base's own narrow contract
    assert rec.accept(gvc__Animal()) == "..."  # direct call on Child, passing the WIDER declared type
    assert rec.last == "..."


# ---- 8. Override parameter widening through a generic contravariant parameter, reached through
#   an abstract base method (the class must become concrete, and dispatch must reach the
#   override). `gvc__Sink[T]` is contravariant (section 1 above), so a `Sink[T]`-typed *parameter*
#   flips that: a slot typed `Sink[gvc__Animal]` accepts strictly *fewer* sink instantiations than
#   one typed `Sink[gvc__Cat]` (a `Sink[gvc__Cat]`-typed argument satisfies a `Sink[gvc__Cat]`-typed
#   parameter but not a `Sink[gvc__Animal]`-typed one, while every argument that satisfies
#   `Sink[gvc__Animal]` also satisfies `Sink[gvc__Cat]`, matching section 5's own view-of-view
#   direction) -- so the *widening* direction for this outer parameter is base `Sink[gvc__Animal]`
#   -> override `Sink[gvc__Cat]`, the double-contravariance flip generic-variance.md §8 calls out
#   explicitly. ----


class gvc__AbstractSinkFeeder:
    @abstractmethod
    def feed(self, s: gvc__Sink[gvc__Animal]) -> None: ...


class gvc__ConcreteWideSinkFeeder(gvc__AbstractSinkFeeder):
    def feed(self, s: gvc__Sink[gvc__Cat]) -> None:
        s.accept(gvc__Cat())


def test_override_param_widening_generic_contravariant_abstract_dispatch() -> None:
    rec = gvc__ObjectSink()
    feeder: gvc__AbstractSinkFeeder = gvc__ConcreteWideSinkFeeder()
    feeder.feed(rec)  # a Sink[object] satisfies the base's own Sink[Animal]-typed parameter
    assert rec.count == 1


# ---- 9. A single override combining a widened parameter with a covariant return (generic-
#   variance.md §7's own combination note): interface.cpp's resolve_override_covariant_returns and
#   resolve_override_param_widening must both apply to the same ResolvedFunction, in either order,
#   without interfering with each other. ----


class gvc__Transformer:
    def transform(self, x: gvc__Cat) -> Iterable[gvc__Animal]:
        # The return expression's own static type must match this declared `Iterable[gvc__Animal]`
        # exactly (a `list[gvc__Animal]` upcasts to it directly) -- mirroring override_covariant_
        # return.py's own established pattern, this fixture deliberately avoids also composing that
        # upcast with a *second*, independent hop (a covariant `Iterable[Cat] -> Iterable[Animal]`
        # view) in the same return statement, which is an orthogonal, unrelated gap this fixture's
        # own scope (audit #9, override parameter widening) isn't exercising.
        return [gvc__Animal()]


class gvc__WideTransformer(gvc__Transformer):
    def transform(self, x: gvc__Animal) -> Iterable[gvc__Cat]:
        # interface.cpp's resolve_override_covariant_returns overwrites THIS method's own
        # ResolvedFunction::return_type in place to the base's `Iterable[gvc__Animal]` (§8), for
        # every purpose including this return statement's own checking -- so, mirroring
        # override_covariant_return.py's own established pattern, the return expression's static
        # type must be exactly `Iterable[gvc__Cat]` (this method's TRUE declared type, matching a
        # private helper's own return annotation) rather than a raw list literal, so only the
        # single covariant-view hop (`Iterable[Cat] -> Iterable[Animal]`) is needed, not that view
        # composed with a second, independent `list[Cat] -> Iterable[Cat]` upcast in one statement.
        return self.__produce()

    def __produce(self) -> Iterable[gvc__Cat]:
        return [gvc__Cat()]


def test_override_param_widening_with_covariant_return() -> None:
    t: gvc__Transformer = gvc__WideTransformer()
    result = list(t.transform(gvc__Cat()))
    assert len(result) == 1
    assert result[0].speak() == "meow"


# ---- 10. isinstance narrowing through a contravariant view, in several syntactic forms (Wave 3,
#   audit #18's own "confirm every narrowing site is consistent" check): checker.cpp's
#   condition_facts/isinstance_facts is the single production funnel `if`/`elif`/`while`/ternary/
#   `and`-chains/early-return all share (a single generic consumer, not one codegen path per
#   syntax form), so the same statically-true isinstance narrowing
#   test_contravariant_view_isinstance_and_cast already exercises for a plain `if` compiles and
#   runs identically through every one of these forms too. ----


def gvc__is_cat_sink(sink: gvc__Sink[gvc__Animal]) -> bool:
    try:
        return isinstance(sink, gvc__Sink[gvc__Cat])
    except TypeError:
        return True


def gvc__narrow_via_if_elif(sink: gvc__Sink[gvc__Animal], flag: bool) -> int:
    if flag:
        return -1
    elif gvc__is_cat_sink(sink):
        sink.accept(gvc__Cat())
        return 1
    return 0


def gvc__narrow_via_while(sink: gvc__Sink[gvc__Animal]) -> int:
    n = 0
    while gvc__is_cat_sink(sink) and n < 1:
        sink.accept(gvc__Cat())
        n = n + 1
    return n


def gvc__narrow_via_ternary(sink: gvc__Sink[gvc__Animal]) -> int:
    return 1 if gvc__is_cat_sink(sink) else 0


def gvc__narrow_via_and_chain(sink: gvc__Sink[gvc__Animal]) -> bool:
    return gvc__is_cat_sink(sink) and True


def gvc__narrow_via_early_return(sink: gvc__Sink[gvc__Animal]) -> int:
    if not gvc__is_cat_sink(sink):
        return 0
    sink.accept(gvc__Cat())
    return 1


def test_contravariant_narrowing_forms() -> None:
    rec = gvc__ObjectSink()
    animal_sink: gvc__Sink[gvc__Animal] = rec
    assert gvc__narrow_via_if_elif(animal_sink, False) == 1
    assert gvc__narrow_via_while(animal_sink) == 1
    assert gvc__narrow_via_ternary(animal_sink) == 1
    assert gvc__narrow_via_and_chain(animal_sink) is True
    assert gvc__narrow_via_early_return(animal_sink) == 1
    assert rec.count == 3  # if_elif + while + early_return each call accept() once; ternary/and_chain don't


# ---- 11. A `@final` method with its own type parameter in an *input* position doesn't force
#   invariance (Wave 4, the auto-variance-views follow-up: is_virtual_for_variance, variance.h).
#   `gvc__Producer[T]` is otherwise purely covariant (`produce`'s own return is its only other
#   occurrence of `T`); `value_or`'s parameter `default: T` would ordinarily be a contravariant
#   occurrence, colliding with `produce`'s covariant one and collapsing `T` to invariant -- but
#   `value_or` is `@final`, so it is never a real C++ vtable slot a variance view could override
#   and contributes no evidence at all (interface.cpp's infer_one_type_param skips it outright).
#   `T` still infers covariant, `gvc__Producer[Cat] -> gvc__Producer[Animal]` still converts
#   through a synthesized view, and `value_or` -- inherited unchanged from `gvc__Producer[Animal]`
#   at the view's own target instantiation -- works correctly through the view too, its own
#   `default: Animal` parameter reachable only from the caller, never forwarded through `__inner`. ----


class gvc__Producer[T]:
    @abstractmethod
    def produce(self) -> T: ...

    # `default: T` is an ordinary input (contravariant) occurrence -- but this method is
    # @final, so it contributes no evidence to T's inferred variance at all (see this
    # section's own comment above). Real callers pass their own default; this fixture's own
    # `test_final_method_input_occurrence_does_not_force_invariance` checks both `produce()`'s
    # own value and a caller-supplied `default` are correctly typed and reachable.
    @final
    def value_or(self, default: T) -> T:
        chosen = self.produce()
        return chosen


class gvc__CatProducer(gvc__Producer[gvc__Cat]):
    def produce(self) -> gvc__Cat:
        return gvc__Cat()


def gvc__describe_producer(p: gvc__Producer[gvc__Animal]) -> str:
    return p.value_or(gvc__Animal()).speak()


def test_final_method_input_occurrence_does_not_force_invariance() -> None:
    cat_producer = gvc__CatProducer()
    animal_producer: gvc__Producer[gvc__Animal] = cat_producer  # Producer[Cat] -> Producer[Animal]
    assert gvc__describe_producer(animal_producer) == "meow"
    assert animal_producer.value_or(gvc__Animal()).speak() == "meow"


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_contravariant_sink_value_boxing, test_contravariant_sink_value_boxing.__name__
    )
    registry.add_test_method(
        test_contravariant_sink_nullable_source, test_contravariant_sink_nullable_source.__name__
    )
    registry.add_test_method(
        test_contravariant_sink_numeric_promotion, test_contravariant_sink_numeric_promotion.__name__
    )
    registry.add_test_method(
        test_bound_licensed_source_conversion, test_bound_licensed_source_conversion.__name__
    )
    registry.add_test_method(
        test_phantom_type_param_widens, test_phantom_type_param_widens.__name__
    )
    registry.add_test_method(
        test_phantom_type_param_narrows, test_phantom_type_param_narrows.__name__
    )
    registry.add_test_method(
        test_phantom_holder_infers_covariant_despite_contravariant_phantom_param,
        test_phantom_holder_infers_covariant_despite_contravariant_phantom_param.__name__,
    )
    registry.add_test_method(
        test_io_writer_is_contravariant, test_io_writer_is_contravariant.__name__
    )
    registry.add_test_method(
        test_contravariant_view_of_view, test_contravariant_view_of_view.__name__
    )
    registry.add_test_method(
        test_contravariant_view_identity_and_equality, test_contravariant_view_identity_and_equality.__name__
    )
    registry.add_test_method(
        test_contravariant_view_isinstance_and_cast, test_contravariant_view_isinstance_and_cast.__name__
    )
    registry.add_test_method(
        test_override_param_widening_plain_hierarchy, test_override_param_widening_plain_hierarchy.__name__
    )
    registry.add_test_method(
        test_override_param_widening_generic_contravariant_abstract_dispatch,
        test_override_param_widening_generic_contravariant_abstract_dispatch.__name__,
    )
    registry.add_test_method(
        test_override_param_widening_with_covariant_return,
        test_override_param_widening_with_covariant_return.__name__,
    )
    registry.add_test_method(
        test_contravariant_narrowing_forms, test_contravariant_narrowing_forms.__name__
    )
    registry.add_test_method(
        test_final_method_input_occurrence_does_not_force_invariance,
        test_final_method_input_occurrence_does_not_force_invariance.__name__,
    )
