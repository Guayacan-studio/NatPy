// definite_init.h -- definite field initialization over `__init__`
// (docs/01-type-system/classes-inheritance.md §4a).
//
// Construction is two-phase: a trivial constructor gives every field its
// storage type's empty state, and `__init__` assigns the real values. For a
// field whose empty state is a *safe* value (`0`, `None`, an enum's first
// member) that is the documented, deterministic behavior of reading a field
// early. For a field whose empty state is a sentinel nothing may observe --
// a null `Ref<T>` above all -- it is not: dereferencing one crashes.
//
// This pass rejects, at compile time, an `__init__` that can reach the end of
// its body, or a `return`, with such a field still unassigned. It is a forward
// *must*-analysis over the S5.5 CFG (cfg.h), which already models structured
// control flow and exception edges; it needs no SSA and no liveness.
//
// The guarantee is deliberately "by the time `__init__` returns", not "before
// `self` can be observed". Handing `self` to a child's constructor while a
// field pointing back at that child is still unassigned
// (`self.items = Bucket(self)`) is an ordinary, correct parent/child
// back-reference that the stricter rule would reject. A read *during*
// construction keeps the behavior §4a already documents: the deterministic
// empty state, which for a non-nullable reference means a crash on
// dereference rather than a garbage value.
#pragma once

#include <map>
#include <string>
#include <vector>

namespace natpy::diagnostics {
struct Diagnostic;
using DiagnosticSink = std::vector<Diagnostic>;
}
namespace natpy::ir {
struct TypedModule;
}
namespace natpy::sema {
struct ResolvedInterface;
}

namespace natpy::analysis {

// Checks every class in `typed`'s module that declares its own `__init__`.
// Returns false and fills `diagnostics` when any field is not definitely
// assigned; `interfaces` supplies the field types and the base chain.
bool check_definite_field_init(const natpy::ir::TypedModule& typed,
                               const std::map<std::string, natpy::sema::ResolvedInterface>& interfaces,
                               natpy::diagnostics::DiagnosticSink& diagnostics);

}  // namespace natpy::analysis
