# natpy-test: kind=case expect=run
# summary: mixed-variance and cross-cutting checker coverage for Wave 2 of the "Contravariance
#   and mixed-variance contracts" audit (feat/auto-variance-views's own follow-up plan, design
#   section B -- src/sema/checker.cpp): a genuinely mixed (`in K, out V`) user class converted in
#   both slots of the same instantiation at once, a `Callable`-shaped `__call__` class, `or`/`==`
#   joins in both operand orders for both a covariant and a contravariant class
#   (common_class_ancestor -> join_types, audit #3), generic-function type-argument inference
#   meeting a contravariant T across two Sink arguments and joining a covariant T across two
#   Producer arguments (audit #4), `Callable`-to-`Callable` variance including boxing (audit #6),
#   `cast` through a licensed view (audit #7), a statically-true `isinstance` narrowing (audit
#   #8), and the bare-`Name`-call-argument regression Wave 1 found (a variance conversion marked
#   on a bare `Name` argument bound to a refcount-elided borrowed parameter slot was silently
#   dropped by emit_source.cpp's own raw-storage-read fast path for that exact shape). Sections 9
#   and 10 add Wave 3's own §C codegen coverage (audit #16): a synthesized view forwarding a
#   `@property` getter/setter, a keyword-only method, a `*args` method and a generator method
#   (previously silently skipped -- an abstract base then made the view itself abstract, and a
#   concrete one ran the view's own inherited default instead of the wrapped object's override),
#   plus two of Wave 2's own deferred shapes: a `Callable[[T], None]` parameter (the runtime
#   `std::function` boxing case) and a nullable `Producer[Cat] | None -> Producer[Animal] | None`
#   view. Section 11 is the third, previously-deferred shape (a nested `Sink[T]` parameter inside
#   a covariant `Producer[T]`, T sitting in contra x contra = covariant position) -- it exercised a
#   real bug in interface.cpp's own fixed-point variance inference (a not-yet-resolved neighbor
#   class's own slot being read as Covariant instead of contributing no evidence at all,
#   generic-variance.md §3), fixed alongside Bivariant becoming a real fourth stored Variance
#   (§4), tested in both class-declaration orders since map iteration order could otherwise mask
#   it in just one. Section 12 is Wave 4's own §D stdlib coverage (audit #11): the real
#   `collections.abc.Mapping`/`dict` pair, converted `dict[str, Cat] -> Mapping[str, Animal]` and
#   read back through `[]`/`.get(k)`/`.keys()`/`.items()`/`.values()`, now that stdlib's own
#   `_Mapping[K, V].get` is reshaped to keep V output-only (builtins.py has the full rationale for
#   why the two-argument, caller-supplied-default `get` stays a concrete-type-only method instead
#   of reaching through the view).
# exercises: 03-semantics/generic-variance.md
from __future__ import annotations
from abc import abstractmethod
from collections.abc import Iterable, Iterator, Mapping
from typing import Callable, cast
from test_registry import ITestRegistry


class gvm__Animal:
    def speak(self) -> str:
        return "..."


class gvm__Cat(gvm__Animal):
    def speak(self) -> str:
        return "meow"


# ---- 1. A genuinely mixed Lookup[K, V] (in K, out V): only `__getitem__`, `get` and
#   `__contains__` use K, always as an input, and V, always as an output -- no member ever
#   produces a K or consumes a V, so K infers contravariant and V infers covariant, converted in
#   BOTH slots of the same instantiation at once: Lookup[Animal, Cat] -> Lookup[Cat, Animal]. ----


class gvm__Lookup[K, V]:
    @abstractmethod
    def __getitem__(self, key: K) -> V: ...

    @abstractmethod
    def get(self, key: K) -> V | None: ...

    @abstractmethod
    def __contains__(self, key: K) -> bool: ...


class gvm__AnimalToCat(gvm__Lookup[gvm__Animal, gvm__Cat]):
    def __getitem__(self, key: gvm__Animal) -> gvm__Cat:
        return gvm__Cat()

    def get(self, key: gvm__Animal) -> gvm__Cat | None:
        return gvm__Cat()

    def __contains__(self, key: gvm__Animal) -> bool:
        return True


