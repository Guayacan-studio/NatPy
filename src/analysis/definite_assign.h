// definite_assign.h -- definite assignment of function-local names
// (docs/03-semantics/control-flow.md §5).
//
// A forward must-analysis (plus a may-analysis that only picks the message)
// over the structured raw AST of each function. It rejects a read of a local
// that some path reaches unassigned, because a deferred local's storage is
// otherwise read as 0/null or throws `bad_optional_access`.
//
// It is an abstract interpreter over the statement tree rather than a CFG:
// every `finally` body is interpreted once per way of entering it (normal
// fall-through, in-flight exception, each routed jump), which is what gives
// the pyright-style precision -- a read *inside* a finally sees the merged
// state, a read *after* the statement sees only what the normal path bound.
#pragma once

#include <map>
#include <string>
#include <unordered_set>
#include <vector>

namespace natpy::diagnostics {
struct Diagnostic;
using DiagnosticSink = std::vector<Diagnostic>;
}
namespace natpy::ir {
struct TypedModule;
}
namespace natpy::frontend {
class AstNode;
}
namespace natpy::sema {
struct ResolvedInterface;
}

namespace natpy::analysis {

// Checks every function and method body of `typed` (and every def nested in
// them). Returns false and fills `diagnostics` when a read is not definitely
// assigned.
bool check_definite_assignment(natpy::ir::TypedModule& typed,
                               const std::map<std::string, natpy::sema::ResolvedInterface>& interfaces,
                               natpy::diagnostics::DiagnosticSink& diagnostics);

// Adds every name `stmt` binds in its own scope (assignment / annotated / augmented targets, tuple and starred
// elements, `for` / `with ... as` / `except ... as` targets, `del`, imports, walrus targets, nested def/class
// names) to `out`, without descending into nested scopes. Refcount elision uses it to keep a rebound parameter
// owning (refcount-elision.md Phase 4).
void collect_scope_bindings(const natpy::frontend::AstNode& stmt, std::unordered_set<std::string>& out);

}  // namespace natpy::analysis
