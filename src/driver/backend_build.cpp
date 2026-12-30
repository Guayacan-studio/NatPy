// backend_build.cpp -- see backend_build.h.
#include "backend_build.h"

#include <algorithm>
#include <chrono>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <mutex>
#include <optional>
#include <set>
#include <sstream>
#include <utility>

#include "../backend/cxx_invoke.h"
#include "../backend/process.h"
#include "../codegen/emit_bootstrap.h"
#include "../codegen/emit_library_entry.h"
#include "../codegen/type_mapping.h"
#include "atomic_file.h"
#include "backend_settings.h"
#include "bundle_writer.h"
#include "compile_cache.h"
#include "deployment.h"
#include "flavor.h"
#include "install_layout.h"
#include "log.h"
#include "native_build.h"
#include "pch_freshness.h"
#include "request_checks.h"
#include "thread_pool.h"
#include "vs_project.h"

namespace natpy::driver {

using backend::CompilerType;
using backend::CxxInvokeRequest;
using backend::CxxInvokeResult;
using backend::EmitKind;
using diagnostics::Severity;
using diagnostics::Stage;

namespace fs = std::filesystem;

namespace {

void remove_file(const std::string& path) {
    std::error_code ec;
    fs::remove(extended_path(fs::path(path)), ec);
}

double milliseconds_since(std::chrono::steady_clock::time_point start) {
    return std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();
}

// The file a link to `output` produced: Windows linkers append `.exe` (or `.dll`) to a name without an extension.
std::string linked_output_path(const std::string& output) {
    if (fs::path(output).has_extension()) return output;
    for (const char* suffix : {"", ".exe", ".dll"}) {
        std::error_code ec;
        if (fs::is_regular_file(extended_path(fs::path(output + suffix)), ec)) return output + suffix;
    }
    return output;
}

// The emitted modules grouped into the translation units of a unity build (`--unity-build <size>`, pipeline.md §7c):
// in name order, a unit closes after a module whose name hashes to a multiple of `size`, or once it holds twice `size`
// modules. A boundary depends on the names next to it only, so adding or removing a module changes its own unit and
// leaves every other one, and the objects compiled from them, as they were.
std::vector<std::vector<std::string>> unity_units(std::vector<std::string> modules, int size) {
    std::sort(modules.begin(), modules.end());
    std::vector<std::vector<std::string>> units;
    bool open = false;
    for (std::string& module : modules) {
        ContentHash hash;
        hash.field(module);
        const std::uint64_t bucket = std::stoull(hash.hex().substr(0, 12), nullptr, 16);
        if (!open) units.emplace_back();
        units.back().push_back(std::move(module));
        open = bucket % static_cast<std::uint64_t>(size) != 0 && units.back().size() < static_cast<std::size_t>(2 * size);
    }
    return units;
}

// What identifies each compiler a build runs, computed once per compiler (it spawns the compiler and reads it).
class CompilerIdentities {
public:
    // For this machine's own records: the path, and what the compiler says it is.
    std::string local(const backend::ResolvedToolchain& rt) { return rt.cxx_path + "\n" + get(rt).banner; }

    // For a compile cache entry (pipeline.md §7b): what the compiler says it is and the content of the executable
    // named, never its path, which differs between checkouts and machines. The file name stays part of it: a cross
    // compiler such as `x86_64-w64-mingw32-clang++` takes its target from its own name.
    std::string portable(const backend::ResolvedToolchain& rt) {
        const Identity identity = get(rt);
        return fs::path(rt.cxx_path).filename().generic_string() + "\n" + identity.content + "\n" + identity.banner;
    }

private:
    struct Identity {
        std::string banner;
        std::string content;
    };
    Identity get(const backend::ResolvedToolchain& rt) {
        std::lock_guard<std::mutex> lock(mutex_);
        auto it = ids_.find(rt.cxx_path);
        if (it == ids_.end()) {
            const Identity found{backend::compiler_banner(rt),
                                 incremental::hash_file(rt.cxx_path).value_or("unreadable")};
            it = ids_.emplace(rt.cxx_path, found).first;
        }
        return it->second;
    }

    std::mutex mutex_;
    std::map<std::string, Identity> ids_;
};

// The precompiled runtime prelude a build's own translation units load.
struct PrecompiledHeader {
    std::string path;    // the PCH file; empty: the build has none
    std::string header;  // the name of the header it was made from
    std::vector<std::string> cxxflags;  // what a Clang or GCC compile loads it with; cl.exe's request has fields
    std::string msvc_object;            // the object that owns an MSVC PCH, which every link of its users needs
    // The shared PCH of a compile cache: its portable key, which a translation unit's cache key holds instead of the
    // PCH's bytes (they record the absolute paths of the headers read), and the directory it is stored in.
    std::string shared_key;
    std::string shared_dir;
};

// One file to compile.
struct Unit {
    CxxInvokeRequest request;
    std::string language = "C++";
    bool loads_pch = false;
};

struct CompileResult {
    std::string error;    // why the compile failed, or empty
    bool reused = false;  // up to date: the recorded object is this unit's, nothing was spawned
    bool cached = false;  // the object came from the compile cache, nothing was spawned
    std::optional<incremental::TuRecord> record;
};

// What went wrong with `what`, or empty.
std::string failure_text(const std::string& what, const CxxInvokeResult& run) {
    if (run.ok) return {};
    if (!run.error_message.empty()) return "backend error: " + run.error_message;
    return what + " failed with exit code " + std::to_string(run.exit_code) + ":\n" +
           backend::abbreviate_failure_output(run.combined_output, 8 * 1024);
}

class BackendBuild {
public:
    BackendBuild(const BackendInputs& inputs, RunResult& result) : in_(inputs), config_(inputs.config), result_(result) {}

    bool run() {
        verbose_log(config_, "S7: invoking C++ backend");
        if (!write_entry_unit() || !settle() || !collect_sources()) return false;
        if (!vcxproj_) make_pch();
        collect_units();
        if (vcxproj_) return write_vs_project();
        if (!compile_units()) return false;
        if (library_) return make_bundle();
        return emit_kind_ == EmitKind::Static ? make_archive() : link_output();
    }

private:
    bool fail(const std::string& message, int exit_code = 3) {
        result_.diagnostics.emplace_back(Severity::Error, Stage::Backend, message);
        result_.exit_code = exit_code;
        return false;
    }

