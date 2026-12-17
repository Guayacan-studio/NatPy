#define PROBE_BUILDING_b
#include "b.h"

#include "natpy_rt/detail/foreign.h"

namespace probe::b {

object* make_box_int(int value) {
    auto* box = new Box<int>();
    box->value = value;
    return box;
}

uint64_t type_id_of(const object* o) { return o->type_id(); }

namespace {

// What `fn` raised, through the carrier or translated by the runtime owner.
template <class F>
Exception* raised(F&& fn) {
    try {
        fn();
    } catch (Thrown& thrown) {
        return thrown.exc;
    } catch (...) {
        return translate_foreign();
    }
    return nullptr;
}

}  // namespace

bool catches_value_error_from_a() {
    Exception* e = raised([] { a::throw_value_error("from a"); });
    return e != nullptr && e->type_id() == ValueError::id && e->msg == "from a";
}

bool catches_a_error_from_a() {
    Exception* e = raised([] { a::throw_a_error("from a"); });
    return e != nullptr && e->type_id() == a::AError::id && e->msg == "from a";
}

bool catches_box_error_from_a() {
    Exception* e = raised([] { a::throw_box_error(7); });
    return e != nullptr && e->type_id() == BoxError<int>::id && static_cast<BoxError<int>*>(e)->payload == 7;
}

bool translates_std_out_of_range_from_a() {
    Exception* e = raised(a::throw_std_out_of_range);
    return e != nullptr && e->type_id() == Translated::id &&
           static_cast<Translated*>(e)->cls == static_cast<int>(NatPy::rt::detail::NatpyForeignClass::IndexError);
}

void throw_box_error(int payload) {
    auto* error = new BoxError<int>("box from b");
    error->payload = payload;
    raise(error);
}

std::string greeting_seen_by_b() { return a::greeting; }

uint64_t descriptor_key() { return box_descriptor_key<int>(); }

int& descriptor() { return box_descriptor<int>(); }

int& naive() { return naive_singleton<int>(); }

}  // namespace probe::b
