// native_build.h -- the pure, I/O-free decisions behind natpy's native-build features: which flags each source
// language is compiled with, how a bundle's archives and export flags reach the link line, which compile settings
// the bundles a build links export to it, and what a library accepts as a link input
// (docs/04-compiler-internals/project-config.md §7, library-bundles.md §5.2).
//
// Header-only on purpose: the driver (driver.cpp) is the only caller, and tests/unit/bundle_search_test.cpp checks
// these functions without linking the driver.
#pragma once

#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <filesystem>
#include <functional>
#include <cctype>
#include <optional>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "../backend/cxx_invoke.h"
#include "../cli/config.h"

namespace natpy::driver {

// --------------------------------------------------------------------------------------------------------------
// Compile flags per source language
// --------------------------------------------------------------------------------------------------------------

/// `-DNAME` / `-DNAME=V` for each "NAME" / "NAME=V" entry, in order. `-D` is the spelling of every toolchain
/// (`cl` accepts it), so the same list serves Clang, GCC and MSVC.
inline std::vector<std::string> render_defines(const std::vector<std::string>& defines) {
    std::vector<std::string> flags;
    flags.reserve(defines.size());
    for (const std::string& definition : defines) flags.push_back("-D" + definition);
    return flags;
}

/// The compile flag `-fsanitize=<kinds>` stands for (`/fsanitize=address` on MSVC), as `build_config` folds it into
/// `Config::cxxflags`; empty without sanitizers. Compiles that do not take `Config::cxxflags` (C and Objective-C)
/// need it spelled separately so that their objects are instrumented like the C++ ones.
inline std::vector<std::string> sanitizer_compile_flags(const cli::Config& config) {
    if (config.sanitizers.empty()) return {};
    std::string joined;
    for (const std::string& sanitizer : config.sanitizers) joined += (joined.empty() ? "" : ",") + sanitizer;
#if defined(_WIN32)
    if (config.windows_toolchain == "msvc") return {"/fsanitize=address"};
#endif
    return {"-fsanitize=" + joined};
}

/// The compile settings the bundles of a build export to it (library-bundles.md §5.2), expanded from the consumer's
/// environment and ordered for application: see `collect_exported_compile_settings`.
struct ExportedCompileSettings {
    std::vector<std::string> ccflags;       // before the consumer's own --ccflags, so the consumer can override
    std::vector<std::string> defines;       // "NAME" / "NAME=V", merged by name; the consumer's -D wins over all
    std::vector<std::string> include_dirs;  // after every bundle's include/ dir, before the consumer's --include-dir

    bool empty() const { return ccflags.empty() && defines.empty() && include_dirs.empty(); }
};

/// `defines` with the entries of `overrides` applied in order, each replacing a same-name entry in place (cli::add_define).
inline std::vector<std::string> merge_defines(std::vector<std::string> defines,
                                              const std::vector<std::string>& overrides) {
    for (const std::string& definition : overrides) cli::add_define(defines, definition);
    return defines;
}

/// The compile-flag list of each source language (project-config.md §7). Every list starts with the exported
/// `--ccflags` of the linked bundles, the build's own `--ccflags` and the `-D` defines (the exported ones merged
/// with the build's, the build's winning by name); the rest follows the language:
///   C++ (emitted modules, the bootstrap TU, .cpp .cc .cxx .c++)  --cxxflags, then the memory model's flags;
///   C (.c)                                                         --cflags;
///   Objective-C (.m)                                               --cflags, --objcflags;
///   Objective-C++ (.mm)                                            --cxxflags, --objcflags, then the memory model's.
/// A `.mm` file can include the C++ runtime headers, so it needs the memory model's `-DNATPY_RT_NO_GC` exactly as a
/// C++ source does; a C or Objective-C file cannot include them and takes none of it.
struct CompileFlags {
    std::vector<std::string> cxx;
    std::vector<std::string> c;
    std::vector<std::string> objc;
    std::vector<std::string> objcxx;