    // Writes a generated file of out_dir.
    bool generate(const std::string& path, const std::string& text) {
        in_.written_files.push_back(path);
        if (update_file(path, text)) return true;
        return fail("failed to write '" + path + "'");
    }

    // The TU with the program's `main` (modules.md §6), or a shared library's C entry points and their header
    // (shared-libraries.md I5, I6).
    bool write_entry_unit() {
        std::set<std::string> input_modules;
        for (const auto& [dotted_name, entry] : in_.modules) input_modules.insert(dotted_name);
        const EntryPoint entry = find_entry_point(config_, input_modules, in_.interfaces);
        if (!entry.refusal.empty()) return fail(entry.refusal, 2);
        if (!entry.warning.empty()) result_.diagnostics.emplace_back(Severity::Warning, Stage::Backend, entry.warning);

        if (emit_kind_ == EmitKind::Binary) {
            entry_unit_ = in_.out_dir + "/__natpy_bootstrap.cpp";
            return generate(entry_unit_, codegen::emit_bootstrap(entry.module, config_.entry_name));
        }
        if (!shared_library_) return true;
        std::vector<std::string> modules;  // dependencies first
        for (const std::vector<std::string>& wave : in_.import_graph.waves) append_flags(modules, wave);
        codegen::LibraryEntryRequest request;
        request.library_name = config_.lib_name;
        request.main_module = entry.module;
        request.entry_name = entry.module.empty() ? "" : config_.entry_name;
        request.modules = modules;
        entry_unit_ = in_.out_dir + "/__natpy_library.cpp";
        library_header_ = codegen::library_entry_prefix(config_.lib_name) + ".h";
        library_header_text_ = codegen::emit_library_c_header(request);
        return generate(entry_unit_, codegen::emit_library_entry(request)) &&
               generate(in_.out_dir + "/" + library_header_, library_header_text_);
    }

    // The toolchain, the flags every command carries and the link line after the objects.
    bool settle() {
        runtime_ = find_runtime_include_dirs(in_.executable_path, in_.install_prefix);
        const std::string missing = missing_runtime_headers(runtime_, config_.no_gc);
        if (!missing.empty()) return fail(missing);
        const bool owns_runtime = std::find(in_.emitted_modules.begin(), in_.emitted_modules.end(), "builtins") !=
                                  in_.emitted_modules.end();
        std::optional<BackendSettings> settings =
            backend_settings(config_, in_.bundles.loaded, runtime_, in_.out_dir, owns_runtime, result_);
        if (!settings.has_value()) return false;
        settings_ = std::move(*settings);
        cl_ = backend::uses_cl_syntax(settings_.toolchain);
        if (!check_header_collisions()) return false;

        if (shared_library_ && settings_.apple_embedded) {
            // Its framework's Info.plist states the deployment target the compiles name.
            const std::optional<std::string> minimum = apple_minimum_os_version(settings_.compile_flags.cxx);
            if (!minimum.has_value()) {
                return fail("a shared library for '" + slot_target(config_) + "' is a framework whose Info.plist needs "
                            "the deployment target: pass it among the compile flags, as -target <arch>-apple-ios"
                            "<version> or -mios-version-min=<version> (shared-libraries.md §3e)", 2);
            }
            framework_minimum_os_ = *minimum;
        }

        // A static library archives its own objects: only a shared one pins what it links.
        dependencies_ = collect_bundle_dependencies(in_.emitted_modules, in_.outlines, in_.bundles, shared_);
        if (shared_) linked_ = shared_link_closure(dependencies_, in_.bundles.loaded);
        const std::string pinned = shared_dependency_refusal(in_.bundles.loaded, linked_);
        if (!pinned.empty()) return fail(pinned, 1);

        // After the objects and the link inputs (library-bundles.md §5.2): each bundle's archives followed by its export
        // flags, in library order, then the user's --ldflags, then the memory model's.
        if (!append_bundle_links(in_.bundles.loaded, linked_, settings_.msvc_abi, base_.ldflags, result_)) return false;
        append_flags(base_.ldflags, config_.ldflags);
        if (shared_library_) {
            // What linking the library's code needs, which it exports to its consumers' links, its own link needs too:
            // that link is where its code is linked (on a console, its system libraries and /NODEFAULTLIBs).
            for (const std::string& flag : config_.export_ldflags) {
                ExportFlagExpansion expansion = expand_export_flag(flag, process_environment);
                if (!expansion.ok) return fail("--export-ldflag: " + expansion.error, 2);
                if (!expansion.value.empty()) base_.ldflags.push_back(std::move(expansion.value));
            }
        }
        append_flags(base_.ldflags, settings_.memory_model_ldflags);
        if (shared_ && emit_kind_ == EmitKind::Binary) {
            append_flags(base_.ldflags, shared_program_link_flags(settings_.format, settings_.apple_embedded));
        }

        base_.cxx = config_.cxx;
        base_.optimize = config_.optimize;
        base_.debug = config_.debug;
        base_.flto = config_.flto;
        base_.section_gc = !config_.no_section_gc;
        base_.verbose = config_.verbose;
        base_.windows_toolchain = backend::windows_toolchain_from_name(config_.windows_toolchain);
        base_.cxxflags = settings_.compile_flags.cxx;
        base_.include_dirs = settings_.include_dirs;
        if (config_.flto) {
            base_.lto_cache = lto_cache_dir(config_);
            std::error_code ec;
            fs::create_directories(base_.lto_cache, ec);
        }
        return true;
    }

    // A header this build emits for one of its modules (`render/engine_shaders.h` for `render.engine_shaders`) at the
    // same relative path as a header in a user include directory: `out_dir` comes first on the include path, so every
    // `#include "render/engine_shaders.h"` of the hand-written one would silently get the generated one instead.
    bool check_header_collisions() {
        std::vector<std::string> dirs = settings_.exported.include_dirs;
        append_flags(dirs, config_.include_dirs);
        for (const std::string& dotted_name : in_.emitted_modules) {
            const std::string header = codegen::module_header_relpath(dotted_name);
            for (const std::string& dir : dirs) {
                const fs::path existing = fs::path(dir) / header;
                if (!path_exists(existing.string())) continue;
                result_.diagnostics.emplace_back(
                    Severity::Error, Stage::Codegen,
                    "the header generated for module '" + dotted_name + "' ('" + header +
                        "') has the same include path as '" + existing.generic_string() +
                        "' in an include directory; the generated one would shadow it in every '#include \"" + header +
                        "\"' -- rename one of them",
                    diagnostics::SourceSpan{in_.out_dir + "/" + header});
                result_.exit_code = 1;
            }
        }
        return result_.exit_code == 0;
    }

