// desugar_tstring.h -- AST-level lowering of PEP 750 template strings.
//
// Every `t"..."` (a TemplateStr node) becomes an ordinary call
// `__natpy_templatelib.Template("text", __natpy_templatelib.Interpolation(value,
// "expr", conv, spec), ...)`, and the module gains
// `import string.templatelib as __natpy_templatelib`. Runs right after parsing,
// before outline extraction, so the import graph sees the synthesized import
// (strings.md §9). Each interpolated expression is moved, never copied, so it is
// still evaluated exactly once.
#pragma once

#include "ast.h"

namespace natpy::frontend {

// Returns true if any template string was rewritten.
bool desugar_template_strings(AstNode& module_ast);

}  // namespace natpy::frontend
