#include "driver.h"

#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <functional>
#include <initializer_list>
#include <iterator>
#include <map>
#include <numeric>
#include <optional>
#include <set>
#include <sstream>
#include <string>
#include <vector>

#include "../analysis/class_cycles.h"
#include "../analysis/conversion_verify.h"
#include "../analysis/definite_assign.h"
#include "../analysis/definite_init.h"
#include "../analysis/noexcept_inference.h"
#include "../analysis/operand_use.h"
#include "../analysis/ownership_verify.h"
#include "../analysis/local_ints.h"
#include "../analysis/refcount_elision.h"
#include "../analysis/store_effects.h"
#include "../codegen/coroutine_bodies.h"
#include "../codegen/emit_header.h"
#include "../codegen/emit_source.h"
#include "../codegen/type_mapping.h"
#include "../discovery/module_map.h"
#include "../frontend/desugar_async.h"
#include "../frontend/desugar_del.h"
#include "../frontend/desugar_method_alias.h"
#include "../frontend/desugar_tstring.h"
#include "../frontend/desugar_with.h"
#include "../frontend/desugar_yield_from.h"
#include "../frontend/outline.h"
#include "../frontend/parser.h"
#include "../frontend/unsupported_syntax.h"
#include "../graph/conditional_imports.h"
#include "../graph/import_graph.h"
#include "../graph/module_refs.h"
#include "../ir/typed_ir.h"
#include "../sema/checker.h"
#include "../sema/interface.h"
#include "../sema/interface_io.h"
#include "../sema/match_lowering.h"
#include "../sema/redefinitions.h"
#include "atomic_file.h"
#include "backend_build.h"
#include "bundle_merge.h"
#include "file_groups.h"
#include "incremental.h"
#include "install_layout.h"
#include "library_bundle.h"
#include "log.h"
#include "long_path.h"
#include "native_build.h"
#include "pch_freshness.h"
#include "request_checks.h"
#include "thread_pool.h"
#include "vs_project.h"

