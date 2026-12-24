// ownership_verify.h -- checks that the ownership facts of the typed IR agree with each other
// (docs/04-compiler-internals/ownership-ir.md §7).
#pragma once

#include "../diagnostics/diagnostic.h"
#include "../ir/typed_ir.h"

namespace natpy::analysis {

// Reports, as an internal error, each node of `module` whose move, borrow, pin or use contradicts another or the place
// the node stands in. After S5.9. Returns whether it found none.
bool verify_ownership(const natpy::ir::TypedModule& module, natpy::diagnostics::DiagnosticSink& sink);

}  // namespace natpy::analysis
