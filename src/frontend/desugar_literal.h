// desugar_literal.h -- `Literal["r", "w"]` written as the one type its values have, `str` (`str | None` with a None among
// them). Which values are listed is not checked. Runs in S2, before anything reads an annotation.
#pragma once

#include "../diagnostics/diagnostic.h"
#include "ast.h"

namespace natpy::frontend {

void desugar_literal_types(AstNode& module_ast, natpy::diagnostics::DiagnosticSink& diagnostics);

}  // namespace natpy::frontend
