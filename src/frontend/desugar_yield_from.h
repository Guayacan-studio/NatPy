// desugar_yield_from.h -- AST-level lowering of the statement form of
// `yield from E` to `for __yield_from_N in E: yield __yield_from_N`
// (control-flow.md §3). Runs after `with` desugaring and before S4/S5, so the
// checker and codegen only ever see an ordinary `for` + bare `yield`.
// The expression form (`x = yield from g()`) is left in place and rejected by
// the checker.
#pragma once

#include "ast.h"

namespace natpy::frontend {

void desugar_yield_from_statements(AstNode& module_ast);

}  // namespace natpy::frontend
