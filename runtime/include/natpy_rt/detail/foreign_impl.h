#pragma once

// Defines natpy_classify_foreign (foreign.h). Exactly one translation unit includes this file: the `builtins` owner's
// .cpp (src/codegen/emit_runtime_owner.cpp), or a test's owner. It is the only code that looks at a C++ library
// exception's class (docs/02-runtime-library/exceptions.md §7), and it needs no C++ RTTI.
//
// Where libc++ is the C++ library, a `catch` of a C++ library class cannot be trusted: where typeinfo compares by
// address, every TU without RTTI that instantiates an inline throw of one (vector growth, `optional::value`,
// `string::at`) emits a hidden copy of its typeinfo, the linker binds the image's references to those copies, and an
// exception the C++ library throws from its own shared library then matches none of them
// (docs/01-type-system/runtime-type-info.md §8). So there the in-flight exception is classified by name instead: its
// typeinfo's base classes are walked through the Itanium C++ ABI layout, comparing mangled names, which every copy
// shares. Elsewhere (MSVC, libstdc++) the typeinfo compares by name and an ordinary `catch` decides.

#include <cstddef>
#include <cstdint>
#include <cstring>
#include <exception>
#include <filesystem>
#include <format>
#include <functional>
#include <new>
#include <optional>
#include <stdexcept>
#include <string>
#include <system_error>
#include <type_traits>
#include <typeinfo>
#include <utility>
#include <variant>

#if defined(_LIBCPP_VERSION) && !defined(_MSC_VER)
#include <cxxabi.h>
#endif
// libc++abi's exception API (`__cxa_current_exception_type`); libc++ over another ABI library classifies by `catch`.
#if defined(_LIBCPPABI_VERSION)
#define NATPY_FOREIGN_BY_NAME 1
#else
#define NATPY_FOREIGN_BY_NAME 0
#endif

#include "foreign.h"