    // The C++ files natpy wrote: the emitted modules, those of source-fallback bundles, and the entry unit.
    bool collect_sources() {
        const std::string& out_dir = in_.out_dir;
        // A file group compiles its modules with flags of their own, and a Visual Studio project lists every module, so
        // either keeps one translation unit per module.
        if (config_.unity_build > 1 && !vcxproj_ && config_.file_groups.empty() && in_.emitted_modules.size() > 1) {
            // A unit only includes its modules' sources, by paths relative to itself, so the same modules give the same
            // file in any out_dir.
            for (const std::vector<std::string>& unit : unity_units(in_.emitted_modules, config_.unity_build)) {
                std::string text = "// natpy unity translation unit (--unity-build): the modules below, compiled as one\n";
                for (const std::string& dotted_name : unit) {
                    text += "#include \"../" + codegen::module_source_relpath(dotted_name) + "\"\n";
                }
                sources_.push_back(out_dir + "/__natpy_unity__/" + unit.front() + ".cpp");
                if (!generate(sources_.back(), text)) return false;
            }
        } else {
            for (const std::string& dotted_name : in_.emitted_modules) {
                sources_.push_back(out_dir + "/" + codegen::module_source_relpath(dotted_name));
            }
        }
        own_sources_ = sources_.size();

        // Every module of a bundle without a slot for this build compiles from the bundle's sources (library-bundles.md
        // §5.6), copied into out_dir first with its header beside it, which its own `#include` names: a bundle is shared
        // content, not a scratch directory. The bundle's index keeps two of them apart.
        for (std::size_t i = 0; i < in_.bundles.loaded.size(); ++i) {
            const LoadedLibraryBundle& bundle = in_.bundles.loaded[i];
            if (!bundle.source_fallback) continue;
            const std::string staged = out_dir + "/__lib_src__/" + std::to_string(i) + "/";
            for (const auto& [dotted_name, iface] : bundle.interfaces) {
                const std::string source = codegen::module_source_relpath(dotted_name);
                const std::string header = codegen::module_header_relpath(dotted_name);
                if (!stage(bundle.src_dir + "/" + source, staged + source) ||
                    !stage(bundle.include_dir + "/" + header, staged + header)) {
                    return false;
                }
                sources_.push_back(staged + source);
            }
        }
        if (!entry_unit_.empty()) sources_.push_back(entry_unit_);
        return true;
    }

    bool stage(const std::string& from, const std::string& to) {
        in_.written_files.push_back(to);
        if (copy_whole(from, to)) return true;
        return fail("failed to copy '" + from + "' to '" + to + "'");
    }

    // The header a build precompiles. A PCH is deserialized in full by every unit using it, so it holds the runtime
    // prelude only: adding the stdlib's headers measured slower than no PCH at all. It is always built here, never
    // fetched from an install, since it is valid only for units compiled with a matching target and flags.
    std::string pch_name() const { return "natpy_pch_" + slot_backend(config_) + ".h"; }

    std::string pch_wrapper(const std::vector<std::string>& include_dirs) const {
        std::string flags = config_.optimize + (config_.debug ? "|g" : "") + (config_.flto ? "|lto" : "") + "|" +
                            slot_backend(config_) + "|" + config_.windows_toolchain;
        for (const std::string& flag : base_.cxxflags) flags += "|" + flag;
        for (const std::string& dir : include_dirs) flags += "|-I" + dir;
        // `pch-abi` is bumped whenever the way a PCH is built changes under unchanged inputs, so that one from before
        // the change is rebuilt.
        return "// natpy precompiled-header wrapper\n// pch-abi: 4\n// flags: " +
               std::to_string(std::hash<std::string>{}(flags)) + "\n#include \"natpy_rt/natpy.h\"\n";
    }

    // MSVC's /Yc cannot precompile a bare header, only a source that includes it.
    std::string msvc_pch_source() const {
        return "// natpy MSVC precompiled-header wrapper TU\n#include \"" + pch_name() + "\"\n";
    }

    bool uses_pch() const {
        // An MSVC `/GL` object compiled with `/Yu` keeps a reference to the .pch, and the consumer's `/LTCG` code
        // generation opens it again (C1083, then LNK1257, when it is gone). A library is linked on other machines and
        // after its build tree is cleaned (library-bundles.md §5.7), so an MSVC LTO library is built without the PCH.
        return !config_.no_pch && !(cl_ && config_.flto && emit_kind_ != EmitKind::Binary);
    }

    void make_pch() {
        const CompilerType compiler = settings_.toolchain.compiler_type;
        const bool clang = compiler == CompilerType::Clang;
        if (config_.no_pch) {
            verbose_log(config_, "S7: --no-pch set, skipping precompiled header (each TU compiles standalone, "
                                 "cacheable by content hash under ccache)");
            return;
        }
        if (!uses_pch()) return;

        CxxInvokeRequest request = base_;
        request.emit_kind = EmitKind::Pch;
        request.ldflags.clear();
        if (clang) {
            // A PCH records the mtime of every file it read. Clang rejects it when one differs, and does not recognize
            // the header as one the PCH holds, so that its `#pragma once` fails and the unit defines everything twice,
            // even when the bytes are the same (a checkout rewrites unchanged headers). Without mtimes it compares only
            // sizes, so a header edited to the same size is for the fingerprint alone to notice (pch_freshness.h).
            append_flags(request.cxxflags, {"-fpch-validate-input-files-content", "-Xclang", "-fno-pch-timestamp"});
        }
        PrecompiledHeader pch;
        pch.header = pch_name();
        // With a compile cache, every build with the same inputs shares one PCH, stored in the cache. Clang only: it
        // loads a PCH by path (`-include-pch`), where GCC finds its `.gch` beside the header a TU includes and MSVC's
        // PCH comes with an object the link needs.
        const bool ready = clang && !config_.compile_cache.empty() ? share_pch(request, pch) : build_pch(request, pch);
        if (!ready) {
            // No PCH, and no record of one: a stale file left behind must not reach the compiler.
            verbose_log(config_, "S7: precompiled header generation failed, falling back to no PCH");
            return;
        }
        if (clang) {
            // Clang does not find a PCH by the header's name as GCC does, so it is named. Content validation applies to
            // the compiles that load it as well as to the one that built it.
            pch.cxxflags = {"-fpch-validate-input-files-content", "-include-pch", pch.path};
        } else if (!cl_) {
            pch.cxxflags = {"-include", pch.header};
        }
        pch_ = std::move(pch);
    }

