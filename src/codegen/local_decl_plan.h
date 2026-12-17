// local_decl_plan.h -- where S6b declares each function-scoped Python local
// (docs/03-semantics/control-flow.md §5).
//
// A Python local is function-scoped; a C++ local is block-scoped. S6b opens
// one C++ block per Python suite and, by default, declares a local at the
// first binding it emits -- correct exactly when that binding's own C++ block
// encloses every later read/write of the same value. This analysis finds the
// values for which it doesn't (a local assigned on both arms of an `if` and
// read after it, a loop target read after the loop, a walrus target, a value
// carried across loop iterations, ...) and plans an initializer-less
// declaration ahead of the statement that first touches it, in the innermost
// block that is still correct.
//
// "Value" is a web: the definitions and uses of one name tied together by
// reaching definitions over a statement-level CFG (exception edges included),
// so two independent reuses of one name (`for item in a: ...` then `for item
// in b: ...`) keep their own, narrowly scoped C++ declarations.
#pragma once

#include <map>
#include <optional>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

#include "../frontend/ast.h"
#include "../ir/typed_ir.h"
#include "../sema/types.h"

namespace natpy::codegen {

// A local S6b must declare, with no initializer, right before a statement.
struct PlannedLocalDecl {
    std::string name;
    // The local's static type, read off one of its bindings.
    std::optional<natpy::sema::ResolvedType> type;
    // The function's own `x: T` annotation for the local, when it has one --
    // preferred over `type` (it keeps nested nullability, type_mapping.h).
    const natpy::frontend::AstNode* annotation = nullptr;
};

struct LocalDeclPlan {
    // Block TypedNode (a function body or any nested suite) -> statement
    // index within it -> the declarations to emit right before that statement.
    std::unordered_map<const natpy::ir::TypedNode*, std::map<size_t, std::vector<PlannedLocalDecl>>> before_stmt;
    // Bare `x: T` AnnAssign statements (no value) whose local this plan
    // declares itself -- S6b emits nothing at the annotation's own position.
    std::unordered_set<const natpy::frontend::AstNode*> subsumed_bare_annotations;
    // Function body Blocks already planned (a nested `def`'s body is planned
    // together with its enclosing function's).
    std::unordered_set<const natpy::ir::TypedNode*> planned_bodies;
};

// Plans `body` (a function/method body Block) and every nested `def` body
// inside it, adding the result to `plan`. A no-op for a body already planned.
void plan_local_declarations(const natpy::ir::TypedNode& body, LocalDeclPlan& plan);

}  // namespace natpy::codegen
