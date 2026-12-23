// canonical_markers.h -- resolves the decorators and `field(...)` calls the compiler itself gives a meaning
// (`dataclass`, `value_type`, `final`, `overload`, `abstractmethod`, `lru_cache`, ...) through the module's imports.
//
// Every later stage recognizes a marker by one spelling. This pass rewrites each use that *means* the marker
// (`@dc.dataclass`, `from typing import final as sealed`) to that spelling, in place, and rejects every decorator
// nothing downstream would act on, so none is dropped silently (docs/03-semantics/function-decorators.md §2).
#pragma once

#include <string>

#include "../diagnostics/diagnostic.h"
#include "ast.h"

namespace natpy::frontend {

// The callee name of a class-body `field(...)` that is `dataclasses.field`: no source identifier can spell it, so a
// user's own `field` is never taken for it.
inline constexpr const char* kDataclassFieldMarker = "dataclasses.field";

// What a cpp-glue primitive used without its import reports (cpp-glue.md's mandatory-import rule).
std::string missing_natpy_import_message(const std::string& name);

// Runs at the start of S2, before anything reads a decorator. `dotted_name` is the module's own name: a marker's home
// module (`typing`, `abc`, ...) defines it rather than importing it.
void canonicalize_compiler_markers(AstNode& module_ast, const std::string& dotted_name,
                                   natpy::diagnostics::DiagnosticSink& diagnostics);

}  // namespace natpy::frontend