    // The command a PCH is compiled with, its file names aside, is part of its key: it holds every flag natpy itself
    // adds, which another natpy may change under an unchanged wrapper. The natpy version is not: a natpy that compiles
    // the same PCH from the same inputs reuses it.
    std::vector<std::string> pch_command(CxxInvokeRequest request) const {
        request.source_files = {"{wrapper}"};
        request.output = "{pch}";
        return backend::build_cxx_argv(request, settings_.toolchain);
    }

    bool compile_pch(const CxxInvokeRequest& request) {
        const CxxInvokeResult run = backend::invoke_backend(request);
        if (!run.ok) verbose_log(config_, "S7: " + failure_text("the precompiled header", run));
        return run.ok;
    }

    // The PCH of the build's own out_dir.
    bool build_pch(CxxInvokeRequest& request, PrecompiledHeader& pch) {
        const std::string header_path = in_.out_dir + "/" + pch.header;
        pch.path = header_path + (cl_ || settings_.toolchain.compiler_type == CompilerType::Clang ? ".pch" : ".gch");
        const std::string wrapper = pch_wrapper(request.include_dirs);
        request.source_files = {header_path};
        request.output = pch.path;
        std::vector<std::string> outputs = {header_path, pch.path, pch_stamp_path(pch.path).string()};
        bool written = update_file(header_path, wrapper);
        if (cl_) {
            pch.msvc_object = header_path + ".obj";
            request.msvc_pch_header = pch.header;
            request.msvc_pch_path = pch.path;
            request.source_files = {header_path + ".cpp"};
            request.output = pch.msvc_object;
            append_flags(outputs, {request.source_files.front(), request.output});
            written = written && update_file(request.source_files.front(), msvc_pch_source());
        }
        if (!written) return false;
        append_flags(in_.written_files, outputs);

        // Whether the PCH built earlier is still the PCH of these inputs is decided by content, never by mtime
        // (pch_freshness.h).
        std::string command;
        for (const std::string& token : pch_command(request)) command += token + "\n";
        const std::string print =
            pch_fingerprint(wrapper, settings_.toolchain.cxx_path, runtime_.runtime, runtime_.sgcl, command);
        if (!config_.rebuild_pch && pch_is_fresh(pch.path, print)) {
            verbose_log(config_, "S7: pch up-to-date, skipping");
            return true;
        }
        discard_pch(pch.path);
        verbose_log(config_, "S7: generating precompiled header " + pch.path);
        if (!compile_pch(request)) {
            discard_pch(pch.path);
            return false;
        }
        record_pch_fingerprint(pch.path, print);
        verbose_log(config_, "S7: precompiled header ready");
        return true;
    }

    // The PCH every build with the same inputs shares through the compile cache (pipeline.md §7b). It is compiled with
    // the runtime's own include directories alone -- the prelude reads nothing else, and a translation unit may add
    // directories to a PCH's -- so neither this build's out_dir nor a bundle's versioned directory is recorded in it.
    bool share_pch(CxxInvokeRequest& request, PrecompiledHeader& pch) {
        request.include_dirs = runtime_.list();
        request.no_cache_wrapper = true;
        const std::string wrapper = pch_wrapper(request.include_dirs);
        // Its key is portable (the runtime's directories named, not spelled out), so that the objects compiled with it
        // are shared between checkouts; its bytes are not, so it is stored per spelling of those paths.
        const compile_cache::PathMap names(
            {{"rt", runtime_.runtime}, {"sgcl", runtime_.sgcl}, {"miniz", runtime_.miniz}}, {}, true);
        std::string command;
        std::string portable_command;
        for (const std::string& token : pch_command(request)) {
            command += token + "\n";
            portable_command += names.key(token) + "\n";
        }
        pch.shared_key = pch_fingerprint(wrapper, compilers_.portable(settings_.toolchain), runtime_.runtime,
                                         runtime_.sgcl, portable_command);
        ContentHash stored_as;
        stored_as.field(pch.shared_key);
        stored_as.field(command);
        const fs::path dir = compile_cache::Store(config_.compile_cache).pch_dir(stored_as.hex());
        const fs::path header = dir / pch.header;
        pch.shared_dir = dir.generic_string();
        pch.path = header.generic_string() + ".pch";
        if (path_exists(pch.path)) {
            verbose_log(config_, "S7: shared precompiled header " + pch.path);
            return true;
        }
        verbose_log(config_, "S7: generating shared precompiled header " + pch.path);
        // Two builds racing on it both compile it and one places it; Windows refuses to replace a header the other has
        // open, and that one is as good as this build's.
        request.source_files = {header.generic_string()};
        const bool placed = update_file(header, wrapper) && place_atomically(pch.path, [&](const fs::path& temp) {
            request.output = temp.generic_string();
            return compile_pch(request);
        });
        return placed || path_exists(pch.path);
    }

    // Every file to compile: the sources of collect_sources, then the extra native sources (project-config.md §7), each
    // compiled as the language its extension names, with that language's flags and no PCH, into out_dir and never next
    // to the user's file.
    void collect_units() {
        // The file a unit's group is looked up by: an emitted module's `.py`, or an extra source. A bundle's fallback
        // sources and the entry unit have none, and in a unity build there are no groups.
        std::vector<std::string> origins(sources_.size());
        if (!config_.file_groups.empty()) {
            for (std::size_t i = 0; i < own_sources_; ++i) {
                origins[i] = file_group_key(in_.modules.at(in_.emitted_modules[i]).file_path);
            }
        }
        const std::string random_module = in_.out_dir + "/" + codegen::module_source_relpath("random");
        for (std::size_t i = 0; i < sources_.size(); ++i) {
            const std::string& source = sources_[i];
            Unit unit = make_unit(source, fs::path(source).replace_extension(".o").string(),
                                  backend::SourceLanguage::Cxx, origins[i]);
            unit.request.round_each_op = config_.no_stdlib && source == random_module;
            units_.push_back(std::move(unit));
        }
        std::error_code ec;
        if (!config_.extra_sources.empty()) fs::create_directories(in_.out_dir + "/__natpy_extra__", ec);
        for (std::size_t i = 0; i < config_.extra_sources.size(); ++i) {
            const std::string& source = config_.extra_sources[i];
            const backend::SourceLanguage language = *backend::source_language_for_path(source);
            Unit unit = make_unit(source, extra_object_path(in_.out_dir, i, source), language, file_group_key(source));
            unit.request.cxx = extra_source_compiler(config_, language);
            unit.request.native_source = true;
            units_.push_back(std::move(unit));
        }
    }