namespace NatPy {
namespace rt {
namespace detail {

namespace {

#if NATPY_FOREIGN_BY_NAME
// The Itanium C++ ABI's class typeinfo layouts (§2.9.5), which libc++abi does not declare publicly: a typeinfo object
// is its vtable pointer and its name, then per kind the base classes.
struct ItaniumSiClassTypeInfo {
    const void* vtable;
    const char* name;
    const std::type_info* base;
};
struct ItaniumBaseClassTypeInfo {
    const std::type_info* base;
    std::intptr_t offset_flags;  // the base's offset (or, when virtual, its vtable slot's) << 8 | flags; pointer-sized
};
struct ItaniumVmiClassTypeInfo {
    const void* vtable;
    const char* name;
    unsigned int flags;
    unsigned int base_count;
    ItaniumBaseClassTypeInfo bases[1];
};
constexpr std::intptr_t kItaniumBaseVirtual = 0x1;
constexpr std::intptr_t kItaniumBaseOffsetShift = 8;
// The mangled names of the C++ ABI library's typeinfo classes for a class with one public non-virtual base at offset
// 0, and for any other class with bases (a class without bases is a plain `__class_type_info`).
constexpr const char* kItaniumSiClassTypeInfo = "N10__cxxabiv120__si_class_type_infoE";
constexpr const char* kItaniumVmiClassTypeInfo = "N10__cxxabiv121__vmi_class_type_infoE";

// The kind of a typeinfo object -- what `typeid(*type).name()` would say, without RTTI: the typeinfo the slot before
// its vtable's address point holds (Itanium §2.5.2). Typeinfo objects are instances of the C++ ABI library's own
// classes, whose vtables that library emits with that slot filled.
const char* natpy_typeinfo_kind(const std::type_info* type) {
    const auto* vtable = *reinterpret_cast<const std::type_info* const* const*>(type);
    return vtable[-1]->name();
}

// The `target` subobject of the object at `object`, whose class is described by `type`, or null when `target` is no
// base of it. Names are compared, never typeinfo addresses. Every base counts, public or not, where a `catch` takes
// public unambiguous ones only: the C++ library's exception classes derive publicly. Vtable pointers are read raw, so
// arm64e's signed ones are not supported.
const void* natpy_foreign_base(const std::type_info* type, const void* object, const char* target) {
    if (std::strcmp(type->name(), target) == 0) return object;
    const char* kind = natpy_typeinfo_kind(type);
    if (std::strcmp(kind, kItaniumSiClassTypeInfo) == 0) {
        return natpy_foreign_base(reinterpret_cast<const ItaniumSiClassTypeInfo*>(type)->base, object, target);
    }
    if (std::strcmp(kind, kItaniumVmiClassTypeInfo) != 0) return nullptr;
    const auto* vmi = reinterpret_cast<const ItaniumVmiClassTypeInfo*>(type);
    for (unsigned int i = 0; i < vmi->base_count; ++i) {
        const ItaniumBaseClassTypeInfo& base = vmi->bases[i];
        std::ptrdiff_t offset = base.offset_flags >> kItaniumBaseOffsetShift;
        if ((base.offset_flags & kItaniumBaseVirtual) != 0) {
            // A virtual base's offset is read from the object's vtable, `offset` bytes from its address point.
            const char* vtable = *static_cast<const char* const*>(object);
            offset = *reinterpret_cast<const std::ptrdiff_t*>(vtable + offset);
        }
        const void* sub = natpy_foreign_base(base.base, static_cast<const char*>(object) + offset, target);
        if (sub != nullptr) return sub;
    }
    return nullptr;
}

// A `T` to throw once, for its typeinfo's name.
template <class T>
T natpy_foreign_sample() {
    if constexpr (std::is_same_v<T, std::filesystem::filesystem_error>) {
        return T(std::string(), std::error_code());
    } else if constexpr (std::is_constructible_v<T, std::error_code>) {
        return T(std::error_code());
    } else if constexpr (std::is_constructible_v<T, const char*>) {
        return T("");
    } else {
        return T();
    }
}

// The mangled name of `T`, without RTTI: the typeinfo the C++ ABI library reports for a `T` in flight, read once.
template <class T>
const char* natpy_foreign_name() {
    // natpy-state: included by the `builtins` owner alone; the cached name is the same string in every image
    static const char* const name = [] {
        try {
            throw natpy_foreign_sample<T>();
        } catch (...) {
            return abi::__cxa_current_exception_type()->name();
        }
    }();
    return name;
}

// The in-flight exception, looked at through the classes it derives from.
class NatpyForeignProbe {
public:
    // libc++'s `exception_ptr` is one member, the in-flight exception object's address, which it keeps alive (its
    // layout is libc++'s ABI). `__cxa_current_primary_exception` would say the same, but the C++ library an iOS SDK
    // before 26 links does not re-export it.
    NatpyForeignProbe() : type_(abi::__cxa_current_exception_type()), held_(std::current_exception()) {
        static_assert(sizeof(std::exception_ptr) == sizeof(void*));
        std::memcpy(&object_, &held_, sizeof(object_));
    }
    NatpyForeignProbe(const NatpyForeignProbe&) = delete;
    NatpyForeignProbe& operator=(const NatpyForeignProbe&) = delete;