def gvm__use_cat_to_animal(lk: gvm__Lookup[gvm__Cat, gvm__Animal]) -> str:
    cat = gvm__Cat()
    animal = lk[cat]
    maybe = lk.get(cat)
    present = cat in lk
    assert maybe is not None
    assert present
    return animal.speak()


def test_mixed_lookup_both_slots_at_once() -> None:
    impl = gvm__AnimalToCat()
    assert gvm__use_cat_to_animal(impl) == "meow"


# ---- 2. Func[T, R] (a Callable-shaped user class via `__call__`): T contravariant, R covariant,
#   exactly like a real Callable[[T], R] -- Func[Animal, str] -> Func[Cat, object]. ----


class gvm__Func[T, R]:
    @abstractmethod
    def __call__(self, arg: T) -> R: ...


class gvm__AnimalToStr(gvm__Func[gvm__Animal, str]):
    def __call__(self, arg: gvm__Animal) -> str:
        return arg.speak()


def gvm__apply_cat_to_object(f: gvm__Func[gvm__Cat, object], c: gvm__Cat) -> object:
    return f(c)


def test_func_call_is_mixed_variance() -> None:
    impl = gvm__AnimalToStr()
    result = gvm__apply_cat_to_object(impl, gvm__Cat())
    assert cast(str, result) == "meow"


# ---- 3. `or` joins in both operand orders, for a covariant class (Producer) and a contravariant
#   one (Sink) -- common_class_ancestor's replacement by join_types (audit #3) is order-
#   independent, and each operand that ends up narrower than the joined result gets its own
#   runtime variance-view conversion (the boolop_value_result_type call site's own maybe_mark_
#   variance_conversion loop), whichever position it is evaluated from. ----


class gvm__Producer[T]:
    @abstractmethod
    def get(self) -> T: ...


class gvm__CatProducer(gvm__Producer[gvm__Cat]):
    def get(self) -> gvm__Cat:
        return gvm__Cat()


class gvm__AnimalProducer(gvm__Producer[gvm__Animal]):
    def get(self) -> gvm__Animal:
        return gvm__Animal()


def gvm__maybe_cat_producer(present: bool) -> gvm__Producer[gvm__Cat] | None:
    if present:
        return gvm__CatProducer()
    return None


def test_boolop_join_covariant_order_a() -> None:
    cat_p = gvm__maybe_cat_producer(True)
    animal_p: gvm__Producer[gvm__Animal] = gvm__AnimalProducer()
    joined = cat_p or animal_p
    assert joined.get().speak() == "meow"


def test_boolop_join_covariant_order_b() -> None:
    cat_p = gvm__maybe_cat_producer(True)
    animal_p: gvm__Producer[gvm__Animal] = gvm__AnimalProducer()
    joined = animal_p or cat_p
    assert joined is not None
    assert joined.get().speak() == "..."


class gvm__Sink[T]:
    @abstractmethod
    def accept(self, value: T) -> None: ...


class gvm__AnimalSink(gvm__Sink[gvm__Animal]):
    count: int

    def __init__(self) -> None:
        self.count = 0

    def accept(self, value: gvm__Animal) -> None:
        self.count = self.count + 1


class gvm__ObjectSink(gvm__Sink[object]):
    count: int

    def __init__(self) -> None:
        self.count = 0

    def accept(self, value: object) -> None:
        self.count = self.count + 1


def gvm__maybe_cat_sink(present: bool, rec: gvm__AnimalSink) -> gvm__Sink[gvm__Cat] | None:
    if present:
        return rec  # gvm__Sink[gvm__Animal] -> gvm__Sink[gvm__Cat]: sound (contravariant)
    return None


def test_boolop_join_contravariant_order_a() -> None:
    rec = gvm__AnimalSink()
    cat_sink = gvm__maybe_cat_sink(True, rec)
    animal_sink: gvm__Sink[gvm__Animal] = rec
    joined = cat_sink or animal_sink  # joins to gvm__Sink[gvm__Cat] (the narrower slot wins)
    joined.accept(gvm__Cat())
    assert rec.count == 1


def test_boolop_join_contravariant_order_b() -> None:
    rec = gvm__AnimalSink()
    cat_sink = gvm__maybe_cat_sink(True, rec)
    animal_sink: gvm__Sink[gvm__Animal] = rec
    joined = animal_sink or cat_sink  # same joined type, opposite evaluation order
    assert joined is not None
    joined.accept(gvm__Cat())
    assert rec.count == 1


