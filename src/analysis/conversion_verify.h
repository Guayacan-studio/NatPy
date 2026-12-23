// conversion_verify.h -- checks that every value's conversion chain ends at its slot
// (docs/04-compiler-internals/conversion-ir.md §4).
#pragma once

#include <map>
#include <string>

#include "../diagnostics/diagnostic.h"
#include "../ir/typed_ir.h"
#include "../sema/interface.h"

namespace natpy::analysis {

// Reports, as an internal error, each value of `module` whose type after its conversions is neither its slot's nor
// one the emitted C++ converts to it. A program the checker accepted produces none. Returns whether it found none.
bool verify_conversions(const natpy::ir::TypedModule& module,
                        const std::map<std::string, natpy::sema::ResolvedInterface>& interfaces,
                        natpy::diagnostics::DiagnosticSink& sink);

}  // namespace natpy::analysis
