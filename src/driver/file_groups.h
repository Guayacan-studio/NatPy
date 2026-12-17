// file_groups.h -- the pure decisions behind file groups (docs/04-compiler-internals/project-config.md, "File
// groups"): which source files a group selects, and what a selected file is compiled with. Header-only for the same
// reason native_build.h is: the driver is the only caller and tests/unit/bundle_search_test.cpp checks it without
// linking the driver.
#pragma once

#include <algorithm>
#include <cctype>
#include <filesystem>
#include <optional>
#include <set>
#include <string>
#include <vector>

#include "../cli/config.h"
#include "glob.h"
#include "native_build.h"

namespace natpy::driver {

/// The identity of a source file for group matching: absolute, lexically normalized, `/`-separated, and lower-cased
/// where the filesystem is case-insensitive in practice (Windows, and macOS's default volume), so a glob and a
/// discovered module path that spell one file differently still meet.
inline std::string file_group_key(const std::filesystem::path& path) {
    std::error_code ec;
    std::filesystem::path absolute = std::filesystem::absolute(path, ec);
    std::string key = glob_normalized(ec ? path : absolute).generic_string();
#if defined(_WIN32) || defined(__APPLE__)
    for (char& c : key) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
#endif
    return key;
}

/// The files each group selects, as `file_group_key`s: `members[i]` belongs to `groups[i]`.
struct FileGroupMembers {
    std::vector<std::set<std::string>> members;
    std::string error;  // empty when every group is usable
};

/// Expands the globs of `groups` (relative ones against `base`). A glob must select at least one of `sources` (the
/// keys of the files the build compiles: the emitted modules' `.py` files and the extra native sources), so a typo or
/// a pattern aimed at a file the build does not use is reported instead of silently doing nothing. A group that sets
/// `lto = true` needs an LTO build (`build_flto`).
inline FileGroupMembers expand_file_groups(const std::vector<cli::FileGroup>& groups, const std::filesystem::path& base,
                                           const std::set<std::string>& sources, bool build_flto) {
    FileGroupMembers result;
    result.members.resize(groups.size());
    for (std::size_t i = 0; i < groups.size(); ++i) {
        const cli::FileGroup& group = groups[i];
        if (group.lto.value_or(false) && !build_flto) {
            result.error = "file group '" + (group.globs.empty() ? std::string() : group.globs.front()) +
                           "' sets --group-lto, but the build is not compiled with -flto: the group's objects would be "
                           "bitcode in a build that is not LTO";
            return result;
        }
        for (const std::string& glob : group.globs) {
            bool selects_source = false;
            for (const std::filesystem::path& match : expand_glob(base, glob)) {
                std::string key = file_group_key(match);
                if (sources.count(key) != 0) {
                    selects_source = true;
                    result.members[i].insert(std::move(key));
                }
            }
            if (!selects_source) {
                result.error = "file group glob '" + glob + "' matches no source file of this build (a module's .py "
                               "file or an extra native source)";
                return result;
            }
        }
    }
    return result;
}

/// What one translation unit is compiled with once the groups that select it are applied.
struct TuSettings {
    bool grouped = false;          // some group selects the file; it then compiles without the precompiled header
    std::string optimize;
    bool flto = false;
    CompileFlags flags;            // per language, without any precompiled-header flag
};

/// The settings of the file whose `file_group_key` is `key`. Groups apply in order, so a later group wins per
/// setting: `--group-optimize` and `--group-lto` replace, `--group-flag`s accumulate after the build's own flags,
/// and `--group-replace-flags` drops the build's --ccflags/--cxxflags/--cflags/--objcflags first (the -D defines, the
/// memory model's flags, the sanitizer flag and the compile settings the linked bundles export (`exports`) stay: the
/// emitted code, the runtime and the libraries' headers need them). `grouped` is false
/// when no group selects the file, and then everything is the build's own.
inline TuSettings tu_settings(const cli::Config& config, const std::vector<std::string>& memory_model_cxxflags,
                              const CompileFlags& build_flags, const std::vector<cli::FileGroup>& groups,
                              const FileGroupMembers& selected, const std::string& key,
                              const ExportedCompileSettings& exports = {}) {
    TuSettings settings;
    settings.optimize = config.optimize;
    settings.flto = config.flto;
    settings.flags = build_flags;

    cli::Config effective = config;
    std::vector<std::string> appended;
    for (std::size_t i = 0; i < groups.size(); ++i) {
        if (selected.members[i].count(key) == 0) continue;
        const cli::FileGroup& group = groups[i];
        settings.grouped = true;
        if (!group.optimize.empty()) settings.optimize = group.optimize;
        if (group.lto.has_value()) settings.flto = *group.lto;
        if (group.replace_flags) {
            effective.ccflags.clear();
            effective.cflags.clear();
            effective.objcflags.clear();
            effective.cxxflags = sanitizer_compile_flags(config);
            appended.clear();  // the flags of an earlier group went with what was replaced
        }
        appended.insert(appended.end(), group.flags.begin(), group.flags.end());
    }
    if (!settings.grouped) return settings;

    settings.flags = compose_compile_flags(effective, memory_model_cxxflags, exports);
    for (std::vector<std::string>* list :
         {&settings.flags.cxx, &settings.flags.c, &settings.flags.objc, &settings.flags.objcxx}) {
        append_flags(*list, appended);
    }
    return settings;
}

}  // namespace natpy::driver
