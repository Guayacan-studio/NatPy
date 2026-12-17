// The shapes NatPy's emitted C++ and runtime give a shared library, reduced to what crosses an image boundary:
// header-only polymorphic bases with every virtual inline (no key function), a generic class and a generic exception
// instantiated in several images, exceptions raised as the one RTTI-free carrier and told apart by type ids, a
// foreign C++ exception translated by the runtime owner's classifier (the real natpy_rt/detail/foreign_impl.h, in
// core.cpp), and a process registry the runtime owner exports, keyed by NTI-style 64-bit ids (shared-libraries.md I2,
// I3, runtime-type-info.md §7, §8, exceptions.md §2, §7). Nothing here uses C++ RTTI, so every build compiles with or
// without it.
#pragma once

#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <utility>

#if defined(_WIN32)
#define PROBE_EXPORT __declspec(dllexport)
#define PROBE_IMPORT __declspec(dllimport)
#else
#define PROBE_EXPORT __attribute__((visibility("default")))
#define PROBE_IMPORT __attribute__((visibility("default")))
#endif

#if defined(PROBE_BUILDING_core)
#define PROBE_API_core PROBE_EXPORT
#else
#define PROBE_API_core PROBE_IMPORT
#endif

namespace probe {

// The id scheme of natpy_rt/type_id.h, copied so the probe stays free of runtime headers: FNV-1a then fmix64 over a
// dotted name, and a mix of an origin id with its arguments' ids.
constexpr uint64_t fmix(uint64_t k) noexcept {
    k ^= k >> 33;
    k *= 0xff51afd7ed558ccdULL;
    k ^= k >> 33;
    k *= 0xc4ceb9fe1a85ec53ULL;
    k ^= k >> 33;
    return k;
}

constexpr uint64_t nonzero(uint64_t h) noexcept { return h != 0 ? h : 0x9e3779b97f4a7c15ULL; }

constexpr uint64_t type_hash(std::string_view qualified) noexcept {
    uint64_t h = 0xcbf29ce484222325ULL;
    for (char c : qualified) {
        h ^= static_cast<unsigned char>(c);
        h *= 0x100000001b3ULL;
    }
    return nonzero(fmix(h));
}

constexpr uint64_t type_mix(uint64_t origin, uint64_t arg) noexcept {
    return nonzero(fmix(origin ^ (arg + 0x9e3779b97f4a7c15ULL + (origin << 6) + (origin >> 2))));
}

// Pinned to natpy_type_hash/natpy_type_mix (runtime/include/natpy_rt/type_id.h), so the copy cannot drift.
static_assert(type_hash("builtins.int") == 9734321360192616064ULL);
static_assert(type_mix(type_hash("probe.Box"), type_hash("builtins.int")) == 114522307703652875ULL);

template <class T>
struct probe_type_id;

template <class T>
inline constexpr uint64_t probe_type_id_v = probe_type_id<T>::value;

template <>
struct probe_type_id<int> {
    static constexpr uint64_t value = type_hash("c.int");
};

// The runtime owner's registry: one object per key in the whole process, whichever image asks first.
PROBE_API_core void* intern(uint64_t key, void* (*make)());

// A type test reads the id through the object's own vtable, so an object made in one image answers in another.
struct object {
    virtual ~object() = default;
    virtual uint64_t type_id() const noexcept { return type_hash("builtins.object"); }
};

// Like the runtime's `Exception`: an ordinary polymorphic class, never thrown itself.
struct Exception : virtual object {
    static constexpr uint64_t id = type_hash("builtins.Exception");
    std::string msg;
    explicit Exception(std::string m) : msg(std::move(m)) {}
    uint64_t type_id() const noexcept override { return id; }
};

struct ValueError : Exception {
    static constexpr uint64_t id = type_hash("builtins.ValueError");
    using Exception::Exception;
    uint64_t type_id() const noexcept override { return id; }
};

// The one type a NatPy exception is thrown as (natpy_rt/exceptions.h's NatpyThrown): no vtable, so no key function,
// and the same weak typeinfo in every TU and image, with or without RTTI.
struct Thrown {
    Exception* exc;
};

[[noreturn]] inline void raise(Exception* exc) { throw Thrown{exc}; }

// natpy_translate_foreign: inside a `catch (...)`, the in-flight exception as a probe exception -- the carrier's, or a
// `Translated` naming the NatPy class natpy_classify_foreign picked for a C++ library exception.
struct Translated : Exception {
    static constexpr uint64_t id = type_hash("probe.Translated");
    int cls;               // a NatPy::rt::detail::NatpyForeignClass
    int64_t error_number;  // an OSError's errno, -1 for none
    std::string filename;  // an OSError's filename, empty for none
    Translated(int c, std::string m, int64_t e, std::string f)
        : Exception(std::move(m)), cls(c), error_number(e), filename(std::move(f)) {}
    uint64_t type_id() const noexcept override { return id; }
};
PROBE_API_core Exception* translate_foreign();

// Inline C++ library throws in a TU of the owner's image: built without RTTI where typeinfo compares by address, they
// leave hidden copies of the library classes' typeinfo there, which the classifier must see past.
PROBE_API_core int core_vector_reserve_past_max();
PROBE_API_core char core_string_at(std::size_t i);

// A header-only non-generic class: like the runtime's own polymorphic classes, it has no key function.
struct Leaf : virtual object {
    static constexpr uint64_t id = type_hash("probe.Leaf");
    uint64_t type_id() const noexcept override { return id; }
};

template <class T>
struct Box : virtual object {
    T value{};
    uint64_t type_id() const noexcept override { return probe_type_id_v<Box>; }
};

template <class T>
struct probe_type_id<Box<T>> {
    static constexpr uint64_t value = type_mix(type_hash("probe.Box"), probe_type_id_v<T>);
};

template <class T>
struct BoxError : Exception {
    using Exception::Exception;
    static constexpr uint64_t id = type_mix(type_hash("probe.BoxError"), probe_type_id_v<T>);
    T payload{};
    uint64_t type_id() const noexcept override { return id; }
};

// A generic class descriptor's key: `builtins.type` mixed with the class's id, a constant in every image.
template <class T>
constexpr uint64_t box_descriptor_key() noexcept {
    return type_mix(type_hash("builtins.type"), probe_type_id_v<Box<T>>);
}

// Asks the registry on every call, so the result depends on the key alone and never on a coalesced static.
template <class T>
int& box_descriptor() {
    return *static_cast<int*>(intern(box_descriptor_key<T>(), []() -> void* { return new int(0); }));
}

// What a plain inline singleton gives: one per image unless the loader coalesces it.
template <class T>
int& naive_singleton() {
    static int value = 0;
    return value;
}

}  // namespace probe
