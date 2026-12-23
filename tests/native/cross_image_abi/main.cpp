// Every check prints one line; the exit code is the number of failed checks. `info:` lines are not checks: they report
// what the loader does to plain inline state, which shared-libraries.md never relies on.
#include <cerrno>
#include <cstdio>
#include <string>
#include <system_error>

#include "b.h"
#include "natpy_rt/detail/foreign.h"
#include "natpy_rt/os_error.h"

namespace {

int failures = 0;

void check(bool ok, const char* what) {
    std::printf("%s: %s\n", ok ? "PASS" : "FAIL", what);
    if (!ok) ++failures;
}

// Whether `t` is an OSError whose errno names the subclass `cls`, which the owner then builds.
bool names_os_error(const probe::Translated& t, const std::string& cls) {
    return t.cls == static_cast<int>(NatPy::rt::detail::NatpyForeignClass::OSError) &&
           NatPy::rt::natpy_os_error_class_name(t.error_number) == cls;
}

// What `fn` raised, through the carrier or translated by the runtime owner (exceptions.md §2, §7).
template <class F>
probe::Exception* raised(F&& fn) {
    try {
        fn();
    } catch (probe::Thrown& thrown) {
        return thrown.exc;
    } catch (...) {
        return probe::translate_foreign();
    }
    return nullptr;
}

template <class F>
bool raises(F&& fn, uint64_t id, const char* message) {
    probe::Exception* e = raised(fn);
    return e != nullptr && e->type_id() == id && e->msg == message;
}

// Whether `fn` raised a C++ library exception the owner's classifier names `cls`, with `message` when one is given.
template <class F>
bool translates(F&& fn, NatPy::rt::detail::NatpyForeignClass cls, const char* message = nullptr) {
    probe::Exception* e = raised(fn);
    if (e == nullptr || e->type_id() != probe::Translated::id) return false;
    const auto* t = static_cast<probe::Translated*>(e);
    return t->cls == static_cast<int>(cls) && (message == nullptr || t->msg == message);
}

}  // namespace