    Unit make_unit(const std::string& source, const std::string& object, backend::SourceLanguage language,
                   const std::string& origin) {
        const TuSettings settings = tu_settings(config_, settings_.memory_model_cxxflags, settings_.compile_flags,
                                                config_.file_groups, in_.file_groups, origin, settings_.exported);
        Unit unit;
        unit.language = language_label(language);
        // A file a group selects has flags of its own, and the PCH is only valid for the build's.
        unit.loads_pch = units_.size() < sources_.size() && !settings.grouped && (vcxproj_ ? uses_pch() : !pch_.path.empty());
        CxxInvokeRequest& request = unit.request;
        request = base_;
        request.emit_kind = EmitKind::Object;
        request.ldflags.clear();
        request.language = language;
        request.source_files = {source};
        request.output = object;
        request.rtti = config_.rtti;
        request.optimize = settings.optimize;
        request.flto = settings.flto;
        request.cxxflags = settings.flags.for_language(language);
        if (unit.loads_pch) {
            append_flags(request.cxxflags, pch_.cxxflags);
            if (cl_) {
                request.msvc_pch_header = pch_name();
                request.msvc_pch_path = in_.out_dir + "/" + pch_name() + ".pch";
            }
        }
        return unit;
    }

    // ---- compile phase ----
    // Each file is an independent compiler process, fanned out across the -j worker pool: usually the largest cost of a
    // build. Results are merged in the fixed order of the units, so the first failure reported and the order of the
    // objects on the link line are a serial run's.
    bool compile_units() {
        verbose_log(config_, "S7: compiling " + std::to_string(units_.size()) + " source file(s) (" +
                                 std::to_string(config_.extra_sources.size()) + " extra)");
        const auto start = std::chrono::steady_clock::now();
        if (!config_.compile_cache.empty()) {
            cache_.emplace(config_.compile_cache);
            // The commands spell out_dir as the user did, the dependency lists by its absolute path.
            cache_paths_.emplace(std::vector<std::pair<std::string, std::string>>{{"out", absolute_string(in_.out_dir)},
                                                                                  {"out", in_.out_dir},
                                                                                  {"rt", runtime_.runtime},
                                                                                  {"sgcl", runtime_.sgcl},
                                                                                  {"miniz", runtime_.miniz},
                                                                                  {"pch", pch_.shared_dir}},
                                 base_.include_dirs, !objects_record_paths());
        }
        std::vector<CompileResult> results(units_.size());
        std::vector<std::size_t> indices(units_.size());
        for (std::size_t i = 0; i < indices.size(); ++i) indices[i] = i;
        parallel_for(indices, in_.jobs, [&](std::size_t i) { results[i] = compile_unit(units_[i]); });

        std::size_t reused = 0;
        std::size_t cached = 0;
        for (std::size_t i = 0; i < units_.size(); ++i) {
            if (!results[i].error.empty()) return fail(results[i].error);
            const CxxInvokeRequest& request = units_[i].request;
            if (results[i].record.has_value()) in_.next.tus[request.output] = *results[i].record;
            reused += results[i].reused ? 1 : 0;
            cached += results[i].cached ? 1 : 0;
            in_.written_files.push_back(request.output);
            in_.written_files.push_back(request.dep_file);
            objects_.push_back(request.output);
        }
        const std::string total = "/" + std::to_string(units_.size()) + " objects ";
        if (in_.incremental) verbose_log(config_, "S7: " + std::to_string(reused) + total + "up to date");
        if (cache_.has_value()) verbose_log(config_, "S7: " + std::to_string(cached) + total + "from the compile cache");
        result_.timing.compile_ms = milliseconds_since(start);
        return true;
    }

    // Debug information records the paths a compile was given, so its objects are not shared between directories.
    bool objects_record_paths() const {
        return base_.debug || std::any_of(base_.cxxflags.begin(), base_.cxxflags.end(), [](const std::string& flag) {
                   return (flag.starts_with("-g") && flag != "-g0") || flag == "/Z7" || flag == "/Zi" || flag == "/ZI";
               });
    }

