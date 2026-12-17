#pragma once

#include "core.h"

#if defined(PROBE_BUILDING_a)
#define PROBE_API_a PROBE_EXPORT
#else
#define PROBE_API_a PROBE_IMPORT
#endif

namespace probe::a {

// A non-generic class with an out-of-line key function: its vtable (and typeinfo, under RTTI) is strong in this
// image only.
struct A : virtual object {
    static constexpr uint64_t id = type_hash("probe.a.A");
    PROBE_API_a virtual void key_function();
    uint64_t type_id() const noexcept override { return id; }
};

// The same shape for an exception: raised as the carrier, it is told apart by its id, read through its own vtable.
struct AError : ValueError {
    static constexpr uint64_t id = type_hash("probe.a.AError");
    using ValueError::ValueError;
    PROBE_API_a virtual void key_function();
    uint64_t type_id() const noexcept override { return id; }
};

// A module variable: an exported reference bound to storage private to this image's .cpp.
extern PROBE_API_a std::string& greeting;

PROBE_API_a void init_module();
PROBE_API_a object* make_a();
PROBE_API_a object* make_leaf();
PROBE_API_a object* make_box_int(int value);
PROBE_API_a uint64_t type_id_of(const object* o);
PROBE_API_a void throw_value_error(const char* message);
PROBE_API_a void throw_a_error(const char* message);
PROBE_API_a void throw_box_error(int payload);
// Exceptions the C++ standard library throws, as a foreign one reaches natpy_translate_foreign. libstdc++ and the
// MSVC STL throw them from their own library; libc++ throws `string::at`'s and `vector::reserve`'s from inline header
// code, compiled into this image, but `stoi`'s and `operator new`'s from its shared library, the case a no-RTTI TU's
// hidden typeinfo copies hide from a typed catch where typeinfo compares by address (runtime-type-info.md §8).
PROBE_API_a void throw_std_out_of_range();
PROBE_API_a void throw_std_invalid_argument();
PROBE_API_a void throw_std_bad_alloc();
PROBE_API_a void throw_std_length_error();
// A C++ exception class of this image with a virtual base: the classifier finds `std::runtime_error` through it.
PROBE_API_a void throw_native_error(const char* message);
PROBE_API_a void throw_int();
// The rest of natpy_classify_foreign's table: thrown by the C++ library where it can be made to, else by `throw`.
PROBE_API_a void throw_filesystem_error();
PROBE_API_a void throw_system_error(int errc);
PROBE_API_a void throw_bad_optional_access();
PROBE_API_a void throw_overflow_error();
PROBE_API_a void throw_underflow_error();
PROBE_API_a void throw_domain_error();
PROBE_API_a void throw_range_error();
PROBE_API_a void throw_format_error();
PROBE_API_a void throw_bad_function_call();
PROBE_API_a void throw_bad_cast();
PROBE_API_a void throw_bad_typeid();
PROBE_API_a void throw_bad_variant_access();
PROBE_API_a void throw_runtime_error();
PROBE_API_a uint64_t descriptor_key();
PROBE_API_a int& descriptor();
PROBE_API_a int& naive();

}  // namespace probe::a