    template <class T>
    const T* as() const {
        if (type_ == nullptr || object_ == nullptr) return nullptr;
        return static_cast<const T*>(natpy_foreign_base(type_, object_, natpy_foreign_name<T>()));
    }

private:
    const std::type_info* type_;
    std::exception_ptr held_;
    void* object_ = nullptr;
};
#else
// The in-flight exception, looked at through the classes it derives from: each question rethrows it to a typed
// handler, and the object stays alive while the caller's own handler is active.
class NatpyForeignProbe {
public:
    template <class T>
    const T* as() const {
        try {
            throw;
        } catch (const T& e) {
            return &e;
        } catch (...) {
            return nullptr;
        }
    }
};
#endif

NatpyForeignError natpy_foreign_with(NatpyForeignClass cls, std::string message) {
    NatpyForeignError out;
    out.cls = cls;
    out.message = std::move(message);
    return out;
}

NatpyForeignError natpy_foreign_os_error(const std::system_error& e) {
    NatpyForeignError out;
    out.cls = NatpyForeignClass::OSError;
    // errno only for a POSIX condition; a Win32 code has no errno spelling.
    const std::error_condition cond = e.code().default_error_condition();
    if (cond.category() == std::generic_category()) out.error_number = cond.value();
    // A Win32 system message is localized in the ANSI code page, never UTF-8 (AGENTS.md rule 12): name the code.
    out.message = out.error_number ? std::generic_category().message(static_cast<int>(*out.error_number))
                                   : e.code().message();
#if defined(_WIN32)
    if (!out.error_number && e.code().category() == std::system_category()) {
        out.message = "[WinError " + std::to_string(e.code().value()) + "]";
    }
#endif
    const std::pair<std::errc, NatpyForeignClass> by_errno[] = {
        {std::errc::no_such_file_or_directory, NatpyForeignClass::FileNotFoundError},
        {std::errc::file_exists, NatpyForeignClass::FileExistsError},
        {std::errc::permission_denied, NatpyForeignClass::PermissionError},
        {std::errc::operation_not_permitted, NatpyForeignClass::PermissionError},
        {std::errc::is_a_directory, NatpyForeignClass::IsADirectoryError},
        {std::errc::not_a_directory, NatpyForeignClass::NotADirectoryError},
        {std::errc::timed_out, NatpyForeignClass::TimeoutError},
    };
    for (const auto& [errc, cls] : by_errno) {
        if (cond == errc) {
            out.cls = cls;
            break;
        }
    }
    return out;
}

// The first of `T...` the in-flight exception derives from, as a `std::exception`.
template <class... T>
const std::exception* natpy_foreign_first_of(const NatpyForeignProbe& probe) {
    const std::exception* found = nullptr;
    ((found = found != nullptr ? found : probe.as<T>()), ...);
    return found;
}

// The most derived class first, as a `catch` sequence would test them.
NatpyForeignError natpy_classify(const NatpyForeignProbe& probe) {
    if (probe.as<std::bad_alloc>() != nullptr) return natpy_foreign_with(NatpyForeignClass::MemoryError, std::string());
    if (const auto* e = probe.as<std::filesystem::filesystem_error>()) {
        NatpyForeignError out = natpy_foreign_os_error(*e);
        if (!e->path1().empty()) {
            const std::u8string path = e->path1().u8string();
            out.filename = std::string(path.begin(), path.end());
        }
        return out;
    }
    if (const auto* e = probe.as<std::system_error>()) return natpy_foreign_os_error(*e);
    if (const auto* e = probe.as<std::out_of_range>()) return natpy_foreign_with(NatpyForeignClass::IndexError, e->what());
    if (probe.as<std::bad_optional_access>() != nullptr) {
        return natpy_foreign_with(NatpyForeignClass::NullPointerException, "value is None");
    }
    if (const auto* e = probe.as<std::overflow_error>()) {
        return natpy_foreign_with(NatpyForeignClass::OverflowError, e->what());
    }
    if (const auto* e = probe.as<std::underflow_error>()) {
        return natpy_foreign_with(NatpyForeignClass::ArithmeticError, e->what());
    }
    if (const std::exception* e = natpy_foreign_first_of<std::invalid_argument, std::domain_error, std::length_error,
                                                         std::range_error, std::format_error>(probe)) {
        return natpy_foreign_with(NatpyForeignClass::ValueError, e->what());
    }
    if (const std::exception* e = natpy_foreign_first_of<std::bad_function_call, std::bad_cast, std::bad_typeid,
                                                         std::bad_variant_access>(probe)) {
        return natpy_foreign_with(NatpyForeignClass::TypeError, e->what());
    }
    if (const auto* e = probe.as<std::exception>()) return natpy_foreign_with(NatpyForeignClass::RuntimeError, e->what());
    return natpy_foreign_with(NatpyForeignClass::Unknown, "unknown C++ exception");
}

}  // namespace

NatpyForeignError natpy_classify_foreign() {
    const NatpyForeignProbe probe;
    return natpy_classify(probe);
}

}  // namespace detail
}  // namespace rt
}  // namespace NatPy