namespace natpy::driver {

using natpy::diagnostics::Diagnostic;
using natpy::diagnostics::Severity;
using natpy::diagnostics::SourceSpan;
using natpy::diagnostics::Stage;
using natpy::frontend::ModuleOutline;
using natpy::sema::ResolvedInterface;

namespace fs = std::filesystem;

namespace {

// Moves the diagnostics of one stage or module to the run's; true when there were any.
bool move_diagnostics(std::vector<Diagnostic>& from, std::vector<Diagnostic>& to) {
    const bool any = !from.empty();
    to.insert(to.end(), std::make_move_iterator(from.begin()), std::make_move_iterator(from.end()));
    from.clear();
    return any;
}

// 0 ... count-1: the items of a parallel_for that fills one slot per item.
std::vector<std::size_t> indices_of(std::size_t count) {
    std::vector<std::size_t> indices(count);
    std::iota(indices.begin(), indices.end(), std::size_t{0});
    return indices;
}

// The key every recorded build state is valid under (incremental.h): the content of the natpy executable -- a
// development version string names many different builds -- this run's options that can change an artifact, and the
// environment variables the compilers, linkers and natpy itself read for search paths, SDKs and flags.
std::string build_config_key(const natpy::cli::Config& config, const std::string& executable_path) {
    ContentHash hash;
    hash.field("natpy");
    hash.field(incremental::hash_file(executable_path).value_or("unknown executable"));
    hash.field("options");
    for (const std::string& token : config.build_options) hash.field(token);
    hash.field("environment");
    static const char* const kBuildEnvironment[] = {
        "CPATH", "C_INCLUDE_PATH", "CPLUS_INCLUDE_PATH", "OBJC_INCLUDE_PATH", "LIBRARY_PATH", "SDKROOT",
        "DEVELOPER_DIR", "MACOSX_DEPLOYMENT_TARGET", "IPHONEOS_DEPLOYMENT_TARGET", "INCLUDE", "LIB", "LIBPATH",
        "EXTERNAL_INCLUDE", "CL", "_CL_", "LINK", "_LINK_", "NATPY_ARCHIVE_SPLIT_BYTES"};
    for (const char* name : kBuildEnvironment) {
        const std::optional<std::string> value = process_environment(name);
        hash.field(name);
        hash.field(value.has_value() ? "=" + *value : "unset");
    }
    return hash.hex();
}

// --clean: removes every file and directory the last recorded build of `out_dir` wrote, and its build state. Nothing
// else is touched, so a user's own files survive. The recorded paths are absolute (save_build_state); an entry of a
// damaged state that is not would name something relative to the working directory, and is left alone.
void clean_recorded_outputs(const std::string& out_dir) {
    std::error_code ec;
    for (const std::string& path : natpy::driver::incremental::recorded_files(out_dir)) {
        if (fs::path(path).is_absolute()) fs::remove_all(extended_path(fs::path(path)), ec);
    }
    fs::remove_all(extended_path(natpy::driver::incremental::state_dir(out_dir)), ec);
}

}  // namespace

// `cold_front_end` forces S4-S5.5 over every module even when a build state could be reused: an incremental front
// end that meets anything it cannot reuse exactly -- a diagnostic, a changed address-taken set -- runs the build again
// this way, so its diagnostics and output are the ones a cold build gives.
static RunResult run_with(const natpy::cli::Config& config, const std::string& executable_path, bool cold_front_end) {
    // --bundle-merge (library-bundles.md §5.4a) is a wholly distinct mode:
    // no module discovery, no S1-S7 pipeline, no toolchain resolution.
    if (config.bundle_merge) {
        return run_bundle_merge(config);
    }

    RunResult result;
    result.diagnostics = check_request(config);
    if (diagnostics::has_errors(result.diagnostics)) {
        result.exit_code = 2;
        return result;
    }
    const std::size_t jobs = job_count(config.jobs, process_environment);

    verbose_log(config, "S0: module discovery started");

    // S0 -- Discovery over the explicit -I roots and inputs. The stdlib is not discovered from source: it is an
    // ordinary `.natpylib` bundle (library-bundles.md §4a) registered below, after every explicit --lib so a
    // project or another bundle can shadow a stdlib module by name.
    const std::string install_prefix = resolve_install_prefix(executable_path, config.version);
    // Which bundles the build uses (library-bundles.md §5.2): every explicit --lib, then the bundles found by
    // --lib-search and --venv, then the implicit stdlib. --check and -c need only interfaces and headers, which
    // every flavor carries identically, and --emit library archives its own modules without linking its
    // dependencies: those three read no archive, so they accept any flavor of a searched bundle or of the stdlib and
    // an --emit library loads even its explicit bundles interface-only. Everything that links needs each bundle's
    // flavor, slot and compatibility.
    const bool library_emit = config.emit == "library";
    // A shared library links its dependencies like a program does; a static library archives only its own modules.
    const bool static_library_emit = library_emit && config.linkage != "shared";
    const bool interface_only = config.check_only || config.compile_only || static_library_emit;
    BuildBundles bundles;
    if (!load_build_bundles(config, executable_path, install_prefix, interface_only, static_library_emit, bundles,
                            result)) {
        return result;
    }
    std::map<std::string, natpy::discovery::ModuleEntry> modules =
        natpy::discovery::discover_modules(config.source_paths, config.inputs);
    // A Visual Studio project compiles from its own directory, and its debugger resolves a `#line` path against
    // nothing else, so the `.py` files (and the diagnostics about them) are named by absolute path there.
    if (!config.emit_vcxproj.empty()) {
        for (auto& [dotted_name, entry] : modules) entry.display_path = entry.file_path;
    }

    verbose_log(config, "S0: discovered " + std::to_string(modules.size()) + " module(s)");
    for (const auto& [dotted_name, entry] : modules) {
        verbose_log(config, "  module: " + dotted_name + " -> " + entry.file_path);
    }

    // Library bundles (library-bundles.md §5.2, --lib). A bundle module never
    // goes through discovery/S1/S2 at all -- its ResolvedInterface is loaded
    // directly from a `.ntpi` file, standing in for the whole S1->S4 chain.
    // `library_resolved_interfaces` is merged into `resolved_interfaces`
    // right before the S4 wave loop starts (below), and
    // `library_module_names` is passed to build_import_graph so a project
    // module's `import <bundle module>` is accepted without an `outlines`
    // entry.
    std::map<std::string, ResolvedInterface> library_resolved_interfaces;
    std::set<std::string> library_module_names;
    for (std::size_t i = 0; i < bundles.loaded.size(); ++i) {
        for (const auto& [dotted_name, iface] : bundles.loaded[i].interfaces) {
            library_module_names.insert(dotted_name);
            auto [it, inserted] = library_resolved_interfaces.emplace(dotted_name, iface);
            if (inserted) it->second.from_stdlib = bundles.is_stdlib(i);
        }
    }

    if (modules.empty()) {
        result.diagnostics.emplace_back(
            Severity::Error, Stage::Internal,
            "no input modules found (check -I source paths and the given inputs)");
        result.exit_code = 1;
        return result;
    }

    // File groups (project-config.md, "File groups"): the files each group selects, checked before any work is done so a
    // pattern that selects nothing, or a group the build cannot honor, fails fast. A group's file is one of the
    // modules this build emits or an extra native source.
    FileGroupMembers file_group_members;
    if (!config.file_groups.empty()) {
        std::set<std::string> source_keys;
        for (const auto& [dotted_name, entry] : modules) source_keys.insert(file_group_key(entry.file_path));
        for (const std::string& source : config.extra_sources) source_keys.insert(file_group_key(source));
        std::error_code cwd_ec;
        file_group_members =
            expand_file_groups(config.file_groups, fs::current_path(cwd_ec), source_keys, config.flto);
        if (!file_group_members.error.empty()) {
            result.diagnostics.emplace_back(Severity::Error, Stage::Config, file_group_members.error);
            result.exit_code = 2;
            return result;
        }
    }

    // S1 -- Parse every discovered module, then S2 -- Outline extraction,
    // chained directly after S1 for each module while its AST is still hot
    // (pipeline.md §6: "S2 chains directly after S1 on the same worker").
    // Fanned out across the -j worker pool: each module's parse+outline+
    // desugar job touches only its own locals (module_diagnostics/
    // outline_diagnostics/ModuleOutline) below, so no synchronization is
    // needed inside the job body -- including the native-bridge parse call,
    // which runs against that worker thread's own CPython subinterpreter
    // (parser_native.cpp's per-thread Py_NewInterpreterFromConfig, PEP 684)
    // rather than one shared, lock-needing interpreter. A failure in one
    // module does not stop the others from being attempted, so a single
    // invocation surfaces every diagnostic at once. extract_outline() takes
    // ownership of the AstNode (moved into the returned ModuleOutline),
    // which is what keeps every TypeExpr the outline holds from dangling --
    // the ModuleOutline itself, not a separately-owned AST, is what stays
    // alive in `outlines` for S3 (and, later, S4) to read.
    //
    // Results are merged back after the join in `module_order`'s fixed,
    // already-deterministic (map-iteration) order -- not completion order --
    // so diagnostics/output stay byte-identical between a `-j1` and a `-jN`
    // run of the same input (pipeline.md §9 invariant 4).
    struct ModuleParseResult {
        bool failed = false;
        std::vector<Diagnostic> diagnostics;
        std::optional<ModuleOutline> outline;
    };

    std::vector<std::string> module_order;
    for (const auto& [dotted_name, entry] : modules) module_order.push_back(dotted_name);
    std::vector<ModuleParseResult> parse_results(module_order.size());

    std::map<std::string, ModuleOutline> outlines;
    verbose_log(config, "S1/S2: parsing and outlining " + std::to_string(modules.size()) + " module(s)");
    auto parse_total_start = std::chrono::steady_clock::now();

    parallel_for(indices_of(module_order.size()), jobs, [&](std::size_t i) {
        const std::string& dotted_name = module_order[i];
        const natpy::discovery::ModuleEntry& entry = modules.at(dotted_name);
        ModuleParseResult& r = parse_results[i];

        verbose_log(config, "  S1: parsing " + dotted_name);
        std::optional<natpy::frontend::AstNode> ast =
            natpy::frontend::parse_module(entry.file_path, r.diagnostics,
                                          config.ast_bridge == "python" ? natpy::frontend::AstBridge::Python
                                                                        : natpy::frontend::AstBridge::Native,
                                          config.verbose, find_ast_dump_script(executable_path),
                                          entry.display_path);
        // Before any desugaring, which leaves no trace of where an `await` or an `async with` stood.
        if (!ast.has_value() || natpy::frontend::reject_unsupported_syntax(*ast, r.diagnostics)) {
            r.failed = true;
            verbose_log(config, "  S1: parse FAILED for " + dotted_name);
            return;
        }
        // t-strings lower to plain `Template(...)` calls before the outline, so the
        // synthesized `import string.templatelib` joins the import graph (strings.md §9).
        natpy::frontend::desugar_template_strings(*ast);
        // Likewise `import _async` (async.md §2).
        natpy::frontend::desugar_async(*ast, dotted_name);
        natpy::frontend::desugar_method_aliases(*ast);
        natpy::frontend::desugar_del_targets(*ast);
        verbose_log(config, "  S2: extracting outline for " + dotted_name);

        std::vector<Diagnostic> outline_diagnostics;
        ModuleOutline outline =
            natpy::frontend::extract_outline(std::move(*ast), dotted_name, outline_diagnostics);
        r.failed = move_diagnostics(outline_diagnostics, r.diagnostics);
        verbose_log(config, "  S2: outline " + std::string(r.failed ? "FAILED" : "ok") + " for " + dotted_name + " (" +
                                std::to_string(outline.classes.size()) + " classes, " +
                                std::to_string(outline.functions.size()) + " functions, " +
                                std::to_string(outline.variables.size()) + " variables)");
        // `with` desugaring (Phase 7, dunder-methods.md §9): rewrites every
        // With/AsyncWith statement anywhere in the module's AST into an
        // equivalent try/except/if shape, in place, before S4/S5 ever see
        // the tree -- see desugar_with.h's header comment for why this has
        // to run at the AST level (so checker.cpp's existing Try-kind
        // dispatch and emit_try() codegen both apply completely unchanged)
        // and why it mutates `outline.ast` directly rather than owning a
        // separate synthesized-node arena (the synthesized nodes are
        // spliced into the same tree ModuleOutline::ast already keeps alive
        // through codegen, so no extra lifetime management is needed).
        natpy::frontend::desugar_with_statements(outline.ast);
        // Statement-form `yield from E` -> `for x in E: yield x` (control-flow.md §3).
        natpy::frontend::desugar_yield_from_statements(outline.ast);
        r.outline.emplace(std::move(outline));
    });

    for (std::size_t i = 0; i < module_order.size(); ++i) {
        ModuleParseResult& r = parse_results[i];
        move_diagnostics(r.diagnostics, result.diagnostics);
        if (r.failed) {
            result.exit_code = 1;
        } else {
            outlines.emplace(module_order[i], std::move(*r.outline));
        }
    }
    result.timing.parse_ms =
        std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - parse_total_start).count();
    if (result.exit_code != 0) return result;