int main() {
    using namespace probe;
    using NatPy::rt::detail::NatpyForeignClass;
    a::init_module();

    check(raises([] { a::throw_value_error("x"); }, ValueError::id, "x"), "exe catches a header-only exception raised in a");
    check(raises([] { a::throw_a_error("x"); }, a::AError::id, "x"), "exe catches a key-function exception raised in a");
    {
        Exception* e = raised([] { a::throw_box_error(3); });
        check(e != nullptr && e->type_id() == BoxError<int>::id && static_cast<BoxError<int>*>(e)->payload == 3,
              "exe catches a generic exception raised in a");
    }
    {
        Exception* e = raised([] { b::throw_box_error(4); });
        check(e != nullptr && e->type_id() == BoxError<int>::id && static_cast<BoxError<int>*>(e)->payload == 4,
              "exe catches a generic exception raised in b");
    }
    check(b::catches_value_error_from_a(), "b catches a header-only exception raised in a");
    check(b::catches_a_error_from_a(), "b catches a key-function exception raised in a");
    check(b::catches_box_error_from_a(), "b catches a generic exception raised in a");

    check(translates(a::throw_std_out_of_range, NatpyForeignClass::IndexError),
          "std::out_of_range thrown by inline library code in a is an IndexError");
    check(translates(a::throw_std_invalid_argument, NatpyForeignClass::ValueError),
          "std::invalid_argument the library threw for a is a ValueError");
    check(translates(a::throw_std_bad_alloc, NatpyForeignClass::MemoryError),
          "std::bad_alloc the library's operator new threw for a is a MemoryError");
    check(translates(a::throw_std_length_error, NatpyForeignClass::ValueError),
          "std::length_error thrown by inline library code in a is a ValueError");
    check(translates([] { (void)core_vector_reserve_past_max(); }, NatpyForeignClass::ValueError),
          "std::length_error thrown by inline library code in the owner is a ValueError");
    check(translates([] { (void)core_string_at(9); }, NatpyForeignClass::IndexError),
          "std::out_of_range thrown by inline library code in the owner is an IndexError");
    check(translates([] { a::throw_native_error("native"); }, NatpyForeignClass::RuntimeError, "native"),
          "a class of a with a virtual std::runtime_error base is a RuntimeError with its message");
    check(translates(a::throw_int, NatpyForeignClass::Unknown), "a thrown int is an unknown C++ exception");
    {
        Exception* e = raised(a::throw_filesystem_error);
        const auto* t = e != nullptr && e->type_id() == Translated::id ? static_cast<Translated*>(e) : nullptr;
        check(t != nullptr && names_os_error(*t, "FileNotFoundError") &&
                  t->error_number == ENOENT && t->filename == "/nonexistent-natpy-probe/f",
              "std::filesystem::filesystem_error the library threw is a FileNotFoundError with errno and filename");
    }
    {
        Exception* e = raised([] { a::throw_system_error(static_cast<int>(std::errc::permission_denied)); });
        const auto* t = e != nullptr && e->type_id() == Translated::id ? static_cast<Translated*>(e) : nullptr;
        check(t != nullptr && names_os_error(*t, "PermissionError") &&
                  t->error_number == EACCES && t->filename.empty(),
              "std::system_error naming EACCES is a PermissionError with errno");
    }
    {
        Exception* e = raised([] { a::throw_system_error(static_cast<int>(std::errc::io_error)); });
        const auto* t = e != nullptr && e->type_id() == Translated::id ? static_cast<Translated*>(e) : nullptr;
        check(t != nullptr && t->cls == static_cast<int>(NatpyForeignClass::OSError) && t->error_number == EIO,
              "std::system_error naming EIO is an OSError with errno");
    }
    check(translates(a::throw_bad_optional_access, NatpyForeignClass::NullPointerException, "value is None"),
          "std::bad_optional_access is a NullPointerException");
    check(translates(a::throw_overflow_error, NatpyForeignClass::OverflowError, "over"),
          "std::overflow_error is an OverflowError");
    check(translates(a::throw_underflow_error, NatpyForeignClass::ArithmeticError, "under"),
          "std::underflow_error is an ArithmeticError");
    check(translates(a::throw_domain_error, NatpyForeignClass::ValueError, "domain"), "std::domain_error is a ValueError");
    check(translates(a::throw_range_error, NatpyForeignClass::ValueError, "range"), "std::range_error is a ValueError");
    check(translates(a::throw_format_error, NatpyForeignClass::ValueError), "std::format_error is a ValueError");
    check(translates(a::throw_bad_function_call, NatpyForeignClass::TypeError),
          "std::bad_function_call is a TypeError");
    check(translates(a::throw_bad_cast, NatpyForeignClass::TypeError),
          "std::bad_cast the library's use_facet threw is a TypeError");
    check(translates(a::throw_bad_typeid, NatpyForeignClass::TypeError), "std::bad_typeid is a TypeError");
    check(translates(a::throw_bad_variant_access, NatpyForeignClass::TypeError),
          "std::bad_variant_access is a TypeError");
    check(translates(a::throw_runtime_error, NatpyForeignClass::RuntimeError, "plain"),
          "any other std::exception is a RuntimeError with its message");
    check(b::translates_std_out_of_range_from_a(), "b translates std::out_of_range thrown in a");

    // Each object answers through its own vtable, wherever it was made and whichever image calls it.
    constexpr uint64_t box_id = probe_type_id_v<Box<int>>;
    object* box_a = a::make_box_int(1);
    object* box_b = b::make_box_int(2);
    Box<int> box_exe;
    check(box_a->type_id() == box_id, "exe reads the id of a Box<int> made in a");
    check(a::type_id_of(box_b) == box_id, "a reads the id of a Box<int> made in b");
    check(b::type_id_of(box_a) == box_id, "b reads the id of a Box<int> made in a");
    check(b::type_id_of(&box_exe) == box_id, "b reads the id of a Box<int> made in the exe");
    object* a_made = a::make_a();
    check(a_made->type_id() == a::A::id, "exe reads the id of a key-function class made in a");
    check(b::type_id_of(a_made) == a::A::id, "b reads the id of a key-function class made in a");
    // Constructed here: its vtable is strong only in `a`, the image of its key function.
    a::A a_exe;
    check(b::type_id_of(&a_exe) == a::A::id, "b reads the id of a key-function class made in the exe");
    object* leaf_a = a::make_leaf();
    Leaf leaf_exe;
    check(leaf_a->type_id() == Leaf::id, "exe reads the id of a header-only class made in a");
    check(b::type_id_of(leaf_a) == Leaf::id, "b reads the id of a header-only class made in a");
    check(b::type_id_of(&leaf_exe) == Leaf::id, "b reads the id of a header-only class made in the exe");

    check(a::descriptor_key() == b::descriptor_key() && a::descriptor_key() == box_descriptor_key<int>(),
          "the registry key of a generic descriptor is the same uint64 in every image");
    check(&a::descriptor() == &b::descriptor() && &a::descriptor() == &box_descriptor<int>(),
          "the registry hands every image the same object for that key");

    check(a::greeting == "hello", "exe reads a's module variable through an imported reference");
    a::greeting = "changed";
    check(b::greeting_seen_by_b() == "changed", "b sees the exe's write to a's module variable");

    const bool shared = &a::naive() == &b::naive() && &a::naive() == &naive_singleton<int>();
    std::printf("info: a plain inline function-local static is %s\n", shared ? "one object in every image" : "one per image");
    return failures;
}