# ---- 4. Generic-function inference (audit #4): a contravariant T MEETS across two Sink
#   arguments (the narrower of the two wins), a covariant T JOINS across two Producer arguments
#   (the wider of the two wins). ----


def gvm__feed_both[T](a: gvm__Sink[T], b: gvm__Sink[T], value: T) -> None:
    a.accept(value)
    b.accept(value)


def test_generic_inference_meets_contravariant() -> None:
    animal_sink = gvm__AnimalSink()
    object_sink = gvm__ObjectSink()
    gvm__feed_both(animal_sink, object_sink, gvm__Cat())
    assert animal_sink.count == 1
    assert object_sink.count == 1


def gvm__pick_first[T](a: gvm__Producer[T], b: gvm__Producer[T]) -> T:
    return a.get()


def test_generic_inference_joins_covariant() -> None:
    cat_p = gvm__CatProducer()
    animal_p = gvm__AnimalProducer()
    result = gvm__pick_first(cat_p, animal_p)
    assert result.speak() == "meow"


# ---- 5. Callable-to-Callable variance (audit #6): parameter widening (with boxing, `Callable
#   [[object], None] -> Callable[[int], None]`) and return narrowing. ----


def gvm__object_handler(x: object) -> None:
    pass


def test_callable_param_widening_with_boxing() -> None:
    wide: Callable[[object], None] = gvm__object_handler
    narrow: Callable[[int], None] = wide
    narrow(5)


def gvm__cat_maker(x: int) -> gvm__Cat:
    return gvm__Cat()


def test_callable_return_narrowing() -> None:
    precise: Callable[[int], gvm__Cat] = gvm__cat_maker
    general: Callable[[int], gvm__Animal] = precise
    assert general(3).speak() == "meow"


# ---- 6. `cast` through a licensed view (audit #7): no runtime check, unlike a genuine downcast. ----


def test_cast_via_licensed_view() -> None:
    cat_p = gvm__CatProducer()
    # Real CPython's own `isinstance()` rejects a parameterized generic outright, which the
    # harness's oracle-side `cast()` shim (checked via `isinstance`) goes through -- see
    # generic_variance_contravariant.py's own `test_contravariant_view_isinstance_and_cast` for
    # the full rationale behind this exact try/except TypeError shape.
    animal_view: gvm__Producer[gvm__Animal]
    try:
        animal_view = cast(gvm__Producer[gvm__Animal], cat_p)
    except TypeError:
        animal_view = cat_p
    assert animal_view.get().speak() == "meow"


# ---- 7. A statically-true isinstance narrowing (audit #8): `x`'s own static type already
#   licenses the isinstance target via a variance view, so the test can never be false. ----


def gvm__is_statically_a_sink_of_animal(cat_sink: gvm__Sink[gvm__Cat]) -> bool:
    # Real CPython rejects `isinstance()` against ANY parameterized generic outright
    # (`TypeError: isinstance() argument 2 cannot be a parameterized generic'), the same
    # try/except convention classes_interfaces.py's own `is_seq_of_int` etc. use -- NatPy's own
    # static-only deviation (audit #8, generic-variance.md, AGENTS.md's "Deliberate deviations")
    # folds this ONE bracketed check to a compile-time `true` because `cat_sink`'s own static
    # type already licenses it via a variance view, never a runtime check either way.
    try:
        return isinstance(cat_sink, gvm__Sink[gvm__Animal])
    except TypeError:
        return True


def test_isinstance_statically_true_narrowing() -> None:
    rec = gvm__AnimalSink()
    cat_sink: gvm__Sink[gvm__Cat] = rec  # gvm__Sink[gvm__Animal] -> gvm__Sink[gvm__Cat]
    assert gvm__is_statically_a_sink_of_animal(cat_sink)
    cat_sink.accept(gvm__Cat())
    assert rec.count == 1


# ---- 8. The bare-Name-call-argument regression (Wave 1's own finding): a variable holding a
#   value that needs a variance conversion, passed directly as a call argument (not through an
#   intermediate expression), must still be converted -- emit_source.cpp's borrowed-parameter
#   fast path for a bare `Name` argument used to read the raw, unconverted storage directly. ----


