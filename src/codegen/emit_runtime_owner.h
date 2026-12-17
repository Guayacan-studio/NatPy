#pragma once

#include <string>

namespace natpy::codegen {

/// The text that ends module `builtins`' .cpp. `builtins` owns the runtime's process-wide state
/// (docs/04-compiler-internals/shared-libraries.md I1), so wherever it is compiled -- the stdlib bundle, a
/// `--no-stdlib` build, a bundle's embedded sources -- that state is defined exactly once: this text includes
/// natpy_rt/detail/state_impl.h and natpy_rt/detail/foreign_impl.h (the classifier of foreign C++ exceptions) and defines
/// the runtime's raisers of `builtins` exception classes and natpy_translate_foreign.
std::string emit_runtime_owner();

}  // namespace natpy::codegen
