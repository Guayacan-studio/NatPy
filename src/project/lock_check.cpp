// lock_check.cpp -- see lock_check.h.

#include "lock_check.h"

#include <algorithm>
#include <cstdint>
#include <map>
#include <optional>
#include <utility>
#include <vector>

#include "../package/pep.h"

// toml++ is only used to read; see pyproject.cpp for why its assertions are neutralized and the header is included
// with NDEBUG undefined.
#define TOML_ENABLE_FORMATTERS 0
#pragma push_macro("NDEBUG")
#undef NDEBUG
#define TOML_ASSERT(expr) static_cast<void>(0)
#if defined(__clang__)
#if __has_warning("-Wdeprecated-literal-operator")
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-literal-operator"
#define NATPY_TOML_RESTORE_DIAGNOSTICS
#endif
#endif
#include <toml++/toml.hpp>
#ifdef NATPY_TOML_RESTORE_DIAGNOSTICS
#pragma clang diagnostic pop
#undef NATPY_TOML_RESTORE_DIAGNOSTICS
#endif
#pragma pop_macro("NDEBUG")
#include <cassert>

namespace natpy::project {

namespace {

// One `[[package]]` entry reduced to what the checks read.
struct LockedPackage {
    std::string name;      // PEP 503 normalized
    std::string version;   // as written; empty for a virtual or editable project
    int version_line = 0;  // where `version = ...` is, else where the entry starts
    const toml::table* table = nullptr;
};

int line_of(const toml::node& node) { return static_cast<int>(node.source().begin.line); }

bool is_stdlib_family(const std::string& name) {
    return name == "natpy-stdlib" || name.rfind("natpy-stdlib-", 0) == 0;
}

// The compiler's distribution. `natpy` on PyPI is an unrelated project, so that name is not NatPy's here.
constexpr std::string_view kCompilerDist = "natpy-compiler";

bool is_natpy_family(const std::string& name) { return name == kCompilerDist || is_stdlib_family(name); }

std::optional<std::string> string_of(const toml::table& table, std::string_view key) {
    if (const toml::value<std::string>* value = table.get(key) != nullptr ? table.get(key)->as_string() : nullptr) {
        return value->get();
    }
    return std::nullopt;
}

// The compiler as a reference: a release has a public version that is not the `0+...` of an unknown build.
bool is_release(const std::optional<package::Version>& version) {
    return version.has_value() && version->is_public() && version->release != std::vector<std::uint64_t>{0};
}

// `a` and `b` name the same PEP 440 version; texts that do not parse are equal only when they are the same text.
bool same_version(const std::string& a, const std::string& b) {
    const std::optional<package::Version> parsed_a = package::parse_version(a);
    const std::optional<package::Version> parsed_b = package::parse_version(b);
    if (!parsed_a.has_value() || !parsed_b.has_value()) return a == b;
    return package::compare_versions(*parsed_a, *parsed_b) == 0;
}

}  // namespace

LockReport check_lock(std::string_view toml_text, std::string_view file_label, std::string_view reference_version) {
    LockReport report;

    toml::table document;
    try {
        document = toml::parse(toml_text, std::string(file_label));
    } catch (const toml::parse_error& error) {
        const toml::source_position at = error.source().begin;
        report.parse_error_line = static_cast<int>(at.line);
        report.parse_error = std::string(error.description()) + " (line " + std::to_string(at.line) + ", column " +
                             std::to_string(at.column) + ")";
        return report;
    }

    std::vector<LockedPackage> packages;
    if (const toml::array* entries = document["package"].as_array()) {
        for (const toml::node& entry : *entries) {
            const toml::table* table = entry.as_table();
            if (table == nullptr) continue;
            const std::optional<std::string> name = string_of(*table, "name");
            if (!name.has_value()) continue;
            LockedPackage package;
            package.name = package::normalize_name(*name);
            package.table = table;
            package.version_line = line_of(*table);
            if (const toml::node* version = table->get("version")) {
                if (const toml::value<std::string>* text = version->as_string()) {
                    package.version = text->get();
                    package.version_line = line_of(*version);
                }
            }
            packages.push_back(std::move(package));
        }
    }

    // --- Tier 1: the NatPy distributions against the compiler (or, for a development compiler, against the lock's own natpy-compiler)
    const std::optional<package::Version> compiler = package::parse_version(reference_version);
    std::string reference;
    std::string reference_name;
    if (is_release(compiler)) {
        reference = std::string(reference_version);
        reference_name = "the compiler";
    } else {
        const LockedPackage* anchor = nullptr;
        for (const LockedPackage& package : packages) {
            if (package.name == kCompilerDist && !package.version.empty()) {
                anchor = &package;
                break;
            }
        }
        if (anchor == nullptr) {
            for (const LockedPackage& package : packages) {
                if (is_stdlib_family(package.name) && !package.version.empty()) {
                    anchor = &package;
                    break;
                }
            }
        }
        report.notes.push_back(
            "the compiler is a development build (" + std::string(reference_version) +
            "), so the locked NatPy distributions are compared with each other" +
            (anchor != nullptr ? " (against " + anchor->name + " " + anchor->version + ")" : std::string()));
        if (anchor != nullptr) {
            reference = anchor->version;
            reference_name = "the locked " + anchor->name;
        }
    }
    if (!reference.empty()) {
        for (const LockedPackage& package : packages) {
            if (!is_natpy_family(package.name) || package.version.empty()) continue;
            ++report.natpy_entries;
            if (same_version(package.version, reference)) continue;
            report.issues.push_back(LockIssue{package.version_line, package.name + " is " + package.version +
                                                                        " but " + reference_name + " is " + reference});
        }
    }

    // --- Tier 2: the payloads of an umbrella against the umbrella
    std::multimap<std::string, const LockedPackage*> by_name;
    for (const LockedPackage& package : packages) by_name.emplace(package.name, &package);
    for (const LockedPackage& umbrella : packages) {
        if (umbrella.version.empty()) continue;
        const toml::table* extras = umbrella.table->get("optional-dependencies") != nullptr
                                        ? umbrella.table->get("optional-dependencies")->as_table()
                                        : nullptr;
        if (extras == nullptr) continue;
        for (const auto& [extra, group] : *extras) {
            const toml::array* members = group.as_array();
            if (members == nullptr) continue;
            // `<umbrella>-<extra>-<flavor>`, or `<umbrella>-<extra>[-<group>]` for a `wheel-group`. Packages that are no
            // NatPy library use the bare `<name>-<extra>` as well; an umbrella's extra also requires the stdlib.
            const bool umbrella_extra = std::any_of(members->begin(), members->end(), [](const toml::node& member) {
                const toml::table* dependency = member.as_table();
                const std::optional<std::string> name =
                    dependency != nullptr ? string_of(*dependency, "name") : std::nullopt;
                return name.has_value() && package::normalize_name(*name) == "natpy-stdlib";
            });
            const std::string payload_base = umbrella.name + "-" + package::normalize_extra(extra.str());
            for (const toml::node& member : *members) {
                const toml::table* dependency = member.as_table();
                if (dependency == nullptr) continue;
                const std::optional<std::string> raw_name = string_of(*dependency, "name");
                if (!raw_name.has_value()) continue;
                const std::string name = package::normalize_name(*raw_name);
                // The NatPy distributions are tier 1's.
                const bool payload = name.rfind(payload_base + "-", 0) == 0 || (umbrella_extra && name == payload_base);
                if (!payload || is_natpy_family(name)) continue;
                // An entry that names its version is that version; otherwise some locked entry of the name must
                // be the umbrella's (a package locked once per fork has several).
                if (const std::optional<std::string> pinned = string_of(*dependency, "version")) {
                    if (!same_version(*pinned, umbrella.version)) {
                        report.issues.push_back(LockIssue{line_of(member), name + " is " + *pinned + " but its umbrella " +
                                                                               umbrella.name + " is " + umbrella.version});
                    }
                    continue;
                }
                const auto range = by_name.equal_range(name);
                if (range.first == range.second) continue;
                bool agrees = false;
                for (auto it = range.first; it != range.second; ++it) {
                    agrees = agrees || same_version(it->second->version, umbrella.version);
                }
                if (agrees) continue;
                for (auto it = range.first; it != range.second; ++it) {
                    report.issues.push_back(LockIssue{it->second->version_line,
                                                      name + " is " + it->second->version + " but its umbrella " +
                                                          umbrella.name + " is " + umbrella.version});
                }
            }
        }
    }

    // File order, one report per distinct finding (a payload named by two extras of an umbrella is one problem).
    std::stable_sort(report.issues.begin(), report.issues.end(),
                     [](const LockIssue& a, const LockIssue& b) { return a.line < b.line; });
    report.issues.erase(std::unique(report.issues.begin(), report.issues.end()), report.issues.end());
    return report;
}

}  // namespace natpy::project
