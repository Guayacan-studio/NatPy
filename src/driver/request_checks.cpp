// request_checks.cpp -- see request_checks.h.
#include "request_checks.h"

#include <algorithm>
#include <cctype>
#include <filesystem>
#include <utility>

#include "../backend/cxx_invoke.h"
#include "../cli/args.h"
#include "../codegen/emit_library_entry.h"
#include "library_bundle.h"
#include "long_path.h"
#include "native_build.h"

namespace natpy::driver {

using diagnostics::DiagnosticSink;
using diagnostics::Severity;
using diagnostics::Stage;

namespace fs = std::filesystem;

namespace {

bool is_library(const cli::Config& config) { return config.emit == "library"; }

bool is_shared_library(const cli::Config& config) {
    return config.emit == "shared" || (config.linkage == "shared" && is_library(config));
}

// Whether the run reaches the backend, or writes the project another one builds with it.
bool builds(const cli::Config& config) { return !config.check_only && !config.compile_only; }

bool is_objective_c(const std::string& source) {
    const std::optional<backend::SourceLanguage> language = backend::source_language_for_path(source);
    return language == backend::SourceLanguage::ObjC || language == backend::SourceLanguage::ObjCxx;
}

// shared-libraries.md: a shared library's headers name it (NATPY_API_<lib>) and so do its entry points.
std::string shared_linkage_refusal(const cli::Config& config) {
    if (config.emit == "shared" && config.lib_name.empty()) {
        return "--emit shared requires --lib-name <name>: it names the library's export macro and entry points";
    }
    if (!config.lib_name.empty() && !cli::is_macro_name(config.lib_name)) {
        // Its symbols, macros and files are named after it, so `a-b` and `a_b` would collide.
        return "--lib-name '" + config.lib_name + "' of a shared library must be an identifier "
               "([A-Za-z_][A-Za-z0-9_]*): its export macro, entry points and file names are named after it";
    }
    if (is_library(config) && config.embed_source) {
        return "--embed-source cannot be combined with --linkage shared: a consumer compiling the embedded "
               "sources would hold a second copy of the library's state (shared-libraries.md I4)";
    }
    const std::string target = slot_target(config);
    if (config.linkage == "shared") {
        if (const std::optional<std::string> why = shared_linkage_unsupported(target)) return *why;
    }
    if (config.emit != "shared" || config.output.empty()) return {};
    // A framework exactly where an app can embed only frameworks (shared-libraries.md §3e).
    const bool embedded = apple_embedded_target(target);
    const bool framework = is_framework_name(fs::path(config.output).lexically_normal().filename().string());
    if (embedded && !framework) {
        return "-o '" + config.output + "': a shared library for '" + target + "' is a framework, so -o "
               "names its directory, <name>.framework (shared-libraries.md §3e)";
    }
    if (!embedded && framework) {
        return "-o '" + config.output + "' names a framework, which only an iOS, tvOS, watchOS or "
               "visionOS shared library is (shared-libraries.md §3e)";
    }
    return {};
}

// --extra-source, --link-input / --native-archive, --runtime-file and --embed-source.
std::vector<std::string> native_input_refusals(const cli::Config& config) {
    std::vector<std::string> refusals;
    const auto missing = [&](const std::string& path) {
        std::error_code ec;
        return builds(config) && !fs::exists(extended_path(fs::path(path)), ec);
    };
    for (const std::string& source : config.extra_sources) {
        if (!backend::source_language_for_path(source).has_value()) {
            refusals.push_back("--extra-source '" + source +
                               "' has an unsupported extension (expected .c, .cpp, .cc, .cxx, .c++, .m or .mm)");
        } else if (missing(source)) {
            refusals.push_back("--extra-source '" + source + "': no such file");
        }
    }

    // A shared library links every input into itself; a static bundle ships its archives in the slot and refuses a
    // shared library, which it has no way to deploy.
    const bool static_library = is_library(config) && config.linkage != "shared";
    std::vector<std::string> link_inputs = config.native_archives;
    append_flags(link_inputs, config.link_inputs);
    std::vector<std::string> archives;  // the link inputs a static library copies into its slot
    for (const std::string& input : link_inputs) {
        const LinkInputKind kind = classify_link_input(input);
        if (static_library && kind != LinkInputKind::Archive && kind != LinkInputKind::Object) {
            refusals.push_back(rejected_library_link_input_message(input, kind));
        } else if (missing(input)) {
            refusals.push_back("link input '" + input + "': no such file");
        } else if (static_library && kind == LinkInputKind::Archive) {
            archives.push_back(input);
        }
    }
    // An archive holds objects, not other archives: whoever links the static library links those too.
    if (config.emit == "static") {
        for (const std::string& input : link_inputs) {
            if (classify_link_input(input) == LinkInputKind::Object) continue;
            refusals.push_back("link input '" + input + "': --emit static archives objects (.o, .obj) only; link this file "
                               "into the program that uses the library");
        }
    }
    if (const auto collision = find_file_name_collision(archives)) {
        refusals.push_back("link inputs '" + collision->first + "' and '" + collision->second +
                           "' have the same file name, and a bundle's slot holds one file per name");
    }

    // Run-time files go beside a program or shared library, or into a shared bundle's slot: one file per name.
    if (!config.runtime_files.empty() && (config.emit == "static" || static_library)) {
        refusals.push_back("--runtime-file needs an output that loads it: a program or a shared library "
                           "(--linkage shared); a static library bundle cannot deploy it");
    }
    for (const std::string& file : config.runtime_files) {
        if (missing(file)) refusals.push_back("--runtime-file '" + file + "': no such file");
    }
    if (const auto collision = find_file_name_collision(config.runtime_files)) {
        refusals.push_back("run-time files '" + collision->first + "' and '" + collision->second +
                           "' have the same file name, and both would be placed in one directory");
    }

    // The embedded-source fallback recompiles only the emitted .cpp files of a bundle (library-bundles.md §5.5), so it
    // would silently drop everything else the bundle links.
    if (is_library(config) && config.embed_source && (!config.extra_sources.empty() || !link_inputs.empty())) {
        refusals.push_back("--embed-source cannot be combined with --extra-source, --link-input or --native-archive: "
                           "the embedded-source fallback recompiles only the emitted C++ of the bundle's modules");
    }
    return refusals;
}

// The compile settings a library exports (library-bundles.md §5.2): checked wherever a library is configured, so
// `--check` finds a mistake as well. A non-library emit ignores them, as it ignores --export-ldflags.
void check_exports(const cli::Config& config, DiagnosticSink& sink) {
    const std::string subject = "library '" + config.lib_name + "'";
    for (const std::string& definition : config.export_defines) {
        if (cli::is_macro_name(cli::define_name(definition))) continue;
        sink.emplace_back(Severity::Error, Stage::Internal,
                          "exported define '" + definition + "': the name must match [A-Za-z_][A-Za-z0-9_]*");
    }
    for (const std::string& dir : config.export_include_dirs) {
        if (!is_relative_literal_include_dir(dir)) continue;
        sink.emplace_back(Severity::Error, Stage::Internal,
                          "exported include directory '" + dir + "' of " + subject + " is a relative path: a consumer "
                          "would resolve it against its own working directory; write ${NAME}/include, so the "
                          "consumer's environment supplies the location");
    }
    const std::pair<const char*, const std::vector<std::string>*> settings[] = {
        {"ccflag", &config.export_ccflags},
        {"define", &config.export_defines},
        {"include directory", &config.export_include_dirs}};
    for (const auto& [kind, values] : settings) {
        for (const std::string& value : *values) {
            if (!looks_like_literal_absolute_path(value)) continue;
            sink.emplace_back(config.strict_exports ? Severity::Error : Severity::Warning, Stage::Internal,
                              "exported " + std::string(kind) + " '" + value + "' of " + subject +
                                  " holds an absolute path of this machine, which a consumer's machine does not share; "
                                  "write it as ${NAME}/..., so the consumer's environment supplies it" +
                                  (config.strict_exports ? " (--strict-exports)" : ""));
        }
    }
}

// cl.exe has no Objective-C front end. The toolchain decides, not the flag alone: --windows-toolchain means nothing off
// Windows, and an explicit --cxx / --cc is classified by its own name (resolve_toolchain).
std::vector<std::string> objective_c_refusals(const cli::Config& config) {
    std::vector<std::string> refusals;
    for (const std::string& source : config.extra_sources) {
        if (!is_objective_c(source)) continue;
        backend::CxxInvokeRequest probe;
        probe.cxx = extra_source_compiler(config, *backend::source_language_for_path(source));
        probe.verbose = config.verbose;
        probe.windows_toolchain = backend::windows_toolchain_from_name(config.windows_toolchain);
        if (!config.emit_vcxproj.empty() ||
            backend::resolve_toolchain(probe).compiler_type == backend::CompilerType::MSVC) {
            refusals.push_back("--extra-source '" + source +
                               "': Objective-C sources need a Clang or GCC toolchain, and this build uses MSVC (cl.exe)");
        }
    }
    return refusals;
}

// What `--emit-vcxproj` needs (visual-studio.md §1): a Visual Studio project carries the classic MSVC build, so the
// run must reach S7 with cl.exe -- or, for the ClangCL toolset, clang-cl.exe, which reads the same command line -- as
// the toolchain, on any host: writing the project spawns no compiler.
std::vector<std::string> vcxproj_refusals(const cli::Config& config) {
    std::vector<std::string> refusals;
    if (config.check_only) refusals.push_back("--emit-vcxproj cannot be combined with --check");
    if (config.compile_only) refusals.push_back("--emit-vcxproj cannot be combined with -c / --emit cpp");
    const bool clang_cl = config.windows_toolchain == "clang-cl";
    if (config.windows_toolchain != "msvc" && !clang_cl) {
        refusals.push_back("--emit-vcxproj writes an MSVC project: it needs --windows-toolchain msvc or clang-cl");
    } else if (clang_cl && !config.cxx.empty()) {
        refusals.push_back("--emit-vcxproj writes a ClangCL project, which builds with Visual Studio's clang-cl: --cxx '" +
                           config.cxx + "' cannot be used");
    } else if (!config.cxx.empty() && fs::path(config.cxx).stem().string() != "cl") {
        refusals.push_back("--emit-vcxproj writes an MSVC project: --cxx '" + config.cxx + "' is not cl.exe");
    }
    const std::string sanitizer = sanitizer_refusal(config.windows_toolchain, config.sanitizers);
    if (!sanitizer.empty()) refusals.push_back(sanitizer);
    return refusals;
}

}  // namespace

std::string sanitizer_refusal(const std::string& toolchain, const std::vector<std::string>& sanitizers) {
    // LLVM has no ThreadSanitizer for the MSVC target; address and undefined work as on LLVM-mingw.
    const bool clang_cl = toolchain == "clang-cl";
    if (toolchain != "msvc" && !clang_cl) return {};
    for (const std::string& sanitizer : sanitizers) {
        if (sanitizer == "address" || (clang_cl && sanitizer == "undefined")) continue;
        return (clang_cl ? "clang-cl supports only -fsanitize=address and undefined"
                         : "MSVC supports only -fsanitize=address") +
               std::string(", not '") + sanitizer + "'";
    }
    return {};
}

std::string clang_cl_driver_refusal(const std::string& cxx) {
    // clang-cl is driven through clang++ (the same compiler, GNU-style command lines), and a clang-cl.exe given as --cxx
    // would be handed options it does not take.
    std::string name = fs::path(cxx).stem().string();
    std::transform(name.begin(), name.end(), name.begin(),
                   [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
    if (name != "clang-cl") return {};
    return "--windows-toolchain clang-cl drives clang++ (the same compiler with GNU-style options), not clang-cl.exe: "
           "pass --cxx " +
           (fs::path(cxx).parent_path() / "clang++.exe").string() + " or leave --cxx out to autodetect it";
}

DiagnosticSink check_request(const cli::Config& config) {
    DiagnosticSink sink;
    const auto refuse = [&](const std::string& message) {
        if (!message.empty()) sink.emplace_back(Severity::Error, Stage::Internal, message);
    };
    if (is_library(config) && config.lib_name.empty()) {
        refuse("--emit library requires --lib-name <name> (and optionally --lib-version)");
        return sink;
    }
    if (config.no_stdlib && !config.stdlib_flavor.empty()) {
        refuse("--stdlib-flavor has no meaning with --no-stdlib (no implicit stdlib)");
    }
    if (config.linkage == "shared" || config.emit == "shared") refuse(shared_linkage_refusal(config));
    for (const std::string& refusal : native_input_refusals(config)) refuse(refusal);
    if (config.emit == "static" && builds(config) && config.emit_vcxproj.empty() && config.output.empty() &&
        config.lib_name.empty()) {
        refuse("--emit static requires -o <file> or --lib-name <name>, which name the archive");
    }
    if (is_library(config) && !config.compile_only) check_exports(config, sink);
    if (builds(config)) {
        for (const std::string& refusal : objective_c_refusals(config)) refuse(refusal);
    }
    if (!config.emit_vcxproj.empty()) {
        for (const std::string& refusal : vcxproj_refusals(config)) refuse(refusal);
    }
#if defined(_WIN32)
    if (config.emit_vcxproj.empty()) {
        refuse(sanitizer_refusal(config.windows_toolchain, config.sanitizers));
        if (config.windows_toolchain == "clang-cl") refuse(clang_cl_driver_refusal(config.cxx));
    }
#endif
    return sink;
}

EntryPoint find_entry_point(const cli::Config& config, const std::set<std::string>& input_modules,
                            const std::map<std::string, sema::ResolvedInterface>& interfaces) {
    EntryPoint entry;
    const bool shared = is_shared_library(config);
    const auto refuse = [&](const std::string& why) {
        entry.refusal = why;
        return entry;
    };
    if (config.emit != "binary" && !(shared && !config.main_module.empty())) {
        // No bootstrap TU and no entry function to rename (modules.md §6.6).
        if (!config.entry_name.empty()) {
            entry.warning = "--entry-name '" + config.entry_name + "' is ignored: --emit " + config.emit +
                            (shared ? " generates an entry function only with --main" : " generates no entry function");
        }
        return entry;
    }
    if (shared) {
        const std::string prefix = codegen::library_entry_prefix(config.lib_name);
        if (config.entry_name == "main") {
            return refuse("--entry-name main cannot name a shared library's entry function: the host's own main would "
                          "collide with it (modules.md §6.6)");
        }
        if (config.entry_name == prefix + "_init" || config.entry_name == prefix + "_shutdown") {
            return refuse("--entry-name " + config.entry_name + " is already one of the library's C entry points "
                          "(shared-libraries.md §3b)");
        }
    }
    // The only module of a program is its entry.
    std::string module = config.main_module;
    if (module.empty() && input_modules.size() == 1) module = *input_modules.begin();
    if (module.empty()) {
        return refuse("--main <module> is required for a full build with more than one input module");
    }
    if (input_modules.count(module) == 0) return refuse("--main '" + module + "' is not one of the input modules");

    // Module top level is declarations-only, so there is no other program body to fall back to (modules.md §6.3).
    const auto& functions = interfaces.at(module).functions;
    const auto main = functions.find("__main__");
    if (main == functions.end()) {
        return refuse("entry module '" + module + "' has no `__main__() -> int` function -- module top level is "
                      "declarations-only; the program body belongs in `__main__`, whose return value becomes the "
                      "process exit code");
    }
    const sema::ResolvedType& result = main->second.return_type;
    if (!main->second.params.empty() || main->second.returns_none || result.nullable ||
        result.category != sema::TypeCategory::Value || !result.id.module.empty() || result.id.name != "int") {
        return refuse("entry module '" + module + "'s `__main__` must have exactly the signature `__main__() -> int`");
    }
    entry.module = module;
    return entry;
}

}  // namespace natpy::driver