    // S2.6 -- Conditional-import selection (modules.md §9): splice each module-level
    // conditional-import block's selected arm into its module before S2.5 computes which names a
    // module already binds and before S3 turns imports into graph edges.
    verbose_log(config, "S2.6: selecting conditional imports");
    {
        std::map<std::string, natpy::graph::ExternalConstants> external_constants;
        for (const auto& [dotted_name, iface] : library_resolved_interfaces) {
            natpy::graph::ExternalConstants& ext = external_constants[dotted_name];
            ext.values = iface.literal_final_values;
            for (const auto& [local, ro] : iface.reexports) ext.reexports[local] = {ro.module, ro.name};
        }
        std::vector<Diagnostic> selection_diagnostics;
        natpy::graph::select_conditional_imports(outlines, external_constants, selection_diagnostics);
        if (move_diagnostics(selection_diagnostics, result.diagnostics)) {
            result.exit_code = 1;
            return result;
        }
    }

    verbose_log(config, "S2.4: resolving submodule references");

    // S2.4 -- `import os` + `os.path.join(...)`, `import a.b.c` + `a.b.c.f()` and `from os import path`
    // name a nested module; rewrite them to ordinary module bindings before the import graph is built
    // (modules.md §2a). A symbol the parent module declares itself wins over a same-named submodule.
    {
        auto module_exists = [&](const std::string& name) {
            return outlines.count(name) != 0 || library_module_names.count(name) != 0;
        };
        auto defines_symbol = [&](const std::string& module, const std::string& name) {
            if (const auto it = outlines.find(module); it != outlines.end()) {
                const ModuleOutline& o = it->second;
                for (const auto& c : o.classes) if (c.name == name) return true;
                for (const auto& f : o.functions) if (f.name == name) return true;
                for (const auto& v : o.variables) if (v.name == name) return true;
                for (const auto& imp : o.imports) {
                    // What a package imports from itself (`from . import b`) are its submodules, not symbols.
                    if (imp.kind != natpy::frontend::ImportKind::FromImport || imp.module == module) continue;
                    for (const auto& sym : imp.symbols) {
                        if (sym.alias.value_or(sym.name) == name) return true;
                    }
                }
                return false;
            }
            if (const auto it = library_resolved_interfaces.find(module); it != library_resolved_interfaces.end()) {
                const ResolvedInterface& i = it->second;
                return i.classes.count(name) != 0 || i.functions.count(name) != 0 || i.variables.count(name) != 0 ||
                       i.reexports.count(name) != 0;
            }
            return false;
        };
        natpy::graph::resolve_submodule_references(outlines, module_exists, defines_symbol);
    }

    verbose_log(config, "S2.5: synthesizing implicit builtins imports");

    // S2.5 -- Implicit `builtins` import (05-stdlib/overview.md: every
    // builtins symbol is in scope by default, same as CPython). For every
    // discovered module other than `builtins` itself, synthesize a
    // `from builtins import <name>` edge for each of builtins' own
    // top-level classes/functions/variables -- but only for a name the
    // module doesn't already bind itself (an own top-level class/function/
    // variable of the same name) or already import explicitly under a
    // different alias-free binding, so ordinary shadowing (a local
    // redefinition wins) is preserved. Synthesized *before* S3 so the
    // implicit dependency becomes a real import-graph edge (guarantees
    // `builtins` resolves in an earlier wave than anything that uses it),
    // and appended after the module's own declared imports so an explicit
    // `from builtins import X` the user already wrote is never duplicated.
    // `builtins` is either a source module in this build or, when the stdlib comes from a
    // .natpylib bundle, a library interface whose top-level names carry the same list.
    std::vector<std::string> builtins_names;
    const auto name_all = [&](const auto& declarations) {
        for (const auto& declaration : declarations) builtins_names.push_back(declaration.name);
    };
    const auto key_all = [&](const auto& declarations) {
        for (const auto& [name, declaration] : declarations) builtins_names.push_back(name);
    };
    if (const auto source = outlines.find("builtins"); source != outlines.end()) {
        name_all(source->second.classes);
        name_all(source->second.functions);
        name_all(source->second.variables);
    } else if (const auto bundled = library_resolved_interfaces.find("builtins");
               bundled != library_resolved_interfaces.end()) {
        key_all(bundled->second.classes);
        key_all(bundled->second.functions);
        key_all(bundled->second.variables);
    }
    for (auto& [dotted_name, outline] : outlines) {
        if (dotted_name == "builtins") continue;
        std::set<std::string> own_names;
        for (const auto& c : outline.classes) own_names.insert(c.name);
        for (const auto& f : outline.functions) own_names.insert(f.name);
        for (const auto& v : outline.variables) own_names.insert(v.name);
        for (const auto& imp : outline.imports) {
            for (const auto& sym : imp.symbols) own_names.insert(sym.alias.value_or(sym.name));
        }
        natpy::frontend::ImportDecl implicit_import;
        implicit_import.kind = natpy::frontend::ImportKind::FromImport;
        implicit_import.module = "builtins";
        implicit_import.implicit = true;
        for (const std::string& name : builtins_names) {
            if (own_names.count(name) != 0) continue;  // already shadowed -- leave it alone
            natpy::frontend::ImportedSymbol sym;
            sym.name = name;
            implicit_import.symbols.push_back(std::move(sym));
        }
        if (!implicit_import.symbols.empty()) outline.imports.push_back(std::move(implicit_import));
    }

