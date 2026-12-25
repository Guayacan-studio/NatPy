// desugar_del.h -- `del (a, b[0])` deletes what `del a, b[0]` does, and `del []` nothing: every later stage sees a
// `Delete` whose targets are names, attributes and subscripts.
#pragma once

#include "ast.h"

namespace natpy::frontend {

void desugar_del_targets(AstNode& module_ast);

}  // namespace natpy::frontend
