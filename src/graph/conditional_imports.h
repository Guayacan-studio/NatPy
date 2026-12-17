// conditional_imports.h -- S2.6: conditional-import selection (see
// docs/04-compiler-internals/pipeline.md "S2.6" and docs/03-semantics/modules.md §9).
//
// A module-level `if`/`elif`/`else` holding only imports is resolved at compile
// time, like a C `#if`: its condition reads int/bool `Final` literal constants
// imported from other modules, exactly one arm is selected, and that arm's
// import statements are spliced into the module body in place of the `if` and
// appended to ModuleOutline::imports. Untaken arms vanish -- no graph edge, no
// include, and their modules need not exist.
//
// Runs after every outline exists and before S2.5/S3, sequentially. It reads
// other modules' outlines only for their literal Final values and their
// (already selected) import lists.
#pragma once

#include <map>
#include <string>

#include "../diagnostics/diagnostic.h"
#include "../frontend/outline.h"

namespace natpy::graph {

// Library-bundle modules have no outline; their constants and re-exports come
// from the deserialized interface instead.
struct ExternalConstants {
    std::map<std::string, natpy::frontend::LiteralConst> values;
    // local name -> (origin module, origin name)
    std::map<std::string, std::pair<std::string, std::string>> reexports;
};

// Selects every conditional-import block in every module of `outlines`, in
// place. Emits Stage::Graph diagnostics for an unresolvable or non-constant
// condition name and for a cycle between conditions.
void select_conditional_imports(std::map<std::string, natpy::frontend::ModuleOutline>& outlines,
                                const std::map<std::string, ExternalConstants>& external_modules,
                                natpy::diagnostics::DiagnosticSink& diagnostics);

}  // namespace natpy::graph
