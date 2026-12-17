// import_graph.h -- S3: import-graph assembly (see
// docs/04-compiler-internals/pipeline.md "S3 -- Import-graph assembly").
//
// A single global barrier task: given every module's ModuleOutline (S2's
// output), build the directed import graph (edge m -> d for each import of
// d by m), report unknown-module errors, run cycle detection ("any cycle is
// a compile error in v1"), and compute the topological wave schedule S4
// will later consume for parallel scheduling.
#pragma once

#include <map>
#include <set>
#include <string>
#include <vector>

#include "../diagnostics/diagnostic.h"
#include "../frontend/outline.h"

namespace natpy::graph {

struct ImportGraph {
    // Adjacency list: dotted module name -> the dotted names of the modules
    // it imports (deduplicated, edges to unknown modules excluded -- those
    // are reported as diagnostics instead, see build_import_graph()).
    std::map<std::string, std::vector<std::string>> edges;

    // Topological waves: waves[0] is every module with no (known-module)
    // imports, waves[n] is every module all of whose imports are in an
    // earlier wave. Only meaningful when the graph has no cycles -- see
    // build_import_graph()'s contract below.
    std::vector<std::vector<std::string>> waves;
};

// Builds the import graph over every module in `outlines` (keyed by dotted
// module name -- the full discovered-and-outlined module set).
//
// Emits Stage::Graph diagnostics for:
//   - an import that resolves to no module in `outlines` ("unknown module");
//   - any import cycle (a directed cycle in the graph, found via a DFS
//     white/gray/black walk -- equivalent in power to Tarjan's SCC algorithm
//     for the purpose of "does a cycle exist, and which modules are on it").
//     Each such diagnostic's message contains the substring "import cycle"
//     and names every module on the cycle, in cycle order.
//
// `waves` in the returned ImportGraph is only computed (and only meaningful)
// when no cycle was found; if a cycle diagnostic was emitted, `waves` is
// left empty -- callers should treat any diagnostic emitted here as fatal
// for this build (matching S1/S2's "stop at the first stage with errors"
// pattern in driver.cpp) and not rely on `waves`.
//
// `external_modules` names dotted modules that are valid import targets with
// no entry in `outlines` at all -- precompiled library-bundle modules
// (docs/04-compiler-internals/library-bundles.md §5.2), whose
// ResolvedInterface the driver already loaded directly from a `.ntpi` file
// before S3 runs. An import naming one of these is accepted (no "unknown
// module" diagnostic) but never becomes a graph edge/wave member: a bundle
// module is already fully resolved, so nothing about the importer's own
// wave placement depends on tracking it here, and it cannot itself be part
// of a cycle among the project's own modules by construction (its own
// imports were already resolved by whatever produced the bundle).
ImportGraph build_import_graph(const std::map<std::string, natpy::frontend::ModuleOutline>& outlines,
                                const std::set<std::string>& external_modules,
                                natpy::diagnostics::DiagnosticSink& diagnostics);

// Convenience overload for the common case (no library-bundle modules
// registered) -- equivalent to passing an empty `external_modules`.
inline ImportGraph build_import_graph(const std::map<std::string, natpy::frontend::ModuleOutline>& outlines,
                                       natpy::diagnostics::DiagnosticSink& diagnostics) {
    return build_import_graph(outlines, std::set<std::string>{}, diagnostics);
}

}  // namespace natpy::graph