    CompileResult compile_unit(Unit& unit) {
        CxxInvokeRequest& request = unit.request;
        const std::string& source = request.source_files.front();
        const std::string& object = request.output;
        // The files a compile read (its depfile) are what both the incremental state and the compile cache check. A
        // unit's key covers its command line (the output and depfile paths included), its compiler's identity, the PCH
        // it loads and the content of every file it read last time.
        request.dep_file = object + (cl_ ? ".deps.json" : ".d");
        request.no_cache_wrapper = cache_.has_value();
        const backend::ResolvedToolchain toolchain = backend::resolve_toolchain(request);
        const std::vector<std::string> command = backend::build_cxx_argv(request, toolchain);
        const std::string loaded_pch = unit.loads_pch ? pch_.path : std::string();

        CompileResult result;
        const auto record = [&](const std::string& object_hash, std::vector<std::string> deps) {
            std::vector<std::string> parts = command;
            parts.push_back(compilers_.local(toolchain));
            std::vector<std::string> inputs = deps;
            if (!loaded_pch.empty()) inputs.push_back(loaded_pch);
            const std::optional<std::string> key = incremental::work_key(parts, inputs, hashes_);
            result.record.reset();
            if (key.has_value()) result.record = incremental::TuRecord{*key, object_hash, std::move(deps)};
        };

        const auto previous = in_.previous.tus.find(object);
        if (previous != in_.previous.tus.end() && incremental::hash_file(object) == previous->second.object_hash) {
            record(previous->second.object_hash, previous->second.deps);
            if (result.record.has_value() && result.record->key == previous->second.key) {
                result.reused = true;
                return result;
            }
        }

        // The compile cache's key: the command line in portable form, the compiler's content identity, the source's
        // content and the PCH's. An entry serves this compile when every file one of its variants read still has the
        // content it had then.
        std::string cache_key;
        if (cache_.has_value()) {
            ContentHash hash;
            hash.field("natpy-compile-cache translation unit");
            for (const std::string& token : command) hash.field(cache_paths_->key(token));
            hash.field(compilers_.portable(toolchain));
            hash.field(hashes_.get(source).value_or("unreadable"));
            hash.field(loaded_pch.empty()          ? std::string()
                       : pch_.shared_key.empty() ? hashes_.get(loaded_pch).value_or("unreadable")
                                                   : pch_.shared_key);
            cache_key = hash.hex();
            for (const compile_cache::Variant& variant : cache_->variants(cache_key)) {
                std::optional<std::vector<std::string>> deps = matching_deps(variant);
                if (!deps.has_value() || !cache_->fetch_object(variant.object_hash, object)) continue;
                result.cached = true;
                record(variant.object_hash, std::move(*deps));
                return result;
            }
        }

        // A compiler or wrapper that leaves the depfile alone must not record the previous compile's list.
        remove_file(request.dep_file);
        result.error = failure_text(unit.language + " compilation of '" + source + "'", backend::invoke_backend(request));
        if (!result.error.empty()) {
            verbose_log(config_, "S7: compile FAILED for " + source);
            return result;
        }
        std::vector<std::string> deps = read_deps(request.dep_file);
        const std::optional<std::string> object_hash = incremental::hash_file(object);
        // No dependency list means nothing to check a later build against: such a unit is neither recorded nor cached.
        if (deps.empty() || !object_hash.has_value()) return result;
        if (cache_.has_value()) store(cache_key, object, *object_hash, deps);
        record(*object_hash, std::move(deps));
        return result;
    }

    // The local paths of the files `variant` was compiled from, when each still has the content it had.
    std::optional<std::vector<std::string>> matching_deps(const compile_cache::Variant& variant) {
        std::vector<std::string> deps;
        for (const compile_cache::Dep& dep : variant.deps) {
            const std::string local = cache_paths_->local(dep.path).value_or("");
            if (hashes_.get(local) != dep.hash) return std::nullopt;
            deps.push_back(local);
        }
        return deps;
    }

    // The files a compile read, as absolute paths: the next build may run from another directory.
    std::vector<std::string> read_deps(const std::string& dep_file) const {
        std::ifstream in(extended_path(fs::path(dep_file)), std::ios::binary);
        std::ostringstream text;
        text << in.rdbuf();
        std::vector<std::string> deps = cl_ ? incremental::parse_msvc_source_dependencies(text.str())
                                            : incremental::parse_make_depfile(text.str());
        for (std::string& dep : deps) dep = absolute_string(dep);
        return deps;
    }

    void store(const std::string& key, const std::string& object, const std::string& object_hash,
               const std::vector<std::string>& deps) {
        compile_cache::Variant variant{object_hash, {}};
        for (const std::string& dep : deps) {
            const std::optional<std::string> hash = hashes_.get(dep);
            if (!hash.has_value()) return;
            variant.deps.push_back({cache_paths_->key(dep), *hash});
        }
        cache_->put(key, object, variant);
    }

    // ---- link phase ----
    // The link line (library-bundles.md §5.2): the objects, the prebuilt link inputs (`--native-archive`, the original
    // spelling, first), then base_.ldflags and `extra_ldflags`.
    CxxInvokeRequest link_request(EmitKind kind, const std::string& output,
                                  const std::vector<std::string>& extra_ldflags) const {
        CxxInvokeRequest request = base_;
        request.emit_kind = kind;
        request.output = output;
        append_flags(request.ldflags, extra_ldflags);
        request.source_files = objects_;
        // MSVC's linker wants the object that owns a precompiled header in every link of the objects compiled with it.
        if (path_exists(pch_.msvc_object)) request.source_files.push_back(pch_.msvc_object);
        append_flags(request.source_files, config_.native_archives);
        append_flags(request.source_files, config_.link_inputs);
        return request;
    }

    // The flags naming a shared library linked to `output` (shared-libraries.md).
    std::vector<std::string> library_flags(const std::string& output, const SharedLibraryNames& names) const {
        const std::string dir = fs::path(output).parent_path().string();
        std::vector<std::string> flags =
            shared_library_link_flags(settings_.format, settings_.msvc_abi, dir.empty() ? "." : dir, names, cl_);
        // The stdlib and the C++ library a self-contained library holds are its own: exporting them would keep every one
        // of their functions in it and let two such libraries of an app see each other's (shared-libraries.md §3f).
        if (!shared_) flags.push_back("-Wl,--exclude-libs,ALL");
        return flags;
    }

    SharedLibraryNames library_names() const {
        // `_no_gc`: the refcounting backend's library is not interchangeable with the collector's and may be deployed
        // into the same directory.
        return shared_library_names(settings_.format, settings_.msvc_abi,
                                    codegen::library_identifier(config_.lib_name) + (config_.no_gc ? "_no_gc" : ""),
                                    settings_.apple_embedded);
    }

    // Whether the last build made `output` from the work `key` names, and it is still what that build wrote.
    bool up_to_date(const std::string& output, const std::optional<std::string>& key,
                    const std::optional<std::string>& content) {
        const auto previous = in_.previous.outputs.find(output);
        if (previous == in_.previous.outputs.end() || key != previous->second.key ||
            content != previous->second.output_hash) {
            return false;
        }
        in_.next.outputs[output] = previous->second;
        return true;
    }

    void record_output(const std::string& output, const std::optional<std::string>& key,
                       const std::optional<std::string>& content) {
        if (key.has_value() && content.has_value()) in_.next.outputs[output] = {*key, *content};
    }

