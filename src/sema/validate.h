// validate.h -- S4's structural (declaration-level) validation rules, from
// modules.md §5 and functions-and-calls.md §1-2. Body-level checks (call
// binding, operator resolution, ...) belong to S5 and are out of scope here
// (pipeline.md "S4 -- Interface resolution" / "Work -- validation").
#pragma once

#include <map>
#include <string>

#include "../diagnostics/diagnostic.h"
#include "../frontend/outline.h"
#include "interface.h"
#include "types.h"

namespace natpy::sema {

// Runs every structural validation rule over `outline`'s declarations,
// appending a Stage::Resolve diagnostic to `diagnostics` for each violation
// found. `resolver` must already be constructed over `outline`'s own
// ModuleSymbolContext (own decls + imports) -- see interface.cpp's
// resolve_interface(), which is the sole intended caller. `already_resolved_
// imports` is that same caller's map of every already-resolved imported
// module (S3's import-wave ordering guarantees an import's module is present
// here); used to look up an imported base class's full ClassInterface
// (is_final, methods, ...) for the cross-module @final checks below --
// own-module bases are still checked straight from `outline`/`ClassDecl`,
// which is available before this module's own ClassInterface exists.
//
// Rules implemented (modules.md §5, functions-and-calls.md §1-2):
//   - value-type inheritance only from value types;
//   - no method override on value types;
//   - `Ref<T>` (non-nullable reference/interface) parameters may not
//     default to `None`;
//   - every parameter other than the conventional first `self`/`cls`
//     receiver must carry a type annotation;
//   - a `@final` class cannot be subclassed, and a `@final` method cannot be
//     overridden -- own-module and cross-module bases alike.
// Best-effort / not fully enforced (see interface.cpp's report for why):
//   - static-method override across class spaces;
//   - defaulted parameters forming a strict trailing suffix;
//   - value-type method override against a cross-module value-type base
//     (own-module only -- see check_value_type_no_override's own comment).
void validate_module(const natpy::frontend::ModuleOutline& outline, TypeResolver& resolver,
                      const std::map<std::string, ResolvedInterface>& already_resolved_imports,
                      natpy::diagnostics::DiagnosticSink& diagnostics);

// `@dataclass` declaration rules that CPython enforces when the class is created
// (classes-inheritance.md §5a, dataclasses.md §6), checked over `own` -- this module's fully
// resolved interface -- once validate_module has run:
//   - `unsafe_hash=True` with an own `__hash__`, and `order=True` with an own
//     `__lt__`/`__le__`/`__gt__`/`__ge__` (TypeError: cannot overwrite the synthesized one);
//   - `order=True` with `eq=False` (ValueError);
//   - `field(...)`: keyword arguments only, only default/default_factory/compare/hash/repr,
//     not both default and default_factory, a class/function/lambda factory, and only on a
//     `@dataclass` field;
//   - a mutable default (a list/dict/set, or an instance of an unhashable dataclass) --
//     ValueError, `default_factory` is the way to spell a fresh one per instance;
//   - a field without a default after one with a default, inherited fields included
//     (TypeError: non-default argument follows default argument);
//   - a call inside any default value (a parameter's or a field's) whose arguments cannot be
//     bound to the callee's parameters there (functions-and-calls.md §2).
void validate_dataclasses(const natpy::frontend::ModuleOutline& outline, const ResolvedInterface& own,
                          const std::map<std::string, ResolvedInterface>& already_resolved_imports,
                          natpy::diagnostics::DiagnosticSink& diagnostics);

// A @final class has no subclass and a @final method no override below it, checked on the resolved
// bases of `own`'s classes (any base spelling, implicit builtins and --lib bundles included).
void check_final_inheritance(const natpy::frontend::ModuleOutline& outline, const ResolvedInterface& own,
                             const std::map<std::string, ResolvedInterface>& already_resolved_imports,
                             natpy::diagnostics::DiagnosticSink& diagnostics);

// `@__inline__` (cpp-glue.md): the function or method is defined in the module's header, so it must be a plain
// non-generic function with a body the header can spell. Rejected: a decorated, memoized (`lru_cache`), generator,
// overloaded, abstract or enum-member definition, a value type's constructor and destructor.
void check_inline_members(const natpy::frontend::ModuleOutline& outline, const ResolvedInterface& own,
                          natpy::diagnostics::DiagnosticSink& diagnostics);

}  // namespace natpy::sema
