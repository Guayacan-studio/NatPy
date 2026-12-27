// Unit tests of natpy_classify_foreign (runtime/include/natpy_rt/detail/foreign_impl.h,
// docs/02-runtime-library/exceptions.md §7): the Python class, message, errno and file name of every C++ library
// exception, found through single, multiple and virtual inheritance and without C++ RTTI.
#include <cerrno>
#include <filesystem>
#include <format>
#include <functional>
#include <future>
#include <new>
#include <optional>
#include <stdexcept>
#include <string>
#include <system_error>
#include <variant>

#if !defined(_MSC_VER)
#include <unwind.h>
#endif

#include "natpy_rt/detail/foreign_impl.h"
#include "test_check.h"

namespace foreign_exception_test {

using NatPy::rt::detail::natpy_classify_foreign;
using NatPy::rt::detail::NatpyForeignClass;
using NatPy::rt::detail::NatpyForeignError;

template <class E>
NatpyForeignError classified(const E& e) {
    try {
        throw e;
    } catch (...) {
        return natpy_classify_foreign();
    }
}

template <class E>
void expect(const E& e, NatpyForeignClass cls, const std::string& message) {
    const NatpyForeignError got = classified(e);
    NATPY_CHECK(got.cls == cls);
    NATPY_CHECK_EQ(got.message, message);
    NATPY_CHECK(!got.error_number.has_value());
    NATPY_CHECK(!got.filename.has_value());
}

struct Tag {
    virtual ~Tag() = default;
    int tag = 7;
};
struct Derived : std::out_of_range {
    using std::out_of_range::out_of_range;
};
// The library class is not the first base, so its subobject sits at an offset.
struct Second : Tag, std::invalid_argument {
    explicit Second(const char* what) : std::invalid_argument(what) {}
};
struct Virtual : Tag, virtual std::overflow_error {
    explicit Virtual(const char* what) : std::overflow_error(what) {}
};
struct NoLibraryBase : Tag {};

void test_library_classes() {
    expect(std::bad_alloc(), NatpyForeignClass::MemoryError, "");
    expect(std::bad_array_new_length(), NatpyForeignClass::MemoryError, "");
    expect(std::out_of_range("r"), NatpyForeignClass::IndexError, "r");
    expect(std::bad_optional_access(), NatpyForeignClass::NullPointerException, "value is None");
    expect(std::overflow_error("o"), NatpyForeignClass::OverflowError, "o");
    expect(std::underflow_error("u"), NatpyForeignClass::ArithmeticError, "u");
    expect(std::invalid_argument("i"), NatpyForeignClass::ValueError, "i");
    expect(std::domain_error("d"), NatpyForeignClass::ValueError, "d");
    expect(std::length_error("l"), NatpyForeignClass::ValueError, "l");
    expect(std::range_error("g"), NatpyForeignClass::ValueError, "g");
    expect(std::format_error("f"), NatpyForeignClass::ValueError, "f");
    expect(std::bad_function_call(), NatpyForeignClass::TypeError, std::bad_function_call().what());
    expect(std::bad_cast(), NatpyForeignClass::TypeError, std::bad_cast().what());
    expect(std::bad_variant_access(), NatpyForeignClass::TypeError, std::bad_variant_access().what());
    expect(std::runtime_error("e"), NatpyForeignClass::RuntimeError, "e");
    expect(std::logic_error("c"), NatpyForeignClass::RuntimeError, "c");
}

void test_derived_and_unrelated_classes() {
    expect(Derived("derived"), NatpyForeignClass::IndexError, "derived");
    expect(Second("second base"), NatpyForeignClass::ValueError, "second base");
    expect(Virtual("virtual base"), NatpyForeignClass::OverflowError, "virtual base");
    expect(NoLibraryBase(), NatpyForeignClass::Unknown, "unknown C++ exception");
    expect(3, NatpyForeignClass::Unknown, "unknown C++ exception");
}

void test_operating_system_errors() {
    const std::error_code missing = std::make_error_code(std::errc::no_such_file_or_directory);
    const NatpyForeignError plain = classified(std::system_error(missing, "open"));
    NATPY_CHECK(plain.cls == NatpyForeignClass::OSError);
    NATPY_CHECK(plain.error_number == static_cast<int64_t>(ENOENT));
    NATPY_CHECK_EQ(plain.message, std::generic_category().message(ENOENT));
    NATPY_CHECK(!plain.filename.has_value());

    const NatpyForeignError with_path =
        classified(std::filesystem::filesystem_error("open", std::filesystem::path(u8"a/\u00e9"), missing));
    NATPY_CHECK(with_path.cls == NatpyForeignClass::OSError);
    NATPY_CHECK(with_path.filename.value_or("") == "a/\xC3\xA9");
    NATPY_CHECK(!classified(std::filesystem::filesystem_error("open", missing)).filename.has_value());

    // A code of another category has no errno: its own message is kept.
    const std::error_code other = std::make_error_code(std::future_errc::no_state);
    const NatpyForeignError foreign = classified(std::system_error(other));
    NATPY_CHECK(foreign.cls == NatpyForeignClass::OSError);
    NATPY_CHECK(!foreign.error_number.has_value());
    NATPY_CHECK_EQ(foreign.message, other.message());
}

// What `catch (...)` takes of another language: no C++ class describes it.
void test_exception_of_another_language() {
#if !defined(_MSC_VER) && !defined(__EMSCRIPTEN__)
    static _Unwind_Exception other{};
    other.exception_class = 0x4e41545059545354;
    other.exception_cleanup = [](_Unwind_Reason_Code, _Unwind_Exception*) {};
    bool caught = false;
    try {
        _Unwind_RaiseException(&other);
    } catch (...) {
        caught = true;
        NATPY_CHECK(natpy_classify_foreign().cls == NatpyForeignClass::Unknown);
    }
    NATPY_CHECK(caught);
#endif
}

#if defined(_WIN32)
void test_windows_errors() {
    const NatpyForeignError unknown = classified(std::system_error(std::error_code(1150, std::system_category())));
    NATPY_CHECK(unknown.cls == NatpyForeignClass::OSError && !unknown.error_number.has_value());
    NATPY_CHECK_EQ(unknown.message, std::string("[WinError 1150]"));
}
#endif

}  // namespace foreign_exception_test

int main() {
    foreign_exception_test::test_library_classes();
    foreign_exception_test::test_derived_and_unrelated_classes();
    foreign_exception_test::test_operating_system_errors();
    foreign_exception_test::test_exception_of_another_language();
#if defined(_WIN32)
    foreign_exception_test::test_windows_errors();
#endif
    return natpy::test::finish("foreign_exception_test");
}