    bool link(const CxxInvokeRequest& request) {
        verbose_log(config_, "S7: linking " + std::to_string(request.source_files.size()) + " input file(s)");
        const auto start = std::chrono::steady_clock::now();
        // The link is reused when its command line, its tool and the content of every file it names are what the
        // recorded output was linked from, and the output itself is unchanged.
        const backend::ResolvedToolchain toolchain = backend::resolve_toolchain(request);
        std::vector<std::string> parts = backend::build_cxx_argv(request, toolchain);
        const std::vector<std::string> inputs = incremental::link_inputs(parts);
        parts.push_back(compilers_.local(toolchain));  // free text, never a path: only the command line is scanned
        const std::optional<std::string> key = incremental::work_key(parts, inputs, hashes_);
        if (up_to_date(request.output, key, incremental::hash_file(linked_output_path(request.output)))) {
            verbose_log(config_, "S7: link: up to date");
        } else {
            const std::string error = failure_text("C++ linker", backend::invoke_backend(request));
            if (!error.empty()) return fail(error);
            if (!sign_framework(request.output)) return false;
            record_output(request.output, key, incremental::hash_file(linked_output_path(request.output)));
            verbose_log(config_, "S7: link ok (exit code 0)");
        }
        in_.written_files.push_back(linked_output_path(request.output));
        result_.timing.link_ms = milliseconds_since(start);
        return true;
    }

    // Links the shared library `output`: a file, or a framework (shared-libraries.md §3e), which is a directory holding
    // the library binary and its Info.plist.
    bool link_library(const std::string& output, const SharedLibraryNames& names) {
        const bool framework = is_framework_name(output);
        if (framework) {
            in_.written_files.push_back(output);
            const std::string plist =
                framework_info_plist(fs::path(output).stem().string(), framework_bundle_id(config_),
                                     framework_version(config_.lib_version), framework_minimum_os_,
                                     apple_supported_platform(slot_target(config_)));
            if (!generate((fs::path(output) / "Info.plist").string(), plist)) return false;
        }
        if (!link(link_request(EmitKind::Shared, framework ? framework_binary(output) : output,
                               library_flags(output, names)))) {
            return false;
        }
        append_flags(in_.written_files, shared_library_side_files(fs::path(output).parent_path().string(), names));
        return true;
    }

    // The linker signs only the binary; a framework's signature also seals its Info.plist, or codesign and an app
    // embedding it reject the bundle. Ad hoc: an app's own signing replaces it. Before the output's hash is recorded, so
    // the next build compares the signed binary.
    bool sign_framework([[maybe_unused]] const std::string& output) {
#if defined(__APPLE__)
        const std::string framework = fs::path(output).parent_path().string();
        if (!is_framework_name(framework)) return true;
        const backend::ProcessResult run = backend::run_process(
            {"/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", framework});
        if (run.exit_code != 0) return fail("codesign of " + framework + " failed: " + run.spawn_error + run.output);
#endif
        return true;
    }

    bool link_output() {
        if (emit_kind_ != EmitKind::Shared) {
#if defined(_WIN32)
            const std::string unnamed = "a.exe";
#else
            const std::string unnamed = "a.out";
#endif
            const std::string output = config_.output.empty() ? unnamed : config_.output;
            return link(link_request(emit_kind_, output, {})) && deploy(linked_output_path(output));
        }
        const std::string output = config_.output.empty() ? library_names().dso : config_.output;
        if (!link_library(output,
                          shared_library_names_for_output(settings_.format, settings_.msvc_abi, output))) {
            return false;
        }
        // A bare shared library's host finds its C header beside it (shared-libraries.md §3d).
        return generate((fs::path(output).parent_path() / library_header_).string(), library_header_text_) &&
               deploy(output);
    }

    // Places the shared libraries the output loads, and the --runtime-file files, beside it.
    bool deploy(const std::string& output) {
        if (config_.no_deploy) return true;
        std::string error;
        const std::optional<std::vector<DeployedFile>> plan =
            runtime_deployment(in_.bundles.loaded, linked_, config_.runtime_files, error);
        if (plan.has_value()) {
            error = deploy_files(*plan, output, settings_.apple_embedded && emit_kind_ == EmitKind::Binary,
                                 incremental::recorded_files(in_.out_dir), in_.written_files);
        }
        if (error.empty()) return true;
        return fail(error);
    }

    // The archive of a static library (modules.md §6.6): every object of the build and its prebuilt ones. Whoever links it
    // links the bundles it imports too, as `--host-flags` lists them, but the ones compiled here from their sources.
    bool make_archive() {
        const auto start = std::chrono::steady_clock::now();
        std::vector<std::string> members = objects_;
        if (path_exists(pch_.msvc_object)) members.push_back(pch_.msvc_object);
        append_flags(members, config_.native_archives);
        append_flags(members, config_.link_inputs);
        const std::string output =
            config_.output.empty() ? static_archive_name(config_.lib_name, settings_.msvc_abi) : config_.output;
        const std::string archiver = config_.ar.empty() ? settings_.toolchain.ar_path : config_.ar;
        std::vector<std::string> parts = {"archive", output, archiver, compilers_.local(settings_.toolchain)};
        append_flags(parts, members);
        const std::optional<std::string> key = incremental::work_key(parts, members, hashes_);
        if (up_to_date(output, key, incremental::hash_file(output))) {
            verbose_log(config_, "S7: archive: up to date");
        } else {
            const backend::ArchiveResult archived = backend::create_static_archive(
                members, output, config_.verbose, settings_.toolchain.compiler_type, archiver);
            if (!archived.ok) {
                return fail("archiver failed with exit code " + std::to_string(archived.exit_code) + ":\n" +
                            archived.combined_output);
            }
            record_output(output, key, incremental::hash_file(output));
            verbose_log(config_, "S7: archive ok");
        }
        in_.written_files.push_back(output);
        result_.timing.link_ms = milliseconds_since(start);
        return true;
    }

