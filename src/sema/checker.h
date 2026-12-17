// checker.h -- S5's body walker: the core of "S5 -- Body type-check and
// lowering" (pipeline.md). Walks a module's full AST -- top-level
// statements *and* every function/method body (unlike S2, which never
// enters a function body) -- typing every expression, resolving operator/
// dunder overloads, binding call sites (sema/binding.h), recording
// nullability-narrowing/closure-capture/box-unbox/augmented-assignment
// decisions into a Typed Module IR (ir/typed_ir.h), and reporting every
// body-level diagnostic pipeline.md's S5 bullet list asks for.
#pragma once

#include <map>
#include <optional>
#include <string>

#include "../diagnostics/diagnostic.h"
#include "../frontend/outline.h"
#include "../ir/typed_ir.h"
#include "interface.h"

namespace natpy::sema {

// Walks `outline`'s full AST using `own_interface` (this module's own
// already-resolved interface -- S4's output) and `imported_interfaces`
// (every module `outline` imports, already resolved -- pipeline.md S5's
// input contract: "own AST; own + imports' ResolvedInterfaces"). Appends a
// Stage::Check diagnostic for every body-level error found (operator
// mismatches, call-binding errors, None-to-non-nullable assignment, ...)
// and returns the Typed Module IR produced along the way.
//
// Every ill-typed program is rejected here, never left for the C++ backend
// (pipeline.md S5): a value flowing into a typed slot, an operator, a call, a
// subscript, an attribute and a name are all checked against the type system.
// A construct whose type genuinely cannot be judged (an unresolved or opaque
// type, a type parameter, a native C++ type) stays unjudged rather than
// mis-diagnosed.
natpy::ir::TypedModule check_module_bodies(const natpy::frontend::ModuleOutline& outline,
                                            const ResolvedInterface& own_interface,
                                            const std::map<std::string, ResolvedInterface>& imported_interfaces,
                                            natpy::diagnostics::DiagnosticSink& diagnostics);

// S4's use of S5 expression typing (modules.md §8): the static type of a bare-`Final` module
// variable's or class-body constant's initializer `value`, typed at module scope against
// `partial_own` (this module's interface as resolved so far). Diagnostics raised while typing it
// are dropped -- S5 checks the statement itself. nullopt when the initializer gives no type a
// declaration can have (`None`, an empty `[]` still waiting for its element type, ...).
std::optional<ResolvedType> infer_final_initializer_type(const natpy::frontend::ModuleOutline& outline,
                                                         const ResolvedInterface& partial_own,
                                                         const std::map<std::string, ResolvedInterface>& imports,
                                                         const natpy::frontend::AstNode& value);

}  // namespace natpy::sema
