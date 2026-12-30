// backend_settings.cpp -- see backend_settings.h.
#include "backend_settings.h"

#include <algorithm>

#include "../codegen/type_mapping.h"

namespace natpy::driver {

std::optional<BackendSettings> backend_settings(const cli::Config& config,
                                                const std::vector<LoadedLibraryBundle>& bundles,
                                                const RuntimeIncludeDirs& runtime, const std::string& out_dir,
                                                bool owns_runtime, RunResult& result) {
    BackendSettings settings;
    backend::CxxInvokeRequest probe;
    probe.cxx = config.cxx;
    probe.verbose = config.verbose;
    probe.windows_toolchain = backend::windows_toolchain_from_name(config.windows_toolchain);
    settings.toolchain = backend::resolve_toolchain(probe);
    if (!config.emit_vcxproj.empty()) {
        // Built by MSBuild's cl.exe (or clang-cl.exe, which reads the same command line), which need not exist where the
        // project is written.
        settings.toolchain = {};
        settings.toolchain.cxx_path = "cl.exe";
        settings.toolchain.compiler_type = backend::CompilerType::MSVC;
    }
    settings.msvc_abi = backend::uses_msvc_abi(settings.toolchain);
    // The format follows the compiler natpy resolved, not merely the toolchain requested.
    const std::string target = slot_target(config);
    settings.format = object_format_for(target, settings.msvc_abi);
    settings.apple_embedded = apple_embedded_target(target);

    // Both memory models compile the same C++; the define picks the runtime's implementation (memory-model.md).
    if (config.no_gc) {
        settings.memory_model_cxxflags.push_back("-DNATPY_RT_NO_GC");
    } else {
#if defined(__linux__)
        // SGCL's collector runs on a std::thread, which only the Linux toolchains need to be told about.
        settings.memory_model_cxxflags.push_back("-pthread");
        settings.memory_model_ldflags.push_back("-pthread");
#endif
    }

    std::vector<BundleCompileExports> exports = bundle_compile_exports(bundles);
    if ((config.linkage == "shared" || config.emit == "shared") && !out_dir.empty()) {
        // Position-independent code on ELF, and on COFF the defines that make this build's library -- and, in a build of
        // `builtins`, the runtime -- export (shared-libraries.md §3a).
        const std::string suffix = config.lib_name.empty() ? "" : codegen::library_identifier(config.lib_name);
        const ExportedCompileSettings own = shared_build_compile_settings(settings.format, suffix, owns_runtime);
        exports.push_back({"--linkage shared", own.ccflags, own.defines, {}});
    }
    std::string error;
    std::optional<ExportedCompileSettings> exported =
        collect_exported_compile_settings(exports, process_environment, error);
    if (!exported.has_value()) {
        result.diagnostics.emplace_back(diagnostics::Severity::Error, diagnostics::Stage::Backend, error);
        result.exit_code = 2;
        return std::nullopt;
    }
    settings.exported = std::move(*exported);
    settings.compile_flags = compose_compile_flags(config, settings.memory_model_cxxflags, settings.exported);

    // A module named like a C header is emitted as `<name>/__init__.h` (module_header_relpath), so none of these can
    // shadow `<string.h>` and a plain -I serves every compiler. The program's own directories come last, so no user
    // header shadows a runtime, emitted or bundle one.
    settings.include_dirs = runtime.list();
    if (!out_dir.empty()) settings.include_dirs.push_back(out_dir);
    for (const LoadedLibraryBundle& bundle : bundles) settings.include_dirs.push_back(bundle.include_dir);
    for (const std::string& dir : settings.exported.include_dirs) {
        if (std::find(settings.include_dirs.begin(), settings.include_dirs.end(), dir) == settings.include_dirs.end()) {
            settings.include_dirs.push_back(dir);
        }
    }
    append_flags(settings.include_dirs, config.include_dirs);
    return settings;
}

}  // namespace natpy::driver