    verbose_log(config, "S3: building import graph over " + std::to_string(outlines.size()) + " module(s)");

    // S3 -- Import-graph assembly: a single global barrier task over every
    // module's outline import list (unknown-module errors, cycle detection,
    // topological waves for S4).
    std::vector<Diagnostic> graph_diagnostics;
    natpy::graph::ImportGraph import_graph =
        natpy::graph::build_import_graph(outlines, library_module_names, graph_diagnostics);
    if (move_diagnostics(graph_diagnostics, result.diagnostics)) {
        result.exit_code = 1;
        return result;
    }

    // S4 -- Interface resolution: process every module in `import_graph`'s
    // topological wave order (wave 0 first), threading previously-resolved
    // imports' interfaces forward -- a module in wave N only imports modules
    // in waves < N (S3's own guarantee), so by the time a module is resolved
    // every one of its imports is already in `resolved_interfaces`
    // (pipeline.md "S4 -- Interface resolution"). `outlines` (declared
    // above, still in scope) owns every ModuleOutline's AST, which every
    // TypeExpr resolved here points into -- it must stay alive across this
    // loop, which it does simply by being a local variable of this function.
    verbose_log(config, "S3: computed " + std::to_string(import_graph.waves.size()) + " wave(s)");
    for (std::size_t wi = 0; wi < import_graph.waves.size(); ++wi) {
        std::string wave_modules;
        for (const std::string& module : import_graph.waves[wi]) wave_modules += " " + module;
        verbose_log(config, "  wave " + std::to_string(wi) + ":" + wave_modules);
    }

    std::string out_dir = !config.out_dir.empty() ? config.out_dir : "natpy-out";

    // Incremental build state (pipeline.md §7): what the last successful build of `out_dir` produced, keyed by the
    // content of its inputs -- never by a file time (AGENTS.md rule 11). A Visual Studio project leaves rebuild
    // decisions to MSBuild.
    namespace incremental = natpy::driver::incremental;
    if (config.clean) clean_recorded_outputs(out_dir);
    const bool incremental_build = !config.no_incremental && config.emit_vcxproj.empty();
    const incremental::BuildState previous_state =
        incremental_build ? incremental::load_state(out_dir, build_config_key(config, executable_path))
                          : incremental::BuildState{};
    incremental::BuildState next_state;
    next_state.config_key = previous_state.config_key;
    std::set<std::string> redefined;  // sema/redefinitions.h, of the whole program
    std::vector<std::string> written_files;  // every output of this build, for the next --clean
    auto save_build_state = [&]() {
        if (!incremental_build) return;
        std::vector<std::string> files;
        std::error_code abs_ec;
        for (const std::string& file : written_files) {
            files.push_back(fs::absolute(fs::path(file), abs_ec).lexically_normal().string());
        }
        std::sort(files.begin(), files.end());
        files.erase(std::unique(files.begin(), files.end()), files.end());
        next_state.files = std::move(files);
        next_state.redefined_methods.assign(redefined.begin(), redefined.end());
        if (!incremental::save_state(out_dir, next_state)) {
            verbose_log(config, "S7: could not record the build state in " + incremental::state_dir(out_dir).string());
        }
    };

    std::map<std::string, ResolvedInterface> resolved_interfaces = library_resolved_interfaces;
    std::map<std::string, natpy::ir::TypedModule> typed_modules;
    std::map<std::string, natpy::analysis::AddressTaken> module_address_taken;  // collected before S5.5 rewrites it
    // S4 of one module (pipeline.md "S4 -- Interface resolution"): every import is already in `resolved_interfaces`.
    auto resolve_module = [&](ModuleOutline& outline, std::vector<Diagnostic>& diagnostics) -> ResolvedInterface {
        // Module-qualified references that need more than the bare name: a re-exported `m.X`
        // (`os.PathLike`), `m.Cls.make`, `m.Color.RED`, `f = m.helper` (modules.md §2b). Every import
        // is in an earlier wave, so its interface, and the origin's, are already in `resolved_interfaces`.
        natpy::graph::resolve_module_qualified_references(
            outline,
            [&](const std::string& module, const std::string& name) -> std::optional<natpy::graph::ModuleSymbolRef> {
                using Kind = natpy::graph::ModuleSymbolRef::Kind;
                const auto iface_it = resolved_interfaces.find(module);
                if (iface_it == resolved_interfaces.end()) return std::nullopt;
                std::string origin_module = module;
                std::string origin_name = name;
                std::optional<Kind> kind;
                if (const auto rx = iface_it->second.reexports.find(name); rx != iface_it->second.reexports.end()) {
                    const auto& origin = rx->second;
                    origin_module = origin.module;
                    origin_name = origin.name;
                    using RKind = natpy::sema::ReexportOrigin::Kind;
                    kind = origin.kind == RKind::Class      ? Kind::Class
                           : origin.kind == RKind::Function ? Kind::Function
                           : origin.kind == RKind::Variable ? Kind::Variable
                                                            : Kind::Other;
                } else {
                    const ResolvedInterface& i = iface_it->second;
                    if (i.decorators.count(name) != 0) return std::nullopt;
                    kind = i.classes.count(name) != 0     ? Kind::Class
                           : i.functions.count(name) != 0 ? Kind::Function
                           : i.variables.count(name) != 0 ? Kind::Variable
                                                          : Kind::Other;
                }
                if (resolved_interfaces.count(origin_module) == 0 ||
                    natpy::sema::is_external_intrinsic_module(origin_module) ||
                    natpy::sema::is_stdlib_intrinsic_symbol(origin_module, origin_name)) {
                    return std::nullopt;
                }
                return natpy::graph::ModuleSymbolRef{origin_module, origin_name, *kind};
            });
        ResolvedInterface iface = natpy::sema::resolve_interface(outline, resolved_interfaces, diagnostics);
        // The stdlib's own build: its modules are the stdlib's (ResolvedInterface::from_stdlib).
        iface.from_stdlib = config.lib_name == "natpy_stdlib";
        return iface;
    };
    // S5.6 of one module: its Final-constant constexpr text, which an importer's omitted argument renders (below).
    auto precompute_final_text = [&](const std::string& dotted_name) {
        ResolvedInterface& iface = resolved_interfaces.at(dotted_name);
        for (const natpy::codegen::ConstexprFinalDecl& decl : natpy::codegen::constexpr_final_module_decls(
                 outlines.at(dotted_name), iface, &resolved_interfaces)) {
            iface.constexpr_final_var_text[decl.name] = decl.text;
            if (decl.value.has_value()) iface.final_ints[decl.name] = *decl.value;
        }
    };
    // S5 of one module (pipeline.md "S5 -- Body type-check and lowering").
    auto check_module = [&](const std::string& dotted_name, std::vector<Diagnostic>& diagnostics) {
        ModuleOutline& outline = outlines.at(dotted_name);
        const ResolvedInterface& own = resolved_interfaces.at(dotted_name);
        if (!natpy::sema::lower_match_statements(outline, own, resolved_interfaces, diagnostics)) {
            return natpy::ir::TypedModule{};
        }
        return natpy::sema::check_module_bodies(outline, own, resolved_interfaces, diagnostics);
    };