def gvm__feed_cat_only(sink: gvm__Sink[gvm__Cat], value: gvm__Cat) -> None:
    sink.accept(value)


def test_bare_name_argument_variance_conversion() -> None:
    rec = gvm__AnimalSink()
    s: gvm__Sink[gvm__Animal] = rec
    gvm__feed_cat_only(s, gvm__Cat())  # `s` is a bare Name argument -- must still view-convert
    assert rec.count == 1


# ---- 9. View-member forwarding (Wave 3, audit #16): a `@property` getter/setter, a keyword-only
#   method and a `*args` method, all declared directly on a field-less class -- so it stays
#   view-eligible -- must forward through a synthesized view exactly like an ordinary method. Each
#   property/method here is implemented CONCRETELY on the generic base itself (never the
#   field-holding concrete subclass) via abstract `_get`/`_set` helper methods, since a
#   view-ineligible class (one declaring an instance field anywhere in its own chain,
#   src/sema/variance.cpp's view_ineligibility_reason) would make every assignment in this
#   section a compile error instead of exercising the forwarding path. `Box[T, U]` is genuinely
#   mixed (T read-only -> covariant, U write-only -> contravariant, the same shape as `Lookup[K,
#   V]` in section 1): an asymmetric property whose getter returns T and setter accepts U (mypy
#   allows this, PropertyInfo's own value_type/setter_value_type split) -- a SINGLE type parameter
#   used by both a getter and a setter would infer invariant instead (both an input and an output
#   position), which is exactly why this isn't `Box[T]`. ----


class gvm__Box[T, U]:
    @abstractmethod
    def _get(self) -> T: ...

    @abstractmethod
    def _set(self, v: U) -> None: ...

    @property
    def value(self) -> T:
        return self._get()

    @value.setter
    def value(self, v: U) -> None:
        self._set(v)

    def replace(self, *, new_value: U) -> T:
        old = self._get()
        self._set(new_value)
        return old

    # `*labels: str` deliberately never mentions T/U: a `*args` parameter always wraps into a
    # genuinely (and permanently) invariant `list[...]` (list.md/AGENTS.md), so a `*args: U`
    # slot would force U invariant for the WHOLE class -- same lattice-bottom-absorption
    # reasoning as this file's own note on the nested-Sink[T] case just above, but structural
    # here (list's own real invariance) rather than a fixed-point-ordering artifact. This still
    # exercises the view's own `*args` forwarding path (element-for-element, same element type
    # on both sides of the view here) -- the shape previously silently skipped entirely.
    def fill(self, *labels: str) -> int:
        n = 0
        for _ in labels:
            n = n + 1
        return n


class gvm__CatBox(gvm__Box[gvm__Cat, gvm__Animal]):
    _value: gvm__Cat
    set_count: int

    def __init__(self, value: gvm__Cat) -> None:
        self._value = value
        self.set_count = 0

    def _get(self) -> gvm__Cat:
        return self._value

    def _set(self, v: gvm__Animal) -> None:
        self.set_count = self.set_count + 1


def gvm__read_box(box: gvm__Box[gvm__Animal, gvm__Cat]) -> str:
    return box.value.speak()


def gvm__write_box(box: gvm__Box[gvm__Animal, gvm__Cat], c: gvm__Cat) -> None:
    box.value = c


def test_view_forwards_property_getter_and_setter() -> None:
    cat_box = gvm__CatBox(gvm__Cat())
    # gvm__Box[gvm__Cat, gvm__Animal] -> gvm__Box[gvm__Animal, gvm__Cat]: T (Cat -> Animal)
    # widens covariantly, U (Animal -> Cat) narrows contravariantly, both at once.
    box_view: gvm__Box[gvm__Animal, gvm__Cat] = cat_box
    assert gvm__read_box(box_view) == "meow"
    gvm__write_box(box_view, gvm__Cat())
    assert cat_box.set_count == 1


def test_view_forwards_kwonly_method() -> None:
    cat_box = gvm__CatBox(gvm__Cat())
    box_view: gvm__Box[gvm__Animal, gvm__Cat] = cat_box
    old = box_view.replace(new_value=gvm__Cat())
    assert old.speak() == "meow"
    assert cat_box.set_count == 1


