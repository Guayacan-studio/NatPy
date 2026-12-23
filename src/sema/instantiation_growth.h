// instantiation_growth.h -- generics that reach themselves at ever larger type arguments (`P[T]` making a `P[list[T]]`),
// which C++ templates only compile while some step of the way is instantiated on use (docs/01-type-system/generics.md §2a).
#pragma once

#include "../diagnostics/diagnostic.h"
#include "../ir/typed_ir.h"
#include "interface.h"
#include "variance.h"

namespace natpy::sema {

// Makes final every method of a generic class of `classes` whose signature names the class at a larger instantiation
// (`def many(self) -> P[list[T]]`) and that overrides nothing: a virtual method is instantiated with its class, so each
// `P[...]` would need the next one, while a final one is instantiated only where it is called.
void finalize_growing_methods(std::map<std::string, ClassInterface>& classes, const ClassLookup& lookup);

// Reports each place of `module` from which instantiating a generic never ends. The criterion is ECMA-335's: an edge from
// a type parameter to every parameter it is an argument for, "growing" when it is only part of that argument; a cycle
// with a growing edge instantiates without bound. Only this module's generics can be on one, as imports have no cycles.
void check_instantiation_growth(const natpy::ir::TypedModule& module, const ResolvedInterface& own,
                                const ClassLookup& lookup, natpy::diagnostics::DiagnosticSink& diagnostics);

}  // namespace natpy::sema
