// host_flags.cpp -- see host_flags.h.
#include "host_flags.h"

#include <algorithm>
#include <cctype>
#include <iostream>
#include <optional>
#include <set>
#include <string_view>

#include "../backend/process.h"
#include "../frontend/json.h"
#include "backend_settings.h"
#include "deployment.h"
#include "install_layout.h"
#include "library_bundle.h"

namespace natpy::driver {

using diagnostics::Severity;
using diagnostics::Stage;

namespace {

std::string shell_line(const std::vector<std::string>& arguments) {
#if defined(_WIN32)
    constexpr auto quoted = windows_shell_argument;
#else
    constexpr auto quoted = posix_shell_argument;
#endif
    std::string line;
    for (const std::string& argument : arguments) line += (line.empty() ? "" : " ") + quoted(argument);
    return line;
}

std::string json_list(const std::vector<std::string>& items) {
    std::string text;
    for (const std::string& item : items) text += (text.empty() ? "" : ", ") + frontend::json::json_quote(item);
    return "[" + text + "]";
}

}  // namespace

std::string windows_shell_argument(const std::string& argument) {
    // Quoting also keeps cmd.exe's operators literal; cmd still expands a %VAR% inside quotes, which no quoting
    // prevents.
    if (!argument.empty() && argument.find_first_of(" \t\"&|<>^%") == std::string::npos) return argument;
    return backend::quote_windows_argument(argument);
}

std::string posix_shell_argument(const std::string& argument) {
    const bool plain = !argument.empty() && std::all_of(argument.begin(), argument.end(), [](char c) {
        return std::isalnum(static_cast<unsigned char>(c)) != 0 ||
               std::string_view("_@%+=:,./-").find(c) != std::string_view::npos;
    });
    if (plain) return argument;
    std::string quoted = "'";
    for (char c : argument) quoted += c == '\'' ? std::string("'\\''") : std::string(1, c);
    return quoted + "'";
}

std::optional<HostFlags> host_flags(const cli::Config& config, const std::vector<LoadedLibraryBundle>& bundles,
                                    const BackendSettings& settings, RunResult& result) {
    HostFlags flags;
    const bool cl = backend::uses_cl_syntax(settings.toolchain);
    flags.compile = host_language_flags(cl, settings.toolchain.msvc_target);
    append_flags(flags.compile, settings.compile_flags.cxx);
    for (const std::string& dir : settings.include_dirs) flags.compile.push_back((cl ? "/I" : "-I") + dir);

    // clang-cl's link is its driver's too: the MSVC target, lld-link (which reads the LTO flavors' bitcode).
    if (settings.toolchain.msvc_target) flags.link = {backend::kClangMsvcTarget, "-fuse-ld=lld"};
    if (!append_bundle_links(bundles, std::nullopt, settings.msvc_abi, flags.link, result)) return std::nullopt;
    append_flags(flags.link, config.ldflags);
    append_flags(flags.link, settings.memory_model_ldflags);
    if (config.linkage == "shared") {
        append_flags(flags.link, shared_program_link_flags(settings.format, settings.apple_embedded));
    } else if (config.flto) {
        // A static LTO flavor's archives hold bitcode, which only an LTO link reads.
        const bool clang = settings.toolchain.compiler_type == backend::CompilerType::Clang;
        flags.link.push_back(cl ? "/LTCG" : clang ? "-flto=thin" : "-flto");
    }
    std::string error;
    const std::optional<std::vector<DeployedFile>> plan = runtime_deployment(bundles, std::nullopt, {}, error);
    if (!plan.has_value()) {
        result.diagnostics.emplace_back(Severity::Error, Stage::Backend, error);
        result.exit_code = 1;
        return std::nullopt;
    }
    for (const DeployedFile& file : *plan) flags.runtime.push_back(file.source);
    return flags;
}

RunResult run_host_flags(const cli::Config& config, const std::string& executable_path) {
    RunResult result;
    const auto fail = [&](Stage stage, const std::string& message, int exit_code) {
        result.diagnostics.emplace_back(Severity::Error, stage, message);
        result.exit_code = exit_code;
        return result;
    };
    const std::optional<std::string> unsupported = shared_linkage_unsupported(slot_target(config));
    if (config.linkage == "shared" && unsupported.has_value()) return fail(Stage::Internal, *unsupported, 2);

    const std::string install_prefix = resolve_install_prefix(executable_path, config.version);
    BuildBundles bundles;
    if (!load_build_bundles(config, executable_path, install_prefix, false, false, bundles, result)) return result;
    const std::string pinned = shared_dependency_refusal(bundles.loaded, std::nullopt);
    if (!pinned.empty()) return fail(Stage::Internal, pinned, 1);
    for (const LoadedLibraryBundle& bundle : bundles.loaded) {
        if (!bundle.source_fallback) continue;
        // Its modules would be compiled into the consumer, which a host's own build does not do.
        return fail(Stage::Internal, "library bundle '" + bundle.bundle_dir + "' has no compiled slot for this "
                    "target and backend, so a host cannot link it", 1);
    }
    const RuntimeIncludeDirs runtime_dirs = find_runtime_include_dirs(executable_path, install_prefix);
    const std::string missing = missing_runtime_headers(runtime_dirs, config.no_gc);
    if (!missing.empty()) return fail(Stage::Backend, missing, 3);
    const std::optional<BackendSettings> settings =
        backend_settings(config, bundles.loaded, runtime_dirs, "", false, result);
    if (!settings.has_value()) return result;
    const std::optional<HostFlags> flags = host_flags(config, bundles.loaded, *settings, result);
    if (!flags.has_value()) return result;

    if (config.host_flags_json) {
        std::cout << "{\"compile\": " << json_list(flags->compile) << ", \"link\": " << json_list(flags->link)
                  << ", \"runtime\": " << json_list(flags->runtime) << "}\n";
    } else {
        std::cout << "compile: " << shell_line(flags->compile) << "\nlink: " << shell_line(flags->link)
                  << "\nruntime: " << shell_line(flags->runtime) << "\n";
    }
    std::cout << std::flush;
    return result;
}

}  // namespace natpy::driver