    // What subclasses redefine, program-wide, on every class (redefinitions.h): S5 and S6 of every module read it.
    auto record_module_redefinitions = [&](const std::string& dotted_name) {
        natpy::sema::record_redefinitions(resolved_interfaces.at(dotted_name), redefined,
                                          /*own=*/outlines.count(dotted_name) != 0, /*open=*/config.emit == "library");
    };
    auto record_program_redefinitions = [&](std::set<std::string> methods) {
        redefined = std::move(methods);
        for (const auto& [dotted_name, iface] : resolved_interfaces) record_module_redefinitions(dotted_name);
    };

    // Everything between S5 and S6 over the modules of `typed`: the whole program of a cold build, or one import wave of
    // an incremental one, whose `recorded` address-taken set and `settled` modules (run_refcount_elision) are the last
    // build's. False, with the diagnostics in `sink`, when a check fails; each one runs over every module first.
    using TypedModules = std::map<std::string, natpy::ir::TypedModule>;
    auto analyze_modules = [&](TypedModules& typed, std::vector<Diagnostic>& sink,
                               const natpy::analysis::AddressTaken* recorded, const std::set<std::string>* settled) {
        const bool whole_program = recorded == nullptr;
        const auto every_module = [&](auto check) {
            bool ok = true;
            for (auto& [dotted_name, module] : typed) ok &= check(module);
            return ok;
        };
        const auto passed = [&](std::initializer_list<std::pair<const char*, std::function<bool()>>> checks) {
            for (const auto& [name, check] : checks) {
                const bool ok = check();
                verbose_log(config, std::string(name) + (ok ? " ok" : " FAILED"));
                if (!ok) return false;
            }
            return true;
        };
        for (const auto& [dotted_name, module] : typed) {
            resolved_interfaces.at(dotted_name).protocol_tests = module.protocol_tests;
        }
        const bool language_ok = passed({
            // Every field is set in `__init__` (classes-inheritance.md §4a).
            {"S5.4: definite field initialization",
             [&] {
                 return every_module([&](auto& module) {
                     return natpy::analysis::check_definite_field_init(module, resolved_interfaces, sink);
                 });
             }},
            // Every function-local name is bound before it is read (control-flow.md §5).
            {"S5.4b: definite assignment",
             [&] {
                 std::vector<natpy::ir::TypedModule*> order;
                 for (auto& [dotted_name, module] : typed) order.push_back(&module);
                 std::vector<std::vector<Diagnostic>> sinks(order.size());
                 std::vector<char> bound(order.size());
                 parallel_for(indices_of(order.size()), jobs, [&](std::size_t i) {
                     bound[i] = natpy::analysis::check_definite_assignment(*order[i], resolved_interfaces, sinks[i]);
                 });
                 for (std::vector<Diagnostic>& found : sinks) move_diagnostics(found, sink);
                 return std::find(bound.begin(), bound.end(), 0) == bound.end();
             }},
            // An incremental build looks at the whole program once every wave is resolved.
            {"S5: isinstance() against a Protocol",
             [&] { return !whole_program || natpy::sema::check_protocol_tests(resolved_interfaces, sink); }},
            // Every value reaches its slot as its slot's type (conversion-ir.md §4).
            {"S5.4c: conversion check",
             [&] {
                 bool ok = true;
                 if (natpy::ir::verify_requested()) {
                     ok = every_module([&](auto& module) {
                         return natpy::analysis::verify_conversions(module, resolved_interfaces, sink);
                     });
                 }
                 return ok;
             }},
            // Before --check returns: the getter contract it enforces is language semantics. Before S5.5, whose exception
            // edges read its per-node facts (noexcept-inference.md).
            {"S5.7: noexcept inference",
             [&] {
                 return natpy::analysis::run_noexcept_inference(typed, resolved_interfaces, import_graph.waves, config,
                                                                sink);
             }},
        });
        if (!language_ok || config.check_only) return language_ok;

        for (auto& [dotted_name, module] : typed) {
            // -fnative-numbers (primitives.md §5) changes how this build's own modules compute, before any of their text
            // is rendered. S5.6: the module's Final constants, whose text an importer's omitted argument renders
            // (ResolvedInterface::constexpr_final_var_text); it is saved in the `.ntpi`, so a bundle's or a reused
            // module's constants render the same way.
            module.native_numbers = config.native_numbers;
            precompute_final_text(dotted_name);
            module_address_taken[dotted_name] = natpy::analysis::collect_address_taken(module);
        }
        // S5.5 (refcount-elision.md): the move/borrow lowering decisions S6 reads; a no-op under -fno-refcount-opt.
        natpy::analysis::run_refcount_elision(typed, resolved_interfaces, config, recorded, settled);
        // S5.8 (store-effects.md): the field and module-variable reads that must hold their own reference. After S5.5,
        // whose borrowed parameters release nothing.
        natpy::analysis::run_store_effects(typed, resolved_interfaces, import_graph.waves, config);
        // S5.9 (ownership-ir.md): what each expression does with its operands' values, which decides the form of the
        // temporaries S6b writes. After S5.5's borrowed parameters.
        for (auto& [dotted_name, module] : typed) natpy::analysis::run_operand_use(module, resolved_interfaces);
        // S5.10 (operator-ir.md §4): what each `int` local can hold where it is read, by which S6b writes plain
        // arithmetic.
        {
            std::vector<natpy::ir::TypedModule*> order;
            for (auto& [dotted_name, module] : typed) order.push_back(&module);
            parallel_for(indices_of(order.size()), jobs, [&](std::size_t i) {
                natpy::analysis::run_local_ints(*order[i], outlines.at(order[i]->dotted_name), resolved_interfaces);
            });
        }
        // The interfaces now hold S5.7's and S5.5's facts, which their fingerprints cover; in wave order, so an importer
        // picks up its imports' updated ones.
        for (const std::vector<std::string>& wave : import_graph.waves) {
            for (const std::string& dotted_name : wave) {
                if (typed.count(dotted_name) == 0) continue;
                natpy::sema::recompute_fp_iface(resolved_interfaces.at(dotted_name), outlines.at(dotted_name),
                                                resolved_interfaces);
            }
        }
        return passed({{"S5.9: ownership check", [&] {
                            bool ok = true;
                            if (natpy::ir::verify_requested()) {
                                ok = every_module([&](auto& module) { return natpy::analysis::verify_ownership(module, sink); });
                            }
                            return ok;
                        }}});
    };

