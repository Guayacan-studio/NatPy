#pragma once

// Linkage of the runtime's process-wide state (docs/04-compiler-internals/shared-libraries.md I1). The image that
// defines module `builtins` owns that state: the stdlib bundle, or the executable when it is linked statically.
// NATPY_RT_API marks the declarations that image defines -- exported when it is a shared library being built
// (NATPY_RT_BUILDING), imported by every image linking it (NATPY_RT_SHARED), and empty under static linkage.

#if defined(_WIN32)
#define NATPY_DSO_EXPORT __declspec(dllexport)
#define NATPY_DSO_IMPORT __declspec(dllimport)
#else
#define NATPY_DSO_EXPORT __attribute__((visibility("default")))
#define NATPY_DSO_IMPORT __attribute__((visibility("default")))
#endif

#if defined(NATPY_RT_BUILDING)
#define NATPY_RT_API NATPY_DSO_EXPORT
#elif defined(NATPY_RT_SHARED)
#define NATPY_RT_API NATPY_DSO_IMPORT
#else
#define NATPY_RT_API
#endif

// Forces inlining of a handle's trivial members (Ref<T>, NullableRef<T>) at every -O, -O0 included, so they leave no
// out-of-line copy per pointee type in every object file. MSVC honors no forced inlining under /Od, so it stays a hint.
#if defined(__GNUC__) || defined(__clang__)
#define NATPY_RT_FORCE_INLINE [[gnu::always_inline]]
#else
#define NATPY_RT_FORCE_INLINE
#endif

// First in the body of a function whose result needs each of its operations rounded (a compensated sum, an error-free
// product): there Clang does not fuse `a * b + c` (operators-dunders.md §5, "Rounding").
#if defined(__clang__)
#define NATPY_RT_ROUND_EACH_OP _Pragma("clang fp contract(off)")
#else
#define NATPY_RT_ROUND_EACH_OP
#endif

// Keeps a rarely taken failure path (a raise helper) out of line and out of its caller's hot code: a call site is
// one call instruction instead of an inlined exception construction.
#if defined(_MSC_VER) && !defined(__clang__)
#define NATPY_RT_COLD_NOINLINE __declspec(noinline)
#else
#define NATPY_RT_COLD_NOINLINE [[gnu::noinline, gnu::cold]]
#endif
