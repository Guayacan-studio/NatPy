// desugar_method_alias.h -- AST-level lowering of a class body's `other = method`, `method` a `def` above it in the
// same body, to a second `def other` with the same signature and body (classes-inheritance.md §4d): what the name is
// bound to in CPython, whatever a subclass overrides `method` with. A property is aliased with its accessors.
// Runs before the outline, which then sees two methods.
#pragma once

#include "ast.h"

namespace natpy::frontend {

void desugar_method_aliases(AstNode& module_ast);

}  // namespace natpy::frontend