    // The library bundle (library-bundles.md §5.1), after linking the shared library it ships.
    bool make_bundle() {
        const auto start = std::chrono::steady_clock::now();
        BundleContents contents{config_, settings_.toolchain, in_.out_dir, in_.emitted_modules, in_.interfaces,
                                dependencies_, {}, std::nullopt};
        for (std::size_t i = 0; i < units_.size(); ++i) {
            // Not the sources of a fallback bundle: a consumer that needs its code registers that bundle itself.
            if (i < own_sources_ || i >= sources_.size()) contents.objects.push_back(objects_[i]);
        }
        if (path_exists(pch_.msvc_object)) contents.objects.push_back(pch_.msvc_object);
        // The bundle is reused when what it ships and what names it are what the recorded bundle was written from, and
        // its own files are unchanged.
        std::vector<std::string> inputs = contents.objects;
        for (const std::vector<std::string>* files :
             {&config_.native_archives, &config_.link_inputs, &config_.runtime_files}) {
            append_flags(inputs, *files);
        }
        if (shared_library_) {
            const SharedLibraryNames names = library_names();
            const fs::path dir = fs::path(in_.out_dir) / "natpy_shared";
            const std::string dso = (dir / names.dso).string();
            std::error_code ec;
            fs::create_directories(extended_path(dir), ec);
            if (!link_library(dso, names)) return false;
            // A program database exists only from a debug link; one left by an earlier build is not this one's.
            contents.shared = SharedLibraryOutput{dso, (dir / names.link).string(),
                                                  config_.debug && !names.debug.empty() ? (dir / names.debug).string()
                                                                                        : std::string()};
            // A framework is a directory: what it holds is its binary and its Info.plist.
            if (is_framework_name(dso)) {
                append_flags(inputs, {framework_binary(dso), (fs::path(dso) / "Info.plist").string()});
            } else {
                append_flags(inputs, {dso, contents.shared->link});
            }
        }
        std::vector<std::string> parts = {"library", compilers_.local(settings_.toolchain)};
        for (const std::string& dotted_name : in_.emitted_modules) {
            append_flags(parts, {dotted_name, std::to_string(in_.interfaces.at(dotted_name).fp_iface)});
            append_flags(inputs, {in_.out_dir + "/" + codegen::module_header_relpath(dotted_name),
                                  in_.modules.at(dotted_name).file_path});
        }
        for (const BundleDependency& dependency : dependencies_) {
            parts.push_back(dependency.name + "==" + dependency.version + "#" + dependency.headers);
        }
        const std::string bundle_dir = library_bundle_dir(config_).string();
        const std::optional<std::string> key = incremental::work_key(parts, inputs, hashes_);
        if (up_to_date(bundle_dir, key, incremental::hash_tree(bundle_dir))) {
            verbose_log(config_, "S7: bundle up to date");
        } else {
            const std::string error = write_library_bundle(contents);
            if (!error.empty()) return fail(error);
            record_output(bundle_dir, key, incremental::hash_tree(bundle_dir));
            verbose_log(config_, "S7: bundle ok");
        }
        in_.written_files.push_back(bundle_dir);
        result_.timing.link_ms = milliseconds_since(start);
        return true;
    }

    // ---- instead of both: the Visual Studio project of the same build (visual-studio.md) ----
    bool write_vs_project() {
        // MSBuild precompiles the header itself, from the same wrapper TU.
        const std::string pch_header_path = in_.out_dir + "/" + pch_name();
        if (uses_pch()) {
            if (!generate(pch_header_path, pch_wrapper(base_.include_dirs)) ||
                !generate(pch_header_path + ".cpp", msvc_pch_source())) {
                return false;
            }
        }
        std::vector<CxxInvokeRequest> compiles;
        for (const Unit& unit : units_) {
            compiles.push_back(unit.request);
            objects_.push_back(unit.request.output);
        }
        // A shared library is a DLL configuration, a library bundle's included: its import library and program database
        // beside it, named as natpy's own build names them (shared-libraries.md §3b).
        const EmitKind kind = shared_library_ ? EmitKind::Shared : emit_kind_;
        std::string output = config_.output;
        std::vector<std::string> flags;
        if (shared_library_) {
            if (library_) output = (fs::path(output.empty() ? in_.out_dir : output) / library_names().dso).string();
            if (output.empty()) output = library_names().dso;
            // Absolute: MSBuild runs link.exe from the project's directory, not natpy's.
            output = absolute_string(output);
            flags = library_flags(output, shared_library_names_for_output(settings_.format, true, output));
        } else if (output.empty()) {
            output = "a.exe";
        }
        CxxInvokeRequest base = base_;
        if (uses_pch()) base.msvc_pch_header = pch_name();
        const CxxInvokeRequest link = link_request(kind, output, flags);
        // Deployed now, by content, as a build deploys: natpy runs again before every MSBuild build of the project
        // (visual-studio.md §6), so the files are in place by the time the program runs.
        if (!library_ && !deploy(absolute_string(output))) return false;
        std::string project_path;
        const std::string error = write_visual_studio_project(
            {config_, in_.executable_path, in_.out_dir, kind, base, compiles, link, pch_header_path,
             in_.emitted_modules, in_.modules},
            result_.diagnostics, project_path);
        if (!error.empty()) return fail(error);
        result_.diagnostics.emplace_back(Severity::Note, Stage::Backend, "wrote the Visual Studio project " + project_path);
        return true;
    }

    const BackendInputs& in_;
    const cli::Config& config_;
    RunResult& result_;

    const bool vcxproj_ = !config_.emit_vcxproj.empty();
    const bool library_ = config_.emit == "library";
    const bool shared_ = config_.linkage == "shared";
    const bool shared_library_ = config_.emit == "shared" || (shared_ && library_);
    // A library bundle is archived, or ships the shared library linked for it.
    const EmitKind emit_kind_ = config_.emit == "binary"   ? EmitKind::Binary
                                : config_.emit == "shared" ? EmitKind::Shared
                                                           : EmitKind::Static;

    std::string entry_unit_;       // the generated TU with the entry points; empty when the build has none
    std::string library_header_;   // a shared library's C header: its file name and text
    std::string library_header_text_;

    RuntimeIncludeDirs runtime_;
    BackendSettings settings_;
    bool cl_ = false;              // cl.exe's command-line syntax
    std::string framework_minimum_os_;
    std::vector<BundleDependency> dependencies_;
    // The libraries a shared build links and deploys; nullopt in a static build, which links every bundle.
    std::optional<std::set<std::string>> linked_;
    CxxInvokeRequest base_;        // what every command shares

    std::vector<std::string> sources_;
    std::size_t own_sources_ = 0;  // the first ones, compiled from the project's own modules
    PrecompiledHeader pch_;
    std::vector<Unit> units_;      // one per source, then one per extra source
    std::vector<std::string> objects_;

    CompilerIdentities compilers_;
    incremental::FileHashes hashes_;
    std::optional<compile_cache::Store> cache_;
    std::optional<compile_cache::PathMap> cache_paths_;
};

}  // namespace

bool build_backend(const BackendInputs& inputs, RunResult& result) { return BackendBuild(inputs, result).run(); }

}  // namespace natpy::driver