    // S4-S5.5 over every module, stage by stage: a cold build, and the fallback of an incremental one. False when a
    // module failed (its diagnostics are in `result`).
    auto cold_front_end_pass = [&]() -> bool {
        verbose_log(config, "S4: resolving interfaces");

        // Seeded with every registered library bundle's already-resolved
        // interfaces (library-bundles.md §5.2) before the wave loop below adds
        // the project's own -- a project module importing a bundle module finds
        // it already present, with no S4 work of its own to do.
        // The outer wave loop stays sequential (a cheap barrier -- waves are few
        // even at hundreds of modules); each wave's modules have no ordering
        // constraints among themselves (S3's own guarantee: a module in wave N
        // only imports modules in waves < N, all already merged into
        // `resolved_interfaces` by the time this wave's parallel_for reads it
        // below), so the *inner* per-module resolution fans out across the -j
        // worker pool. Results merge back into `resolved_interfaces` in the
        // wave's own fixed element order after each wave's join -- not
        // completion order -- keeping output/diagnostics byte-identical to a
        // serial run (pipeline.md §9 invariant 4).
        for (const std::vector<std::string>& wave : import_graph.waves) {
            std::vector<std::vector<Diagnostic>> sinks(wave.size());
            std::vector<std::optional<ResolvedInterface>> ifaces(wave.size());
            parallel_for(indices_of(wave.size()), jobs, [&](std::size_t i) {
                verbose_log(config, "  S4: resolving " + wave[i]);
                ifaces[i] = resolve_module(outlines.at(wave[i]), sinks[i]);
            });
            for (std::size_t i = 0; i < wave.size(); ++i) {
                if (move_diagnostics(sinks[i], result.diagnostics)) result.exit_code = 1;
                // A project module shadows a same-named bundle module (modules.md, module-resolution.md §2).
                resolved_interfaces.insert_or_assign(wave[i], std::move(*ifaces[i]));
            }
        }
        if (result.exit_code != 0) return false;

        record_program_redefinitions(natpy::sema::redefined_methods(resolved_interfaces));

        verbose_log(config, "S5: type-checking " + std::to_string(outlines.size()) + " module(s)");

        // S5 -- Body type-check and lowering: per module (any order -- bodies
        // don't cross-depend the way interfaces do, pipeline.md "S5 -- Body
        // type-check and lowering"), walk the module's full AST (still owned by
        // `outlines`, reused rather than reparsed) using its own
        // ResolvedInterface plus its imports' -- both already available now
        // that every module's S4 has completed. The Typed Module IR each call
        // produces isn't consumed by anything yet (Phase 6 / S6 codegen); only
        // its diagnostics matter here.
        // Every module's S4 is done, so this is a single parallel_for over the
        // whole module set (no waves needed -- unlike S4, no module's S5 depends
        // on another module's S5, only on the now-fully-populated
        // `resolved_interfaces`, read-only for the rest of this stage). Results
        // merge back in `outlines`' fixed map-iteration order after the join.
        std::vector<std::string> check_order;
        for (const auto& [dotted_name, outline] : outlines) check_order.push_back(dotted_name);
        std::vector<std::vector<Diagnostic>> check_sinks(check_order.size());
        std::vector<std::optional<natpy::ir::TypedModule>> checked(check_order.size());
        parallel_for(indices_of(check_order.size()), jobs, [&](std::size_t i) {
            verbose_log(config, "  S5: checking " + check_order[i]);
            checked[i] = check_module(check_order[i], check_sinks[i]);
        });
        for (std::size_t i = 0; i < check_order.size(); ++i) {
            if (move_diagnostics(check_sinks[i], result.diagnostics)) result.exit_code = 1;
            typed_modules.emplace(check_order[i], std::move(*checked[i]));
        }
        if (result.exit_code != 0) {
            verbose_log(config, "S5: type-checking FAILED");
            return false;
        }
        verbose_log(config, "S5: type-checking ok");

        return analyze_modules(typed_modules, result.diagnostics, nullptr, nullptr);
    };
    // The interface content each module currently has, as its importers' keys hash it: a project module's fp_own
    // (interface_content_text), a bundle module's fp_iface.
    std::map<std::string, std::string> module_fingerprints;
    auto fingerprint_of = [&](const std::string& dotted_name) -> std::string {
        const auto it = module_fingerprints.find(dotted_name);   // a project module: it is in an earlier wave
        if (it != module_fingerprints.end()) return it->second;
        return "bundle:" + std::to_string(resolved_interfaces.at(dotted_name).fp_iface);
    };
    // A module's front-end key: its source's content and the interface content of every module it reaches through
    // imports -- transitively, since S5 reads any class reachable from an imported signature.
    auto module_key = [&](const std::string& dotted_name) {
        std::set<std::string> closure;
        std::vector<std::string> pending = {dotted_name};
        while (!pending.empty()) {
            const std::string current = pending.back();
            pending.pop_back();
            auto outline_it = outlines.find(current);
            if (outline_it == outlines.end()) continue;  // a bundle's own imports are part of its content
            for (const auto& imp : outline_it->second.imports) {
                if (closure.insert(imp.module).second) pending.push_back(imp.module);
            }
        }
        ContentHash hash;
        hash.field("module");
        hash.field(modules.at(dotted_name).file_path);
        hash.field(modules.at(dotted_name).display_path);  // the emitted `#line` directives name it
        hash.field(incremental::hash_file(modules.at(dotted_name).file_path).value_or("unreadable"));
        for (const std::string& dep : closure) {
            hash.field(dep);
            hash.field(fingerprint_of(dep));
        }
        return hash.hex();
    };
    auto own_fingerprint = [&](const std::string& dotted_name) {
        ContentHash hash;
        hash.field(natpy::sema::interface_content_text(resolved_interfaces.at(dotted_name)));
        return hash.hex();
    };

