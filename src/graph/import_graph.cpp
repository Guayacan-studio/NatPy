#include "import_graph.h"

#include <algorithm>
#include <map>
#include <optional>

namespace natpy::graph {

using natpy::diagnostics::Diagnostic;
using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::diagnostics::SourceSpan;
using natpy::diagnostics::Stage;
using natpy::frontend::ImportDecl;
using natpy::frontend::ModuleOutline;

namespace {

// Adds `to` to `from`'s adjacency list in `edges`, without duplicating an
// edge already recorded (a module can import the same target more than once
// -- e.g. `import a` and, elsewhere, `from a import X` -- and that's still
// one graph edge).
void add_edge(std::map<std::string, std::vector<std::string>>& edges, const std::string& from,
              const std::string& to) {
    std::vector<std::string>& out = edges[from];
    if (std::find(out.begin(), out.end(), to) == out.end()) {
        out.push_back(to);
    }
}

// The first import of `to` in a module whose edges say there is one, for a cycle diagnostic to point at.
const SourceSpan& import_span(const ModuleOutline& from, const std::string& to) {
    return std::find_if(from.imports.begin(), from.imports.end(), [&](const ImportDecl& imp) { return imp.module == to; })->span;
}

enum class Color { White, Gray, Black };  // White, not visited yet, is what a new map entry starts as

// DFS white/gray/black cycle detection: a directed graph has a cycle iff
// this walk ever follows an edge into a node that is currently Gray (i.e.
// an ancestor still on the current recursion stack). This is equivalent in
// power to Tarjan's SCC algorithm for "does a cycle exist, and which nodes
// are on it" -- it just reports one back edge (one concrete cycle path) per
// discovered cycle rather than grouping every node of a larger SCC into a
// single report.
void dfs_detect_cycles(const std::string& node, const std::map<std::string, std::vector<std::string>>& edges,
                        std::map<std::string, Color>& color, std::vector<std::string>& stack,
                        const std::map<std::string, ModuleOutline>& outlines, bool& found_cycle,
                        DiagnosticSink& diagnostics) {
    color[node] = Color::Gray;
    stack.push_back(node);

    for (const std::string& dep : edges.at(node)) {
        if (color[dep] == Color::White) {
            dfs_detect_cycles(dep, edges, color, stack, outlines, found_cycle, diagnostics);
        } else if (color[dep] == Color::Gray) {
            found_cycle = true;
            // The cycle is the suffix of `stack` starting at `dep` (still on
            // the stack, since it's Gray), closed by returning to `dep`.
            std::string message = "import cycle detected: ";
            for (auto it = std::find(stack.begin(), stack.end(), dep); it != stack.end(); ++it) message += *it + " -> ";
            diagnostics.emplace_back(Severity::Error, Stage::Graph, message + dep, import_span(outlines.at(node), dep));
        }
        // Color::Black: already fully explored via some other path; no
        // cycle can run back through it from here.
    }

    stack.pop_back();
    color[node] = Color::Black;
}

// Longest-path-from-leaves layering: wave(m) = 0 if m has no (known-module)
// imports, else 1 + max(wave(d) for d in imports(m)). Only called once the
// graph is known to be acyclic, so the recursion always terminates.
int compute_wave(const std::string& node, const std::map<std::string, std::vector<std::string>>& edges,
                  std::map<std::string, int>& memo) {
    auto memo_it = memo.find(node);
    if (memo_it != memo.end()) return memo_it->second;

    int wave = 0;
    for (const std::string& dep : edges.at(node)) wave = std::max(wave, 1 + compute_wave(dep, edges, memo));
    memo[node] = wave;
    return wave;
}

// `NatPy::pkg::tool` cannot be both a namespace and what module `pkg` declares as `tool` (modules.md §2a). Only an
// import of the submodule brings its header, and so the namespace, next to the package's.
void report_submodule_name_clashes(const std::map<std::string, ModuleOutline>& outlines,
                                   const std::map<std::string, std::vector<std::string>>& edges, DiagnosticSink& diagnostics) {
    std::set<std::string> imported;
    for (const auto& [module, imports] : edges) imported.insert(imports.begin(), imports.end());
    for (const auto& [module, outline] : outlines) {
        const auto check = [&, &module = module](const auto& declarations) {
            for (const auto& d : declarations) {
                if (imported.count(module + "." + d.name) == 0) continue;
                diagnostics.emplace_back(Severity::Error, Stage::Graph,
                                         "'" + d.name + "' of module '" + module + "' has the name of its submodule '" + module +
                                             "." + d.name + "', and both are one C++ name: rename one of them (modules.md §2a)",
                                         d.span);
            }
        };
        check(outline.classes);
        check(outline.functions);
        check(outline.variables);
    }
}

}  // namespace

ImportGraph build_import_graph(const std::map<std::string, ModuleOutline>& outlines,
                                const std::set<std::string>& external_modules,
                                DiagnosticSink& diagnostics) {
    ImportGraph graph;

    // Every discovered module gets a (possibly empty) adjacency entry, so
    // wave computation and DFS can iterate `outlines`' key set uniformly.
    for (const auto& [dotted_name, outline] : outlines) {
        graph.edges[dotted_name];  // default-construct the empty vector
        for (const ImportDecl& imp : outline.imports) {
            if (outlines.find(imp.module) != outlines.end()) {
                // A module importing itself is still a (degenerate) cycle;
                // the DFS below reports it uniformly, no special-casing
                // needed here.
                add_edge(graph.edges, dotted_name, imp.module);
                continue;
            }
            if (external_modules.find(imp.module) != external_modules.end()) {
                // Already-resolved library-bundle module (import_graph.h's
                // header comment) -- no graph edge, no wave membership.
                continue;
            }
            diagnostics.emplace_back(Severity::Error, Stage::Graph,
                                      "unknown module '" + imp.module + "' imported by '" + dotted_name + "'",
                                      imp.span);
        }
    }

    report_submodule_name_clashes(outlines, graph.edges, diagnostics);

    std::map<std::string, Color> color;
    std::vector<std::string> stack;
    bool found_cycle = false;
    for (const auto& [dotted_name, outline] : outlines) {
        (void)outline;
        if (color[dotted_name] == Color::White) {
            dfs_detect_cycles(dotted_name, graph.edges, color, stack, outlines, found_cycle, diagnostics);
        }
    }

    if (found_cycle) {
        return graph;  // waves are undefined/meaningless over a cyclic graph
    }

    std::map<std::string, int> wave_memo;
    int max_wave = 0;
    for (const auto& [dotted_name, outline] : outlines) {
        (void)outline;
        max_wave = std::max(max_wave, compute_wave(dotted_name, graph.edges, wave_memo));
    }
    graph.waves.assign(static_cast<size_t>(max_wave) + 1, {});
    for (const auto& [dotted_name, wave] : wave_memo) {
        graph.waves[static_cast<size_t>(wave)].push_back(dotted_name);
    }

    return graph;
}

}  // namespace natpy::graph
