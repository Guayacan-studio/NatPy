// desugar_with.h -- AST-level desugaring of `with` (and `async with`)
// statements into an equivalent `try`/`except`/`if` shape, run once per
// module immediately after S2 outline extraction and before any later
// stage (S4 interface resolution, S5 body checking) ever walks the AST.
//
// Rationale (see docs/03-semantics/dunder-methods.md §9 and the Phase 7
// implementation plan): `try`/`except` already lowers straight onto C++
// `try`/`catch` via emit_try() (src/codegen/emit_source.cpp), which reads
// handler shape directly off the raw parsed AST (`node.ast->list(
// "handlers")` etc.) rather than from some intermediate IR. Reusing that
// substrate for `with` -- instead of hand-writing a second, parallel
// TypedNodeKind::With emitter -- means `with` gets try/except's exact
// exception-propagation, chained-`__context__`, and scope bookkeeping for
// free, with zero new codegen. The cheapest way to reuse it exactly is to
// never let a `With`/`AsyncWith` AST node reach checker.cpp at all: this
// pass walks every statement list in a module's AST (function/method
// bodies, if/for/while/try bodies, nested `with` bodies, ...) and replaces
// each `with EXPR as NAME: BODY` node with the sibling statement sequence
// documented in desugar_with.cpp's do_desugar_with_item.
//
// Ownership/lifetime: this mutates the AstNode tree *in place* -- every
// synthesized node is spliced directly into the existing tree (never a
// separately-owned/detached node), so it lives exactly as long as the
// enclosing ModuleOutline::ast already does, with no extra arena needed.
// Must run after extract_outline (whose own outline-level scan doesn't
// look inside statement bodies at all, so running before vs. after doesn't
// change what S2 extracts) and before check_module_bodies.
#pragma once

#include "ast.h"

namespace natpy::frontend {

// Desugars every `with`/`async with` statement found anywhere in
// `module_ast` (recursively, including inside nested function/class/control-
// flow bodies) into an equivalent try/except/if AST shape, in place.
void desugar_with_statements(AstNode& module_ast);

}  // namespace natpy::frontend