    // Project modules this build reused rather than ran S4-S6 on (their `.h`/`.cpp` stay as the last build wrote
    // them), and the address-taken set every module of the last build contributed.
    std::set<std::string> reused_modules;
    natpy::analysis::AddressTaken recorded_address_taken;
    for (const auto& [name, record] : previous_state.modules) {
        recorded_address_taken.methods.insert(record.address_taken_methods.begin(), record.address_taken_methods.end());
        recorded_address_taken.free_functions.insert(record.address_taken_functions.begin(),
                                                     record.address_taken_functions.end());
    }

    // An incremental front end (pipeline.md §7): in import-wave order, a module whose key and emitted files are what
    // the last build recorded reloads its saved interface; every other one runs S4-S5.5, with every earlier wave's
    // interfaces final. False when it met something only a cold front end reproduces exactly.
    auto warm_front_end_pass = [&]() -> bool {
        verbose_log(config, "S4-S5.5: incremental front end over " + std::to_string(import_graph.waves.size()) +
                                " wave(s)");
        // The last build's redefinitions stand in until every module is resolved.
        record_program_redefinitions({previous_state.redefined_methods.begin(), previous_state.redefined_methods.end()});
        for (const std::vector<std::string>& wave : import_graph.waves) {
            std::vector<std::string> dirty;
            for (const std::string& dotted_name : wave) {
                auto record = previous_state.modules.find(dotted_name);
                std::optional<ResolvedInterface> reloaded;
                if (record != previous_state.modules.end() && module_key(dotted_name) == record->second.key &&
                    incremental::hash_file(out_dir + "/" + natpy::codegen::module_header_relpath(dotted_name)) ==
                        record->second.header_hash &&
                    incremental::hash_file(out_dir + "/" + natpy::codegen::module_source_relpath(dotted_name)) ==
                        record->second.source_hash) {
                    const fs::path ntpi = incremental::interface_path(out_dir, dotted_name);
                    std::ifstream in(extended_path(ntpi), std::ios::binary);
                    std::ostringstream bytes;
                    bytes << in.rdbuf();
                    natpy::diagnostics::DiagnosticSink ignored;
                    if (incremental::hash_file(ntpi) == record->second.ntpi_hash) {
                        reloaded = natpy::sema::deserialize_interface(bytes.str(), ignored);
                    }
                }
                if (reloaded.has_value()) {
                    reloaded->from_stdlib = config.lib_name == "natpy_stdlib";
                    resolved_interfaces.insert_or_assign(dotted_name, std::move(*reloaded));
                    record_module_redefinitions(dotted_name);
                    module_fingerprints[dotted_name] = record->second.fp_own;
                    reused_modules.insert(dotted_name);
                } else {
                    dirty.push_back(dotted_name);
                }
            }
            if (dirty.empty()) continue;

            std::vector<std::vector<Diagnostic>> sinks(dirty.size());
            std::vector<std::optional<ResolvedInterface>> ifaces(dirty.size());
            parallel_for(indices_of(dirty.size()), jobs, [&](std::size_t i) {
                verbose_log(config, "  S4: resolving " + dirty[i]);
                ifaces[i] = resolve_module(outlines.at(dirty[i]), sinks[i]);
            });
            for (std::size_t i = 0; i < dirty.size(); ++i) {
                if (!sinks[i].empty()) return false;
                resolved_interfaces.insert_or_assign(dirty[i], std::move(*ifaces[i]));
                record_module_redefinitions(dirty[i]);
            }

            std::vector<std::optional<natpy::ir::TypedModule>> checked(dirty.size());
            parallel_for(indices_of(dirty.size()), jobs, [&](std::size_t i) {
                verbose_log(config, "  S5: checking " + dirty[i]);
                checked[i] = check_module(dirty[i], sinks[i]);
            });
            TypedModules wave_typed;
            for (std::size_t i = 0; i < dirty.size(); ++i) {
                if (!sinks[i].empty()) return false;
                wave_typed.emplace(dirty[i], std::move(*checked[i]));
            }
            std::set<std::string> settled;
            for (const auto& [dotted_name, outline] : outlines) {
                if (wave_typed.count(dotted_name) == 0) settled.insert(dotted_name);
            }
            std::vector<Diagnostic> sink;
            if (!analyze_modules(wave_typed, sink, &recorded_address_taken, &settled)) return false;
            for (auto& [dotted_name, typed] : wave_typed) {
                module_fingerprints[dotted_name] = own_fingerprint(dotted_name);
                typed_modules.emplace(dotted_name, std::move(typed));
            }
        }
        natpy::diagnostics::DiagnosticSink missed;
        if (!natpy::sema::check_protocol_tests(resolved_interfaces, missed)) return false;
        if (natpy::sema::redefined_methods(resolved_interfaces) != redefined) {
            verbose_log(config, "S4: what subclasses redefine changed; running the front end cold");
            return false;
        }
        // Refcount elision took the last build's address-taken set; a different one now may change any module's
        // parameter ownership.
        natpy::analysis::AddressTaken now;
        for (const std::string& dotted_name : reused_modules) {
            const incremental::ModuleRecord& record = previous_state.modules.at(dotted_name);
            now.methods.insert(record.address_taken_methods.begin(), record.address_taken_methods.end());
            now.free_functions.insert(record.address_taken_functions.begin(), record.address_taken_functions.end());
        }
        for (const auto& [dotted_name, one] : module_address_taken) {
            now.methods.insert(one.methods.begin(), one.methods.end());
            now.free_functions.insert(one.free_functions.begin(), one.free_functions.end());
        }
        if (!config.check_only && config.refcount_opt && !(now == recorded_address_taken)) {
            verbose_log(config, "S5.5: the address-taken set changed; running the front end cold");
            return false;
        }
        verbose_log(config, "S4-S5.5: reused " + std::to_string(reused_modules.size()) + "/" +
                                std::to_string(outlines.size()) + " modules");
        return true;
    };

