// desugar_enum_cls.h -- the `cls` of an enum's `@classmethod` written as the enum's own name. An enum that has members
// has no subclasses, so `cls` is always that class, and `cls.RED`, `cls(1)`, `cls["RED"]` and `for m in cls` mean what they
// mean on it (docs/01-type-system/classes-inheritance.md §5). Runs in S2, before anything reads a class body.
#pragma once

#include "ast.h"

namespace natpy::frontend {

void desugar_enum_cls(AstNode& module_ast);

}  // namespace natpy::frontend