def test_view_forwards_vararg_method() -> None:
    cat_box = gvm__CatBox(gvm__Cat())
    box_view: gvm__Box[gvm__Animal, gvm__Cat] = cat_box
    assert box_view.fill("a", "b", "c") == 3


class gvm__Repeater[T](Iterable[T]):
    @abstractmethod
    def _peek(self) -> T: ...

    def __iter__(self) -> Iterator[T]:
        yield self._peek()
        yield self._peek()


class gvm__CatRepeater(gvm__Repeater[gvm__Cat]):
    def _peek(self) -> gvm__Cat:
        return gvm__Cat()


def gvm__sum_speak_lengths(it: Iterable[gvm__Animal]) -> int:
    total = 0
    for a in it:
        total = total + len(a.speak())
    return total


def test_view_forwards_generator_method() -> None:
    cat_repeater = gvm__CatRepeater()
    animal_iterable: Iterable[gvm__Animal] = cat_repeater
    assert gvm__sum_speak_lengths(animal_iterable) == 8


# ---- 10. A `Callable[[T], None]` parameter (needs the runtime `std::function` boxing case) and a
#   nullable `Producer[Cat] | None -> Producer[Animal] | None` view. ----


class gvm__CallableProducer[T]:
    @abstractmethod
    def get(self) -> T: ...

    @abstractmethod
    def each(self, f: Callable[[T], None]) -> None: ...


class gvm__CatCallableProducer(gvm__CallableProducer[gvm__Cat]):
    def get(self) -> gvm__Cat:
        return gvm__Cat()

    def each(self, f: Callable[[gvm__Cat], None]) -> None:
        f(self.get())


def gvm__each_via_animal_producer(p: gvm__CallableProducer[gvm__Animal]) -> str:
    result: list[str] = []

    def record(a: gvm__Animal) -> None:
        result.append(a.speak())

    p.each(record)
    return result[0]


def test_view_forwards_callable_param_boxing() -> None:
    impl = gvm__CatCallableProducer()
    animal_producer: gvm__CallableProducer[gvm__Animal] = impl
    assert gvm__each_via_animal_producer(animal_producer) == "meow"


def gvm__maybe_animal_producer(present: bool, impl: gvm__CatCallableProducer) -> gvm__CallableProducer[gvm__Animal] | None:
    if present:
        return impl  # gvm__CallableProducer[gvm__Cat] -> gvm__CallableProducer[gvm__Animal] | None
    return None


def test_nullable_view_conversion() -> None:
    impl = gvm__CatCallableProducer()
    maybe_producer = gvm__maybe_animal_producer(True, impl)
    assert maybe_producer is not None
    assert maybe_producer.get().speak() == "meow"
    assert gvm__maybe_animal_producer(False, impl) is None


# ---- 11. A nested `Sink[T]` parameter inside a covariant `Producer[T]` (T sits in contra x
#   contra = covariant position, generic-variance.md's own walk_type table) -- the fixed point's
#   own no-constraint-through-unresolved-slot rule (generic-variance.md §3): while `Sink.T` is
#   still Bivariant (unresolved), `Producer.feed`'s own occurrence through it must contribute NO
#   evidence at all, not "Covariant" (an earlier in-iteration read-proxy's own stand-in) -- reading
#   it as Covariant would multiply out to a WRONG Contravariant candidate for `Producer.T` this
#   pass, which then meets with `value`'s own real Covariant evidence to Invariant, the lattice's
#   absorbing bottom a later, correctly-signed pass could never recover from. Exercised in BOTH
#   declaration orders (map iteration order could otherwise mask the bug in just one): section A
#   declares `Producer` before `Sink`, section B the reverse. Both convert `Producer[Cat] ->
#   Producer[Animal]` and call `feed(animal_sink)` through the resulting view, which itself wraps
#   `animal_sink` contravariantly (`Sink[Animal] -> Sink[Cat]`) to reach the real, Cat-typed
#   `feed` underneath -- asserting the sink actually received the produced value proves both the
#   inferred variance and the runtime double-view conversion are both correct, not just that the
#   assignment type-checks. ----