    const bool warm_front_end = incremental_build && !cold_front_end && !previous_state.modules.empty();
    if (warm_front_end) {
        if (!warm_front_end_pass()) return run_with(config, executable_path, true);
    } else if (!cold_front_end_pass()) {
        result.exit_code = 1;
        return result;
    }
    if (config.verbose) {
        std::vector<std::string> own_modules;
        for (const auto& [dotted_name, outline] : outlines) own_modules.push_back(dotted_name);
        for (const std::string& line : natpy::analysis::report_class_cycles(resolved_interfaces, own_modules)) {
            verbose_log(config, "class cycles: " + line);
        }
    }
    if (config.check_only) {
        // --check's whole contract is "does this type-check", and it just
        // did, cleanly, for every module -- report success (cli.md §2).
        verbose_log(config, "--check: all modules passed");
        return result;
    }

    verbose_log(config, "S6: emitting C++");

    // S6a/S6b: every module type-checked cleanly, so emit its <module>.h (from the ResolvedInterface + import list only)
    // and <module>.cpp (from the Typed Module IR), both through update_file, so an unchanged render leaves the file's
    // bytes and time untouched. Fanned out across the -j worker pool: every path is unique.
    std::vector<std::string> emitted_modules;
    for (const auto& [dotted_name, outline] : outlines) emitted_modules.push_back(dotted_name);
    struct EmitResult {
        std::string error;
        int exit_code = 1;
        std::string header_hash;
        std::string source_hash;
    };
    std::vector<EmitResult> emit_results(emitted_modules.size());
    const auto write_module_file = [&](EmitResult& r, const std::string& relative, std::string text) {
        const std::string path = out_dir + "/" + relative;
        if (!config.emit_vcxproj.empty()) text = absolute_line_resets(text, relative, path);
        if (!update_file(path, text)) r.error = "failed to write '" + path + "'";
        ContentHash hash;
        hash.field(text);
        return hash.hex();
    };
    // What C++ has two functions for (codegen/coroutine_bodies.h), which no interface file records.
    std::map<std::string, ResolvedInterface> with_bodies;
    if (natpy::codegen::any_async(resolved_interfaces)) {
        with_bodies = resolved_interfaces;
        natpy::codegen::add_coroutine_bodies(with_bodies);
    }
    const std::map<std::string, ResolvedInterface>& emitted_interfaces = with_bodies.empty() ? resolved_interfaces : with_bodies;
    parallel_for(indices_of(emitted_modules.size()), jobs, [&](std::size_t i) {
        const std::string& dotted_name = emitted_modules[i];
        if (reused_modules.count(dotted_name) != 0) return;  // its files are the ones the last build emitted
        verbose_log(config, "  S6: emitting " + dotted_name);
        const ModuleOutline& outline = outlines.at(dotted_name);
        const ResolvedInterface& iface = emitted_interfaces.at(dotted_name);
        const natpy::ir::TypedModule& typed = typed_modules.at(dotted_name);
        EmitResult& r = emit_results[i];
        // The per-class `type` descriptor definitions travel from S6a to S6b: emit_header declares them, emit_source
        // defines them, so including this header costs a consumer TU no instantiation.
        std::string type_descriptor_defs;
        const bool line_directives = !config.no_line_directives;
        try {
            r.header_hash = write_module_file(
                r, natpy::codegen::module_header_relpath(dotted_name),
                natpy::codegen::emit_header(iface, outline, emitted_interfaces, typed, line_directives,
                                            &type_descriptor_defs, config.lib_name, config.forward_decl_imports));
            r.source_hash = write_module_file(
                r, natpy::codegen::module_source_relpath(dotted_name),
                natpy::codegen::emit_source(typed, iface, outline, emitted_interfaces, line_directives,
                                            type_descriptor_defs, config.forward_decl_imports));
        } catch (const std::exception& e) {
            r.error = e.what();
            r.exit_code = 4;  // cli.md §4: checked code that cannot be emitted is natpy's bug
        }
    });
    for (std::size_t i = 0; i < emitted_modules.size(); ++i) {
        const EmitResult& r = emit_results[i];
        if (!r.error.empty()) {
            result.diagnostics.emplace_back(Severity::Error, Stage::Internal,
                                             "natpy: failed to emit '" + emitted_modules[i] + "': " + r.error);
            result.exit_code = r.exit_code;
            return result;
        }
        written_files.push_back(out_dir + "/" + natpy::codegen::module_header_relpath(emitted_modules[i]));
        written_files.push_back(out_dir + "/" + natpy::codegen::module_source_relpath(emitted_modules[i]));
    }

    // What the next build needs to skip each module's front end: its key, its interface (saved beside the state) and
    // the content of everything it emitted.
    if (incremental_build) {
        for (const auto& [dotted_name, typed] : typed_modules) module_fingerprints[dotted_name] = own_fingerprint(dotted_name);
        for (std::size_t i = 0; i < emitted_modules.size(); ++i) {
            const std::string& dotted_name = emitted_modules[i];
            const fs::path ntpi = incremental::interface_path(out_dir, dotted_name);
            written_files.push_back(ntpi.string());
            if (reused_modules.count(dotted_name) != 0) {
                next_state.modules[dotted_name] = previous_state.modules.at(dotted_name);
                continue;
            }
            const std::string interface_text = natpy::sema::serialize_interface(resolved_interfaces.at(dotted_name));
            update_file(ntpi, interface_text);  // one that is not this text runs the module's front end again
            ContentHash interface_hash;
            interface_hash.field(interface_text);
            const natpy::analysis::AddressTaken& taken = module_address_taken.at(dotted_name);
            next_state.modules[dotted_name] = {module_key(dotted_name),
                                               module_fingerprints.at(dotted_name),
                                               emit_results[i].header_hash,
                                               emit_results[i].source_hash,
                                               interface_hash.hex(),
                                               {taken.methods.begin(), taken.methods.end()},
                                               {taken.free_functions.begin(), taken.free_functions.end()}};
        }
    }

    if (config.compile_only) {
        // -c's whole contract is "emit C++ only" -- every module's .h/.cpp
        // is now on disk under `out_dir`; report success (cli.md §2).
        verbose_log(config, "S6: emission complete (-c mode)");
        save_build_state();
        return result;
    }

    // S7 -- Backend / linking.
    const BackendInputs backend{config,         executable_path,    install_prefix,     out_dir,
                                jobs,           bundles,            modules,            outlines,
                                import_graph,   resolved_interfaces, emitted_modules,   file_group_members,
                                incremental_build, previous_state,  next_state,         written_files};
    if (!build_backend(backend, result)) return result;
    save_build_state();
    verbose_log(config, "compilation complete");
    return result;
}

RunResult run(const natpy::cli::Config& config, const std::string& executable_path) {
    return run_with(config, executable_path, false);
}

}  // namespace natpy::driver
