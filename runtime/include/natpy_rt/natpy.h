#pragma once

// MSVC's UCRT <ctype.h> defines the legacy POSIX names `isascii`/`toascii`/
// `iscsymf`/`iscsym` as macros (`_CRT_INTERNAL_NONSTDC_NAMES`, unlike
// `isalpha`/`isdigit`/etc., which that same header only macro-defines under
// `!defined __cplusplus` and so never collide in a C++ TU) -- without this,
// `builtins::str::isascii()` (natpy_stdlib/builtins.py) fails to compile
// under MSVC: the object-like `#define isascii __isascii` rewrites the
// method's own zero-arg declaration into `__isascii()`, which then hits
// `#define __isascii(c) ...`, a *function-like* macro expecting one
// argument, producing "not enough arguments for function-like macro
// invocation" followed by cascading syntax errors. Must be defined before
// any CRT header is transitively included by this file, which is why it is
// the first thing here (the PCH wrapper `#include`s this file first on
// every backend, driver.cpp).
#if defined(_MSC_VER) && !defined(_CRT_DECLARE_NONSTDC_NAMES)
#define _CRT_DECLARE_NONSTDC_NAMES 0
#endif
// A TU that included a CRT header first (a C++ host's own code, shared-libraries.md §3d) has the legacy names declared
// whatever the define above says: <ctype.h> is pulled in now and its macros go, so the declarations below parse (its
// include guard keeps them from coming back); the names stay reachable as `__isascii` and the like. MinGW-w64's
// <ctype.h> defines the same object-like macros (unless NO_OLDNAMES), so it gets the same treatment.
#if defined(_MSC_VER) || defined(__MINGW32__)
#include <ctype.h>
#undef isascii
#undef toascii
#undef iscsymf
#undef iscsym
#endif

// `cython.likely(cond)`/`cython.unlikely(cond)` (01-type-system/primitives.md
// §4.1) and the natpy shim's `likely`/`unlikely` (cpp-glue.md) lower to a
// branch-prediction hint around the condition wherever they are an expression;
// as the whole test of an `if` they become a C++20 `[[likely]]`/`[[unlikely]]`
// on the branch instead, which MSVC honors too. GCC/Clang
// express this via the `__builtin_expect` extension; MSVC's `cl.exe` has no
// equivalent *expression*-position builtin (`__assume`/C++20's
// `[[likely]]`/`[[unlikely]]` attach to statements, not a boolean
// sub-expression), so on MSVC the hint is dropped and the condition passes
// through unchanged -- a pure perf-hint difference, never an observable
// behavior difference either way. Defined here (not inline in emitted
// source) so codegen keeps emitting portable, backend-agnostic C++ (AGENTS.md's
// "no compiler-specific extensions required") -- the compiler-specific
// choice lives once, in the runtime header every generated TU already
// includes, rather than in codegen having to know which C++ compiler will
// eventually consume its output.
#if defined(_MSC_VER) && !defined(__clang__)
#define NATPY_BUILTIN_EXPECT(cond, expected) (cond)
#else
#define NATPY_BUILTIN_EXPECT(cond, expected) __builtin_expect(!!(cond), (expected))
#endif

// A loop the compiler proved has a small constant trip count inside a frozen region (refcount-elision.md
// Phase 3d) is unrolled entirely: a statement-position pragma, so it lives here with the other
// compiler-specific spellings. GCC caps the count; MSVC has no equivalent and gets nothing.
#if defined(__clang__)
#define NATPY_UNROLL_FULL _Pragma("clang loop unroll(full)")
#elif defined(__GNUC__)
#define NATPY_UNROLL_FULL _Pragma("GCC unroll 8")
#else
#define NATPY_UNROLL_FULL
#endif

// Umbrella header: includes the full NatPy runtime library surface.
#include "object.h"
#include "process.h"
#include "string.h"
#include "collections.h"
#include "exceptions.h"
#include "numeric.h"
#include "repr.h"
#include "fold.h"
#include "keyword.h"
#include "format_spec.h"
#include "generator.h"
#include "return_slot.h"
#include "tuple.h"
#include "loops.h"
#include "copy.h"