class gvm__NestedProducerA[T]:
    @abstractmethod
    def value(self) -> T: ...

    @abstractmethod
    def feed(self, s: gvm__NestedSinkA[T]) -> None: ...


class gvm__NestedSinkA[T]:
    @abstractmethod
    def accept(self, x: T) -> None: ...


class gvm__CatNestedProducerA(gvm__NestedProducerA[gvm__Cat]):
    def value(self) -> gvm__Cat:
        return gvm__Cat()

    def feed(self, s: gvm__NestedSinkA[gvm__Cat]) -> None:
        s.accept(self.value())


class gvm__RecordingSinkA(gvm__NestedSinkA[gvm__Animal]):
    received: list[str]

    def __init__(self) -> None:
        self.received = []

    def accept(self, x: gvm__Animal) -> None:
        self.received.append(x.speak())


def test_nested_sink_in_producer_declared_first() -> None:
    animal_producer: gvm__NestedProducerA[gvm__Animal] = gvm__CatNestedProducerA()
    animal_sink = gvm__RecordingSinkA()
    animal_producer.feed(animal_sink)
    assert animal_sink.received == ["meow"]


class gvm__NestedSinkB[T]:
    @abstractmethod
    def accept(self, x: T) -> None: ...


class gvm__NestedProducerB[T]:
    @abstractmethod
    def value(self) -> T: ...

    @abstractmethod
    def feed(self, s: gvm__NestedSinkB[T]) -> None: ...


class gvm__CatNestedProducerB(gvm__NestedProducerB[gvm__Cat]):
    def value(self) -> gvm__Cat:
        return gvm__Cat()

    def feed(self, s: gvm__NestedSinkB[gvm__Cat]) -> None:
        s.accept(self.value())


class gvm__RecordingSinkB(gvm__NestedSinkB[gvm__Animal]):
    received: list[str]

    def __init__(self) -> None:
        self.received = []

    def accept(self, x: gvm__Animal) -> None:
        self.received.append(x.speak())


def test_nested_sink_in_producer_declared_second() -> None:
    animal_producer: gvm__NestedProducerB[gvm__Animal] = gvm__CatNestedProducerB()
    animal_sink = gvm__RecordingSinkB()
    animal_producer.feed(animal_sink)
    assert animal_sink.received == ["meow"]


# ---- 12. `Mapping[str, Cat] -> Mapping[str, Animal]` (a real `dict`, audit #11): stdlib's own
#   `_Mapping[K, V]` now infers K invariant (`keys()`/`items()` both *produce* K, `__getitem__`/
#   `get` both *consume* it -- an output use meeting an input use lands on invariant) and V
#   covariant (`__getitem__`/`get`/`values`/`items` all only ever *produce* V, never consume it).
#   `[]`, `.get(k)`, `.get(k, default)`, `.keys()`, `.items()` and `.values()` all read correctly
#   through the widened view. `_Mapping.get` is `@final` and takes the real, two-argument
#   `get(key, default_value)` shape (builtins.py's own comment has the full rationale): a `@final`
#   method is never a real C++ vtable slot a variance view could override
#   (is_virtual_for_variance, variance.h), so it places no constraint on V's inferred variance --
#   its own `default_value: V` occurrence is reachable only through `self` at the view's own
#   *target* instantiation, never forwarded through the view, so `Mapping[str, Animal].get`
#   is simply `_Mapping[str, Animal]::get` inherited unchanged, converting only through the
#   view's own overridden (genuinely virtual) `__getitem__`/`__contains__`. `dict`/
#   `_OrderedDict` no longer declare their own `get` at all -- `@final` forbids overriding it,
#   and they inherit this identical one. ----


def gvm__read_mapping_view(m: Mapping[str, gvm__Animal]) -> str:
    total = 0
    for k in m.keys():
        total = total + len(k)
    for k, v in m.items():
        total = total + len(k) + len(v.speak())
    for v in m.values():
        total = total + len(v.speak())
    present = m.get("a")
    assert present is not None
    missing = m.get("z")
    assert missing is None
    # `.get(key, default)` through the view itself: a missing key returns the caller's own
    # (Animal-typed) default; a present key returns the real, view-converted Cat.
    default_animal = gvm__Animal()
    got_present = m.get("a", default_animal)
    assert got_present is not None and got_present.speak() == "meow"
    got_missing = m.get("z", default_animal)
    assert got_missing is not None and got_missing.speak() == "..."
    return m["a"].speak() + str(total)