    const std::vector<std::string>& for_language(backend::SourceLanguage language) const {
        switch (language) {
            case backend::SourceLanguage::C:
                return c;
            case backend::SourceLanguage::ObjC:
                return objc;
            case backend::SourceLanguage::ObjCxx:
                return objcxx;
            case backend::SourceLanguage::Cxx:
                break;
        }
        return cxx;
    }
};

inline void append_flags(std::vector<std::string>& to, const std::vector<std::string>& from) {
    to.insert(to.end(), from.begin(), from.end());
}

/// Composes the lists above. `memory_model_cxxflags` is what `apply_memory_model_backend_flags` adds for the
/// build's backend. `config.cxxflags` already ends with the sanitizer flag (build_config), which is why the C and
/// Objective-C lists name it explicitly.
inline CompileFlags compose_compile_flags(const cli::Config& config,
                                          const std::vector<std::string>& memory_model_cxxflags,
                                          const ExportedCompileSettings& exports = {}) {
    const std::vector<std::string> defines = render_defines(merge_defines(exports.defines, config.defines));
    const std::vector<std::string> sanitizer = sanitizer_compile_flags(config);

    CompileFlags flags;
    for (std::vector<std::string>* list : {&flags.cxx, &flags.c, &flags.objc, &flags.objcxx}) {
        append_flags(*list, exports.ccflags);
        append_flags(*list, config.ccflags);
        append_flags(*list, defines);
    }
    append_flags(flags.cxx, config.cxxflags);
    append_flags(flags.cxx, memory_model_cxxflags);

    append_flags(flags.c, config.cflags);
    append_flags(flags.c, sanitizer);

    append_flags(flags.objc, config.cflags);
    append_flags(flags.objc, config.objcflags);
    append_flags(flags.objc, sanitizer);

    append_flags(flags.objcxx, config.cxxflags);
    append_flags(flags.objcxx, config.objcflags);
    append_flags(flags.objcxx, memory_model_cxxflags);
    return flags;
}

/// The compiler an extra source is built with: the `--cc` driver for C and Objective-C when given, the `--cxx`
/// driver (empty = autodetect) for everything else.
inline const std::string& extra_source_compiler(const cli::Config& config, backend::SourceLanguage language) {
    const bool c_family = language == backend::SourceLanguage::C || language == backend::SourceLanguage::ObjC;
    return c_family && !config.cc.empty() ? config.cc : config.cxx;
}

/// `<out_dir>/__natpy_extra__/<index>_<stem>.o`: the object of the `index`-th extra source. Never next to the
/// user's source; the index keeps same-named sources of different directories apart.
inline std::string extra_object_path(const std::string& out_dir, std::size_t index, const std::string& source) {
    return out_dir + "/__natpy_extra__/" + std::to_string(index) + "_" +
           std::filesystem::path(source).stem().string() + ".o";
}

/// Human name of a source language, for messages.
inline const char* language_label(backend::SourceLanguage language) {
    switch (language) {
        case backend::SourceLanguage::C:
            return "C";
        case backend::SourceLanguage::ObjC:
            return "Objective-C";
        case backend::SourceLanguage::ObjCxx:
            return "Objective-C++";
        case backend::SourceLanguage::Cxx:
            break;
    }
    return "C++";
}

// --------------------------------------------------------------------------------------------------------------
// Shared libraries (docs/04-compiler-internals/shared-libraries.md)
// --------------------------------------------------------------------------------------------------------------

enum class ObjectFormat { Elf, MachO, Coff };

/// The object format a build for slot label `target` produces, which decides how a shared library is named, linked and
/// exported. MSVC always writes COFF. Otherwise the label decides: natpy's own (`macos-universal`, `ios-arm64`,
/// `windows-x86_64-gnu`, `xbox-series`, `linux-x86_64`, `linux-arm64`, ...) and the usual triple spellings (`aarch64-apple-darwin`,
/// `x86_64-pc-windows-msvc`, `x86_64-w64-mingw32`); anything else is ELF, the format of every other target.
inline ObjectFormat object_format_for(std::string_view target, bool msvc = false) {
    if (msvc) return ObjectFormat::Coff;
    auto has = [&](std::string_view part) { return target.find(part) != std::string_view::npos; };
    auto starts = [&](std::string_view prefix) { return target.substr(0, prefix.size()) == prefix; };
    if (has("apple") || has("darwin") || starts("macos") || starts("ios") || starts("tvos") || starts("watchos") ||
        starts("visionos") || starts("xros")) {
        return ObjectFormat::MachO;
    }
    if (has("windows") || has("win32") || has("msvc") || has("mingw") || has("cygwin") || starts("xbox") ||
        has("gdk")) {
        return ObjectFormat::Coff;
    }
    return ObjectFormat::Elf;
}

/// True for an Apple target other than macOS (iOS, tvOS, watchOS, visionOS, their simulators): its shared libraries
/// are frameworks, which an app embeds in its `Frameworks/` directory (shared-libraries.md §3e).
inline bool apple_embedded_target(std::string_view target) {
    // Mac Catalyst (`-apple-ios<v>-macabi`) runs on macOS, whose frameworks are versioned ones: not this layout.
    if (target.find("-macabi") != std::string_view::npos) return false;
    for (std::string_view prefix : {"ios", "tvos", "watchos", "visionos", "xros"}) {
        if (target.substr(0, prefix.size()) == prefix) return true;
    }
    for (std::string_view part : {"-apple-ios", "-apple-tvos", "-apple-watchos", "-apple-visionos", "-apple-xros"}) {
        if (target.find(part) != std::string_view::npos) return true;
    }
    return false;
}

/// True for a framework's directory name, `<name>.framework`.
inline bool is_framework_name(std::string_view name) {
    constexpr std::string_view suffix = ".framework";
    return name.size() > suffix.size() && name.substr(name.size() - suffix.size()) == suffix;
}

/// The library binary inside the framework directory `framework` (`X/Foo.framework` -> `X/Foo.framework/Foo`).
inline std::string framework_binary(const std::string& framework) {
    const std::filesystem::path path(framework);
    return (path / path.stem()).string();
}

/// The deployment target an Apple compile names among `flags` -- `-target <arch>-apple-<os><version>[-simulator]`
/// (or `--target=`), `-m<os>-version-min=<version>` -- which a framework's Info.plist must state; nullopt when none.
inline std::optional<std::string> apple_minimum_os_version(const std::vector<std::string>& flags) {
    auto version_after = [](std::string_view text) -> std::string {
        std::size_t start = 0;
        while (start < text.size() && !std::isdigit(static_cast<unsigned char>(text[start]))) ++start;
        std::size_t end = start;
        while (end < text.size() && (std::isdigit(static_cast<unsigned char>(text[end])) || text[end] == '.')) ++end;
        return std::string(text.substr(start, end - start));
    };
    std::optional<std::string> found;
    for (std::size_t i = 0; i < flags.size(); ++i) {
        std::string_view flag = flags[i];
        std::string_view triple;
        if ((flag == "-target" || flag == "--target") && i + 1 < flags.size()) {
            triple = flags[i + 1];
        } else if (flag.substr(0, 9) == "--target=") {
            triple = flag.substr(9);
        } else if (flag.substr(0, 2) == "-m" && flag.find("-version-min=") != std::string_view::npos) {
            const std::string version = version_after(flag.substr(flag.find('=') + 1));
            if (!version.empty()) found = version;
            continue;
        }
        const std::size_t apple = triple.find("-apple-");
        if (apple == std::string_view::npos) continue;
        const std::string version = version_after(triple.substr(apple + 7));
        if (!version.empty()) found = version;
    }
    return found;
}

/// A framework's Info.plist (shared-libraries.md §3e): what an app's embedding and the App Store check of it require.
/// `platform` is the CFBundleSupportedPlatforms entry (`iPhoneOS`, `iPhoneSimulator`, ...).
inline std::string framework_info_plist(const std::string& name, const std::string& bundle_id,
                                        const std::string& version, const std::string& minimum_os,
                                        const std::string& platform) {
    auto escaped = [](const std::string& text) {
        std::string out;
        for (char c : text) {
            if (c == '&') out += "&amp;";
            else if (c == '<') out += "&lt;";
            else if (c == '>') out += "&gt;";
            else out += c;
        }
        return out;
    };
    auto entry = [&](const std::string& key, const std::string& value) {
        return "\t<key>" + key + "</key>\n\t<string>" + escaped(value) + "</string>\n";
    };
    return "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
           "<!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" "
           "\"http://www.apple.com/DTDs/PropertyList-1.0.dtd\">\n"
           "<plist version=\"1.0\">\n<dict>\n" +
           entry("CFBundleDevelopmentRegion", "en") + entry("CFBundleExecutable", name) +
           entry("CFBundleIdentifier", bundle_id) + entry("CFBundleInfoDictionaryVersion", "6.0") +
           entry("CFBundleName", name) + entry("CFBundlePackageType", "FMWK") +
           entry("CFBundleShortVersionString", version) + entry("CFBundleVersion", version) +
           "\t<key>CFBundleSupportedPlatforms</key>\n\t<array>\n\t\t<string>" + platform + "</string>\n\t</array>\n" +
           entry("MinimumOSVersion", minimum_os) + "</dict>\n</plist>\n";
}

/// The CFBundleSupportedPlatforms entry of an Apple embedded target label.
inline std::string apple_supported_platform(std::string_view target) {
    const bool simulator = target.find("simulator") != std::string_view::npos;
    if (target.find("tvos") != std::string_view::npos) return simulator ? "AppleTVSimulator" : "AppleTVOS";
    if (target.find("watchos") != std::string_view::npos) return simulator ? "WatchSimulator" : "WatchOS";
    if (target.find("visionos") != std::string_view::npos || target.find("xros") != std::string_view::npos) {
        return simulator ? "XRSimulator" : "XROS";
    }
    return simulator ? "iPhoneSimulator" : "iPhoneOS";
}

/// Why shared linkage is not offered for `target`, nullopt when it is: console modules (PRX, NRO) and Android
/// cannot be designed or verified without their SDKs and devices (shared-libraries.md §5).
inline std::optional<std::string> shared_linkage_unsupported(std::string_view target) {
    for (std::string_view prefix : {"ps4", "ps5", "switch", "android"}) {
        if (target.substr(0, prefix.size()) == prefix) {
            return "shared linkage is not designed for target '" + std::string(target) +
                   "' (shared-libraries.md, Open design questions); use --linkage static";
        }
    }
    return std::nullopt;
}

/// The files of shared library `name`: what the linker writes and the loader loads (`dso`), what a consumer links
/// against (`link`: the DSO itself, or its import library on Windows), and MSVC's program database (`debug`).
struct SharedLibraryNames {
    std::string dso;
    std::string link;
    std::string debug;
};

inline SharedLibraryNames shared_library_names(ObjectFormat format, bool msvc, const std::string& name,
                                               bool framework = false) {
    if (framework) return {name + ".framework", name + ".framework", ""};
    switch (format) {
        case ObjectFormat::Coff:
            if (msvc) return {name + ".dll", name + ".lib", name + ".pdb"};
            return {"lib" + name + ".dll", "lib" + name + ".dll.a", ""};
        case ObjectFormat::MachO:
            return {"lib" + name + ".dylib", "lib" + name + ".dylib", ""};
        case ObjectFormat::Elf:
            break;
    }
    return {"lib" + name + ".so", "lib" + name + ".so", ""};
}

/// The files of a shared library linked to the file `dso` a user named (`-o`): its import library and program
/// database sit beside it, named after it.
inline SharedLibraryNames shared_library_names_for_output(ObjectFormat format, bool msvc, const std::string& dso) {
    const std::filesystem::path path(dso);
    const std::string file = path.filename().string();
    const std::string stem = path.stem().string();
    if (format == ObjectFormat::Coff) {
        if (msvc) return {file, stem + ".lib", stem + ".pdb"};
        return {file, file + ".a", ""};
    }
    return {file, file, ""};
}

/// The link flags that make the DSO written into `dir` what shared-libraries.md describes: its own name for the
/// loader (ELF soname, Mach-O `@rpath` install name), its import library and program database on Windows, its
/// dependencies found next to it, and never unloaded on ELF (I5). Spelled for `cl`'s `/link` on MSVC (`cl_syntax`),
/// and forwarded with `-Wl,` to lld-link by clang-cl's driver.
inline std::vector<std::string> shared_library_link_flags(ObjectFormat format, bool msvc, const std::string& dir,
                                                          const SharedLibraryNames& names, bool cl_syntax = true) {
    switch (format) {
        case ObjectFormat::Coff:
            if (msvc && cl_syntax) return {"/IMPLIB:" + dir + "/" + names.link, "/PDB:" + dir + "/" + names.debug};
            if (msvc) return {"-Wl,/IMPLIB:" + dir + "/" + names.link, "-Wl,/PDB:" + dir + "/" + names.debug};
            return {"-Wl,--out-implib," + dir + "/" + names.link};
        case ObjectFormat::MachO:
            if (is_framework_name(names.dso)) {
                // Embedded in an app's Frameworks/ beside the frameworks it needs; an app finds it there too.
                const std::string stem = names.dso.substr(0, names.dso.size() - std::string_view(".framework").size());
                return {"-Wl,-install_name,@rpath/" + names.dso + "/" + stem, "-Wl,-headerpad_max_install_names",
                        "-Wl,-rpath,@loader_path/..", "-Wl,-rpath,@executable_path/Frameworks"};
            }
            return {"-Wl,-install_name,@rpath/" + names.dso, "-Wl,-headerpad_max_install_names",
                    "-Wl,-rpath,@loader_path"};
        case ObjectFormat::Elf:
            break;
    }
    return {"-Wl,-soname," + names.dso, "-Wl,-z,nodelete", "-Wl,-rpath,$ORIGIN"};
}

/// The language flags every C++ compile natpy runs carries (build_cxx_argv, build_msvc_argv in
/// src/backend/cxx_invoke.cpp) that a host compiling NatPy headers needs too (shared-libraries.md §3d): C++20, and on
/// MSVC the exception model, the conforming parser, a truthful `__cplusplus` and the dynamic CRT the libraries use;
/// on clang-cl (`msvc_target`) the MSVC target and that same CRT.
inline std::vector<std::string> host_language_flags(bool msvc, bool msvc_target = false) {
    if (msvc) return {"/std:c++20", "/Zc:__cplusplus", "/EHsc", "/permissive-", "/MD"};
    if (msvc_target) return {"--target=x86_64-pc-windows-msvc", "-fms-runtime-lib=dll", "-std=c++20"};
    return {"-std=c++20"};
}

/// What a program linking shared NatPy libraries adds to its link (shared-libraries.md I3): the directory it runs
/// from as a run-time search path, where the libraries are deployed (Windows always searches it), and its dynamic
/// symbols exported, so the loader merges the program's weak typeinfo with the libraries' copies -- ld64's LTO
/// otherwise internalizes it and an exception from a library misses the program's handlers.
inline std::vector<std::string> shared_program_link_flags(ObjectFormat format, bool apple_embedded = false) {
    switch (format) {
        case ObjectFormat::Coff:
            return {};
        case ObjectFormat::MachO:
            // An app's frameworks sit in its Frameworks/ directory (shared-libraries.md §3e).
            if (apple_embedded) return {"-Wl,-rpath,@executable_path/Frameworks", "-Wl,-export_dynamic"};
            return {"-Wl,-rpath,@loader_path", "-Wl,-export_dynamic"};
        case ObjectFormat::Elf:
            break;
    }
    return {"-Wl,-rpath,$ORIGIN", "-Wl,--export-dynamic"};
}

/// True for a name that stays in the directory it is joined to: not empty, `.` or `..`, and without a separator, a
/// drive or a root.
inline bool is_plain_file_name(const std::string& name) {
    return !name.empty() && name != "." && name != ".." && name.find_first_of("/\\:") == std::string::npos;
}

/// One file to place next to a linked output: `source`, copied to the output's directory as `name`.
struct DeployedFile {
    std::string source;
    std::string name;
};

/// The run-time files of the shared libraries a build links, placed next to its output so it loads them from there
/// (shared-libraries.md, "Deployment"), in library order; `files` are (directory, file names) per library. Two
/// different sources under one name cannot both be deployed: nullopt, with both in `collision`.
inline std::optional<std::vector<DeployedFile>> plan_deployment(
    const std::vector<std::pair<std::string, std::vector<std::string>>>& files,
    std::pair<std::string, std::string>* collision) {
    std::vector<DeployedFile> plan;
    for (const auto& [dir, names] : files) {
        for (const std::string& name : names) {
            const std::string source = (std::filesystem::path(dir) / name).string();
            const auto same =
                std::find_if(plan.begin(), plan.end(), [&](const DeployedFile& f) { return f.name == name; });
            if (same == plan.end()) {
                plan.push_back({source, name});
            } else if (same->source != source) {
                if (collision != nullptr) *collision = {same->source, source};
                return std::nullopt;
            }
        }
    }
    return plan;
}

/// Compile settings shared linkage adds to every compile of a build: position-independent code on ELF, and on COFF
/// the defines that make the build's own library macro export (`NATPY_BUILDING_<lib>`, and the runtime's
/// `NATPY_RT_BUILDING` when the build compiles `builtins`, the runtime's owner). ELF and Mach-O export by default
/// visibility, so their objects need no define and stay the same for every linkage.
inline ExportedCompileSettings shared_build_compile_settings(ObjectFormat format, const std::string& library_macro_suffix,
                                                             bool owns_runtime) {
    ExportedCompileSettings settings;
    if (format == ObjectFormat::Elf) settings.ccflags.push_back("-fPIC");
    if (format == ObjectFormat::Coff) {
        if (!library_macro_suffix.empty()) settings.defines.push_back("NATPY_BUILDING_" + library_macro_suffix);
        if (owns_runtime) settings.defines.push_back("NATPY_RT_BUILDING");
    }
    return settings;
}

/// The defines a shared library's slot exports to its consumers on COFF: its own library macro imports
/// (`NATPY_SHARED_<lib>`), and so does the runtime's when the library owns it (`NATPY_RT_SHARED`).
inline std::vector<std::string> shared_slot_defines(ObjectFormat format, const std::string& library_macro_suffix,
                                                    bool owns_runtime) {
    if (format != ObjectFormat::Coff) return {};
    std::vector<std::string> defines = {"NATPY_SHARED_" + library_macro_suffix};
    if (owns_runtime) defines.push_back("NATPY_RT_SHARED");
    return defines;
}

// --------------------------------------------------------------------------------------------------------------
// Link inputs of a library
// --------------------------------------------------------------------------------------------------------------

enum class LinkInputKind {
    Archive,        // .a .lib: copied into the bundle's slot and listed in the manifest's `link`
    Object,         // .o .obj: added to the bundle's own archive
    SharedLibrary,  // .so .dylib .dll .tbd: a static bundle cannot take one; a shared library links it in
    Unsupported,
};

/// What a library bundle makes of the prebuilt file `path` named by `--link-input` / `--native-archive`, by its
/// extension (case-insensitive; `libfoo.so.1` is a shared library too).
inline LinkInputKind classify_link_input(std::string_view path) {
    const std::size_t separator = path.find_last_of("/\\");
    std::string name(separator == std::string_view::npos ? path : path.substr(separator + 1));
    for (char& c : name) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    auto ends_with = [&](std::string_view suffix) {
        return name.size() > suffix.size() && name.compare(name.size() - suffix.size(), suffix.size(), suffix) == 0;
    };
    if (ends_with(".so") || name.find(".so.") != std::string::npos || ends_with(".dylib") || ends_with(".dll") ||
        ends_with(".tbd")) {
        return LinkInputKind::SharedLibrary;
    }
    if (ends_with(".a") || ends_with(".lib")) return LinkInputKind::Archive;
    if (ends_with(".o") || ends_with(".obj")) return LinkInputKind::Object;
    return LinkInputKind::Unsupported;
}

/// The usage error for a link input a static library bundle cannot take (`kind` is Unsupported or SharedLibrary).
inline std::string rejected_library_link_input_message(const std::string& path, LinkInputKind kind) {
    if (kind == LinkInputKind::SharedLibrary) {
        return "link input '" + path +
               "': a static library bundle cannot link a shared library for its consumers; build the library with "
               "--linkage shared, which links it in and ships it with --runtime-file, or pass the linker flags its "
               "consumers need with --export-ldflag, for example --export-ldflag -l<name>";
    }
    return "link input '" + path +
           "': a library bundle takes static archives (.a, .lib) and object files (.o, .obj) only";
}

/// The first two paths of `paths` that differ but share a file name, nullopt when there are none: a bundle's slot
/// holds one file per name, so two such archives cannot both be shipped.
inline std::optional<std::pair<std::string, std::string>> find_file_name_collision(
    const std::vector<std::string>& paths) {
    for (std::size_t i = 0; i < paths.size(); ++i) {
        for (std::size_t j = i + 1; j < paths.size(); ++j) {
            if (paths[i] != paths[j] &&
                std::filesystem::path(paths[i]).filename() == std::filesystem::path(paths[j]).filename()) {
                return std::make_pair(paths[i], paths[j]);
            }
        }
    }
    return std::nullopt;
}

// --------------------------------------------------------------------------------------------------------------
// Export flags
// --------------------------------------------------------------------------------------------------------------

/// Looks an environment variable up; nullopt when it is not defined (an empty value is defined).
using EnvLookup = std::function<std::optional<std::string>(const std::string&)>;

inline std::optional<std::string> process_environment(const std::string& name) {
    const char* value = std::getenv(name.c_str());
    if (value == nullptr) return std::nullopt;
    return std::string(value);
}

/// Outcome of `expand_export_flag`.
struct ExportFlagExpansion {
    bool ok = true;
    std::string value;     // the expanded token, when ok
    std::string variable;  // the environment variable that has no value and no default, when !ok for that reason
    std::string error;     // why !ok
};

inline bool is_variable_name(std::string_view name) {
    if (name.empty()) return false;
    for (std::size_t i = 0; i < name.size(); ++i) {
        const char c = name[i];
        const bool letter = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_';
        const bool digit = c >= '0' && c <= '9';
        if (!letter && !(digit && i > 0)) return false;
    }
    return true;
}

/// Expands one export flag against the consumer's environment (library-bundles.md §5.2):
///   `${NAME}`            the value of NAME; NAME not defined is an error naming it, one defined as empty is empty;
///   `${NAME:-default}`   the value of NAME, else `default` (verbatim, up to the first `}`) when NAME is unset or
///                        empty -- POSIX's `:-`, the same meaning as in a pyproject.toml string;
///   `$$`                 a literal `$`.
/// Any other `$` stays literal (`-Wl,-rpath,$ORIGIN` needs no escape), an unterminated `${` or a malformed name
/// is an error. The result is one argument: it is never split on whitespace, and an empty one is dropped by the
/// caller.
inline ExportFlagExpansion expand_export_flag(std::string_view flag, const EnvLookup& lookup) {
    ExportFlagExpansion result;
    std::string out;
    for (std::size_t i = 0; i < flag.size();) {
        const char c = flag[i];
        if (c != '$') {
            out += c;
            ++i;
            continue;
        }
        if (i + 1 < flag.size() && flag[i + 1] == '$') {
            out += '$';
            i += 2;
            continue;
        }
        if (i + 1 < flag.size() && flag[i + 1] == '{') {
            const std::size_t close = flag.find('}', i + 2);
            if (close == std::string_view::npos) {
                result.ok = false;
                result.error = "'${' without a closing '}' in the export flag '" + std::string(flag) + "'";
                return result;
            }
            const std::string_view body = flag.substr(i + 2, close - (i + 2));
            const std::size_t separator = body.find(":-");
            const std::string_view name = separator == std::string_view::npos ? body : body.substr(0, separator);
            if (!is_variable_name(name)) {
                result.ok = false;
                result.error = "'${" + std::string(body) + "}' in the export flag '" + std::string(flag) +
                               "' does not name an environment variable ([A-Za-z_][A-Za-z0-9_]*)";
                return result;
            }
            const std::optional<std::string> value = lookup(std::string(name));
            const bool has_default = separator != std::string_view::npos;
            if (value.has_value() && (!value->empty() || !has_default)) {
                out += *value;  // a value, or an empty one with no default to stand in for it
            } else if (has_default) {
                out += body.substr(separator + 2);  // unset or empty: POSIX's `:-`
            } else {
                result.ok = false;
                result.variable = std::string(name);
                result.error = "the export flag '" + std::string(flag) + "' needs the environment variable " +
                               result.variable + ", which is not defined (a default makes it optional: ${" +
                               result.variable + ":-<default>})";
                return result;
            }
            i = close + 1;
            continue;
        }
        out += '$';
        ++i;
    }
    result.value = std::move(out);
    return result;
}

// --------------------------------------------------------------------------------------------------------------
// Exported compile settings
// --------------------------------------------------------------------------------------------------------------

/// What one bundle's manifest slot exports for its consumers' compiles, as stored: `${NAME}` references unexpanded.
struct BundleCompileExports {
    std::string bundle;                     // for messages
    std::vector<std::string> ccflags;       // targets[].ccflags
    std::vector<std::string> defines;       // targets[].defines: "NAME" / "NAME=V"
    std::vector<std::string> include_dirs;  // targets[].include_dirs
};

/// Expands and orders the settings `bundles` (given in library order: dependents first, the stdlib last) export to
/// a build (library-bundles.md §5.2). Bundles apply dependencies first, so a dependent can override what it
/// builds on and the consumer, whose own settings come after all of them, overrides everything:
///   ccflags       the expanded lists in that order; a list identical to one already applied is skipped (flags
///                 come in pairs, so single tokens are never de-duplicated); an empty expansion is dropped;
///   defines       merged by name, a later (more dependent) definition replacing the earlier in place;
///   include_dirs  in that order, exact duplicates removed.
/// A variable that is not defined (and has no default) fails with `*error` naming the bundle and the variable; so
/// does a define that is not NAME or NAME=VALUE once expanded.
inline std::optional<ExportedCompileSettings> collect_exported_compile_settings(
    const std::vector<BundleCompileExports>& bundles, const EnvLookup& lookup, std::string* error) {
    ExportedCompileSettings settings;
    std::vector<std::vector<std::string>> applied_ccflags;
    const auto fail = [&](const std::string& bundle, const std::string& message) {
        if (error != nullptr) *error = "library bundle '" + bundle + "': " + message;
        return std::optional<ExportedCompileSettings>();
    };
    const auto expand_all = [&](const std::vector<std::string>& raw, std::vector<std::string>& expanded,
                                std::string& message) {
        for (const std::string& item : raw) {
            ExportFlagExpansion expansion = expand_export_flag(item, lookup);
            if (!expansion.ok) {
                message = expansion.error;
                return false;
            }
            if (!expansion.value.empty()) expanded.push_back(std::move(expansion.value));
        }
        return true;
    };

    for (auto it = bundles.rbegin(); it != bundles.rend(); ++it) {
        const BundleCompileExports& bundle = *it;
        std::string message;

        std::vector<std::string> ccflags;
        if (!expand_all(bundle.ccflags, ccflags, message)) return fail(bundle.bundle, message);
        if (!ccflags.empty() &&
            std::find(applied_ccflags.begin(), applied_ccflags.end(), ccflags) == applied_ccflags.end()) {
            append_flags(settings.ccflags, ccflags);
            applied_ccflags.push_back(std::move(ccflags));
        }

        std::vector<std::string> defines;
        if (!expand_all(bundle.defines, defines, message)) return fail(bundle.bundle, message);
        for (const std::string& definition : defines) {
            if (!cli::add_define(settings.defines, definition)) {
                return fail(bundle.bundle, "the exported define '" + definition +
                                               "' is not NAME or NAME=VALUE with NAME matching [A-Za-z_][A-Za-z0-9_]*");
            }
        }

        std::vector<std::string> include_dirs;
        if (!expand_all(bundle.include_dirs, include_dirs, message)) return fail(bundle.bundle, message);
        for (std::string& dir : include_dirs) {
            if (std::find(settings.include_dirs.begin(), settings.include_dirs.end(), dir) == settings.include_dirs.end()) {
                settings.include_dirs.push_back(std::move(dir));
            }
        }
    }
    return settings;
}

/// Whether a drive-letter or UNC or rooted spelling begins `text` (not the stricter test of the next function).
inline bool starts_with_absolute_path(std::string_view text) {
    if (text.size() >= 3 && ((text[0] >= 'A' && text[0] <= 'Z') || (text[0] >= 'a' && text[0] <= 'z')) &&
        text[1] == ':' && (text[2] == '\\' || text[2] == '/')) {
        return true;  // X:\ and X:/
    }
    if (text.size() >= 3 && text[0] == '\\' && text[1] == '\\' && text[2] != '\\') return true;  // \\server\share
    return false;
}

/// Whether an exported setting spells a machine's absolute path literally, which a consumer's machine does not share
/// (library-bundles.md §5.2). `value` is one ccflag, one include directory or one `NAME=VALUE` define. A known
/// path-taking prefix (-I, -isystem, -iquote, -isysroot, --sysroot=, -F, -L, /I, /imsvc, /LIBPATH:) is looked
/// through, and so is the part after a first `=`; what is then left must begin with `X:\`, `X:/`, `\\server\` or a
/// rooted path of at least two segments (`/usr/include`; `/W4` and `/Zc:wchar_t` are flags). A path that begins with a
/// `${...}` reference (or `$$`) is not literal, and neither is a `${VAR:-/default}` default.
inline bool looks_like_literal_absolute_path(std::string_view value) {
    static constexpr std::string_view kPrefixes[] = {"--sysroot=", "-isysroot", "-isystem", "-iquote", "/LIBPATH:",
                                                     "/imsvc",     "-I",        "-F",       "-L",      "/I"};
    const auto absolute = [](std::string_view text) {
        if (starts_with_absolute_path(text)) return true;
        if (text.empty() || text[0] != '/') return false;
        const std::size_t second = text.find('/', 1);
        return second != std::string_view::npos && second > 1 && second + 1 < text.size();
    };
    std::string_view candidate = value;
    for (std::string_view prefix : kPrefixes) {
        if (candidate.substr(0, prefix.size()) == prefix) {
            candidate.remove_prefix(prefix.size());
            while (!candidate.empty() && candidate.front() == ' ') candidate.remove_prefix(1);
            break;
        }
    }
    if (absolute(candidate)) return true;
    const std::size_t equals = candidate.find('=');
    return equals != std::string_view::npos && absolute(candidate.substr(equals + 1));
}

/// An exported include directory that is not absolute and holds no `${...}` reference: it would be resolved against
/// the consumer's working directory, so it is an error at library-build time.
inline bool is_relative_literal_include_dir(std::string_view dir) {
    if (dir.empty() || dir.find("${") != std::string_view::npos) return false;
    return dir.front() != '/' && dir.front() != '\\' && !starts_with_absolute_path(dir);
}

// --------------------------------------------------------------------------------------------------------------
// A bundle's share of the link line
// --------------------------------------------------------------------------------------------------------------

/// Outcome of `bundle_link_arguments`.
struct BundleLinkResult {
    bool ok = true;
    int exit_code = 0;  // when !ok: 2 for an export flag that cannot be expanded (usage), 3 for an empty slot
    std::string error;
};

/// True for `lib<name>.a`, the GNU naming convention `-l<name>` stands for.
inline bool is_gnu_library_name(const std::string& filename) {
    return filename.size() > 5 && filename.compare(0, 3, "lib") == 0 &&
           filename.compare(filename.size() - 2, 2, ".a") == 0;
}

/// Appends to `out` what a consumer's link line carries for one bundle (library-bundles.md §5.2): its slot's
/// archives, then its slot's export flags expanded from `env`. A `lib<name>.a` of a GNU toolchain is named with
/// `-L<link_dir> -l<name>`; every other archive is linked by its full path (a vendored `foo.a`, `foo.lib`, or
/// anything on MSVC, which has no -l). A shared bundle's files are always linked by full path, so `-l` never picks a
/// same-named static archive of another directory (`libfoo.dll.a` looks like one). `out` is left untouched on failure.
inline BundleLinkResult bundle_link_arguments(const std::string& bundle_name, const std::string& link_dir,
                                              const std::vector<std::string>& archives,
                                              const std::vector<std::string>& export_ldflags, bool msvc,
                                              const EnvLookup& env, std::vector<std::string>& out,
                                              bool shared = false) {
    BundleLinkResult result;
    if (archives.empty()) {
        result.ok = false;
        result.exit_code = 3;
        result.error = "library bundle's link directory '" + link_dir + "' contains no archive to link";
        return result;
    }
    std::vector<std::string> arguments;
    if (!msvc && !shared) arguments.push_back("-L" + link_dir);
    for (const std::string& filename : archives) {
        if (is_framework_name(filename)) {
            arguments.push_back(framework_binary((std::filesystem::path(link_dir) / filename).string()));
        } else if (!msvc && !shared && is_gnu_library_name(filename)) {
            arguments.push_back("-l" + filename.substr(3, filename.size() - 3 - 2));
        } else {
            arguments.push_back((std::filesystem::path(link_dir) / filename).string());
        }
    }
    for (const std::string& flag : export_ldflags) {
        ExportFlagExpansion expansion = expand_export_flag(flag, env);
        if (!expansion.ok) {
            result.ok = false;
            result.exit_code = 2;
            result.error = "library bundle '" + bundle_name + "': " + expansion.error;
            return result;
        }
        if (!expansion.value.empty()) arguments.push_back(std::move(expansion.value));
    }
    append_flags(out, arguments);
    return result;
}

// --------------------------------------------------------------------------------------------------------------
// Splitting a bundle's own archive
// --------------------------------------------------------------------------------------------------------------

/// The most object bytes one archive written by `lib.exe` holds before the bundle's own archive is split
/// (library-bundles.md §5.1). `lib.exe` refuses to write an archive whose image passes 4 GiB (LNK1248, "image size
/// exceeds maximum allowable size (FFFFFFFF)": the COFF archive format stores member offsets in 32 bits), and the
/// objects of an LTCG (`/GL`) build are big enough to get there. The image is the members plus their headers, the
/// two linker members (the symbol table, written twice) and the long-name table, which grow with the number of
/// objects and symbols rather than with their bytes; 1.5 GiB of objects leaves well over half of the limit to them.
inline constexpr std::uintmax_t kMsvcArchiveMaxObjectBytes = std::uintmax_t{3} << 29;  // 1.5 GiB

/// `objects` (whose sizes in bytes are `sizes`, same order) cut into consecutive groups whose summed sizes stay at or
/// under `max_bytes`, keeping the order; an object bigger than `max_bytes` gets a group of its own. A `max_bytes` of
/// 0 means no limit: one group with everything. Empty `objects` give no group.
inline std::vector<std::vector<std::string>> partition_archive_members(const std::vector<std::string>& objects,
                                                                        const std::vector<std::uintmax_t>& sizes,
                                                                        std::uintmax_t max_bytes) {
    std::vector<std::vector<std::string>> groups;
    std::uintmax_t group_bytes = 0;
    for (std::size_t i = 0; i < objects.size(); ++i) {
        const std::uintmax_t size = i < sizes.size() ? sizes[i] : 0;
        const bool fits = max_bytes == 0 || (size <= max_bytes && group_bytes <= max_bytes - size);
        if (groups.empty() || (!fits && !groups.back().empty())) {
            groups.emplace_back();
            group_bytes = 0;
        }
        groups.back().push_back(objects[i]);
        group_bytes += size;
    }
    return groups;
}

/// The file name of part `index` (0-based) of a bundle's own archive: the first part keeps `first_name`
/// (`<name>.lib` or `lib<name>.a`), part 1 is `<name>_2.lib` / `lib<name>_2.a`, and so on, so that an archive that
/// is not split is named as it always was and a GNU part is still `-l<name>_2`.
inline std::string archive_part_name(const std::string& first_name, std::size_t index) {
    if (index == 0) return first_name;
    const std::size_t dot = first_name.rfind('.');
    const std::string stem = dot == std::string::npos ? first_name : first_name.substr(0, dot);
    const std::string extension = dot == std::string::npos ? std::string() : first_name.substr(dot);
    return stem + "_" + std::to_string(index + 1) + extension;
}

/// The object-byte limit of one part of a bundle's own archive: `override_value` when it is a positive decimal
/// number (`NATPY_ARCHIVE_SPLIT_BYTES`, test-only, applies to every archiver), otherwise
/// kMsvcArchiveMaxObjectBytes for `lib.exe` and no limit (0) for `ar`/`llvm-ar`, whose archives have 64-bit offsets.
inline std::uintmax_t archive_split_limit(bool msvc, const char* override_value) {
    if (override_value != nullptr && *override_value != '\0') {
        char* end = nullptr;
        const unsigned long long value = std::strtoull(override_value, &end, 10);
        if (end != nullptr && *end == '\0' && value > 0 && override_value[0] != '-') {
            return static_cast<std::uintmax_t>(value);
        }
    }
    return msvc ? kMsvcArchiveMaxObjectBytes : 0;
}

}  // namespace natpy::driver
