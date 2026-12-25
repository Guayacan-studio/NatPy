// noexcept_check.h -- codegen's check that a definition it emits `noexcept` cannot throw
// (docs/04-compiler-internals/noexcept-inference.md §8).
#pragma once

#include <optional>
#include <string>

namespace natpy::codegen {

// The first construct of `definition`, an emitted C++ function, that may throw: `throw`, `std::rethrow_exception`,
// `natpy_raise`, `natpy_raise_new`, `natpy_raise_lit`, `natpy_raise_built`, `natpy_raise_from`, a `natpy_throw_*` or other raising runtime
// helper, or a dividing or shifting one whose divisor or count is not a literal ruling the raise out. A `try` block is skipped, since what it throws is S5.7's judgement; its
// handlers are scanned, a bare `throw;` there excepted, and so is re-raising what a handler captured from it (a
// `finally`'s `std::rethrow_exception`, an `except` dispatch's `natpy_reraise`). A lambda body is skipped unless the
// lambda is invoked where it is written: a stored closure's body is judged where it is called.
std::optional<std::string> noexcept_definition_violation(const std::string& definition);

// The first construct of `glue`, the C++ text of one `__emit_cpp__` in an explicit `@__noexcept__` function, that
// may throw outside a `try` statement: everything noexcept_definition_violation finds, lambda bodies included (glue
// often runs one immediately), plus a checked accessor (`.at()`, `.value()`, `.unwrap()`), a checked conversion
// (`natpy_unbox`, `natpy_cast_object`, `natpy_normalize_and_check_index`) or a `std::sto*` parse.
std::optional<std::string> noexcept_glue_violation(const std::string& glue);

}  // namespace natpy::codegen