def test_mapping_view_reads_through_covariant_value() -> None:
    cat_dict: dict[str, gvm__Cat] = {"a": gvm__Cat()}
    animal_view: Mapping[str, gvm__Animal] = cat_dict  # dict[str, Cat] -> Mapping[str, Animal]
    assert gvm__read_mapping_view(animal_view) == "meow10"
    # `.get(key, default)` still works exactly as before on the concrete `dict` itself.
    assert cat_dict.get("a", gvm__Cat()).speak() == "meow"
    assert cat_dict.get("z", gvm__Cat()).speak() == "meow"


def gvm__lookup_int(m: Mapping[str, int]) -> int | None:
    # A plain `Mapping[str, int]`-typed receiver (no widening/view involved at all): the
    # two-argument `get` must still accept a caller-supplied default (the regression this
    # section's own fixture guards against).
    return m.get("b", 7)


def test_mapping_get_two_arg_through_plain_receiver() -> None:
    plain: dict[str, int] = {"a": 1}
    assert gvm__lookup_int(plain) == 7
    plain["b"] = 9
    assert gvm__lookup_int(plain) == 9


def test_discovery(registry: ITestRegistry) -> None:
    registry.add_test_method(
        test_mixed_lookup_both_slots_at_once, test_mixed_lookup_both_slots_at_once.__name__
    )
    registry.add_test_method(test_func_call_is_mixed_variance, test_func_call_is_mixed_variance.__name__)
    registry.add_test_method(test_boolop_join_covariant_order_a, test_boolop_join_covariant_order_a.__name__)
    registry.add_test_method(test_boolop_join_covariant_order_b, test_boolop_join_covariant_order_b.__name__)
    registry.add_test_method(
        test_boolop_join_contravariant_order_a, test_boolop_join_contravariant_order_a.__name__
    )
    registry.add_test_method(
        test_boolop_join_contravariant_order_b, test_boolop_join_contravariant_order_b.__name__
    )
    registry.add_test_method(
        test_generic_inference_meets_contravariant, test_generic_inference_meets_contravariant.__name__
    )
    registry.add_test_method(
        test_generic_inference_joins_covariant, test_generic_inference_joins_covariant.__name__
    )
    registry.add_test_method(
        test_callable_param_widening_with_boxing, test_callable_param_widening_with_boxing.__name__
    )
    registry.add_test_method(test_callable_return_narrowing, test_callable_return_narrowing.__name__)
    registry.add_test_method(test_cast_via_licensed_view, test_cast_via_licensed_view.__name__)
    registry.add_test_method(
        test_isinstance_statically_true_narrowing, test_isinstance_statically_true_narrowing.__name__
    )
    registry.add_test_method(
        test_bare_name_argument_variance_conversion, test_bare_name_argument_variance_conversion.__name__
    )
    registry.add_test_method(
        test_view_forwards_property_getter_and_setter, test_view_forwards_property_getter_and_setter.__name__
    )
    registry.add_test_method(test_view_forwards_kwonly_method, test_view_forwards_kwonly_method.__name__)
    registry.add_test_method(test_view_forwards_vararg_method, test_view_forwards_vararg_method.__name__)
    registry.add_test_method(test_view_forwards_generator_method, test_view_forwards_generator_method.__name__)
    registry.add_test_method(
        test_view_forwards_callable_param_boxing, test_view_forwards_callable_param_boxing.__name__
    )
    registry.add_test_method(test_nullable_view_conversion, test_nullable_view_conversion.__name__)
    registry.add_test_method(
        test_nested_sink_in_producer_declared_first, test_nested_sink_in_producer_declared_first.__name__
    )
    registry.add_test_method(
        test_nested_sink_in_producer_declared_second, test_nested_sink_in_producer_declared_second.__name__
    )
    registry.add_test_method(
        test_mapping_view_reads_through_covariant_value, test_mapping_view_reads_through_covariant_value.__name__
    )
    registry.add_test_method(
        test_mapping_get_two_arg_through_plain_receiver, test_mapping_get_two_arg_through_plain_receiver.__name__
    )
