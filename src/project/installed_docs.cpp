// installed_docs.cpp -- see installed_docs.h and docs/04-compiler-internals/wheel-distribution.md §7.1.

#include "installed_docs.h"

#include <algorithm>
#include <filesystem>
#include <iostream>
#include <map>
#include <set>
#include <system_error>
#include <utility>

#include "../cli/terminal.h"
#include "../diagnostics/diagnostic.h"
#include "../frontend/json.h"
#include "files.h"
#include "pyproject.h"
#include "umbrella_marker.h"

namespace natpy::project {

namespace fs = std::filesystem;
namespace json = natpy::frontend::json;

namespace {

// The regular files below `dir`, relative and `/`-separated, sorted; symbolic links to directories are not followed.
InstalledFiles read_files(const fs::path& dir) {
    InstalledFiles out;
    if (!dir_exists(dir)) return out;
    out.dir = utf8(dir);
    const fs::path base = driver::extended_path(dir);
    std::error_code ec;   // a subdirectory that cannot be read ends the listing
    for (fs::recursive_directory_iterator it(base, ec), end; it != end; it.increment(ec)) {
        if (file_exists(it->path())) out.files.push_back(utf8(it->path().lexically_relative(base).generic_u8string()));
    }
    std::sort(out.files.begin(), out.files.end());
    return out;
}

// The umbrella markers of `<venv>/lib/natpy/dists/`, by distribution. A damaged one only costs its version and grouping:
// its directories are still listed on their own.
std::map<std::string, UmbrellaMarker> read_markers(const fs::path& dists) {
    std::map<std::string, UmbrellaMarker> markers;
    std::error_code ec;
    for (const fs::directory_entry& entry : fs::directory_iterator(driver::extended_path(dists), ec)) {
        std::string ignored;
        std::optional<UmbrellaMarker> marker = read_marker(dists / entry.path().filename(), ignored);
        if (marker.has_value() && !marker->dist.empty()) markers[marker->dist] = std::move(*marker);
    }
    return markers;
}

bool has_files(const InstalledFiles& docs, const InstalledFiles& assets) {
    return !docs.files.empty() || !assets.files.empty();
}

void json_files(std::string& out, const char* key, const InstalledFiles& files) {
    out += ",\"";
    out += key;
    out += "_dir\":" + (files.dir.empty() ? std::string("null") : json::json_quote(files.dir)) + ",\"" + key + "\":[";
    for (std::size_t i = 0; i < files.files.size(); ++i) out += (i != 0 ? "," : "") + json::json_quote(files.files[i]);
    out += "]";
}

std::string count_text(const InstalledFiles& docs, const InstalledFiles& assets) {
    std::vector<std::string> parts;
    const auto add = [&](std::size_t n, const char* one, const char* many) {
        if (n != 0) parts.push_back(std::to_string(n) + " " + (n == 1 ? one : many));
    };
    add(docs.files.size(), "doc", "docs");
    add(assets.files.size(), "asset", "assets");
    std::string out = "(";
    for (std::size_t i = 0; i < parts.size(); ++i) out += (i != 0 ? ", " : "") + parts[i];
    return out + ")";
}

void text_block(std::string& out, const std::string& title, const InstalledFiles& docs, const InstalledFiles& assets,
                const std::string& indent) {
    out += indent + title + "  " + (docs.dir.empty() ? assets.dir : docs.dir) + "  " + count_text(docs, assets) + "\n";
    for (const std::string& file : docs.files) out += indent + "  " + file + "\n";
    if (!assets.files.empty()) {
        out += indent + "  assets in " + assets.dir + ":\n";
        for (const std::string& file : assets.files) out += indent + "    " + file + "\n";
    }
}

}  // namespace

std::string find_environment(const EnvironmentQuery& query, const std::function<void(const std::string&)>& warn) {
    struct Candidate {
        fs::path path;
        std::string source;   // set for a choice the user made explicitly, so a missing one is worth a warning
    };
    std::vector<Candidate> candidates;
    if (!query.named.empty()) candidates.push_back({fs::path(query.named), query.named_source});
    const fs::path root(query.root);
    if (const std::string uv = env_text("UV_PROJECT_ENVIRONMENT"); !uv.empty()) {
        fs::path path(uv);
        if (path.is_relative()) path = root / path;
        candidates.push_back({path.lexically_normal(), std::string()});
    }
    candidates.push_back({(root / ".venv").lexically_normal(), std::string()});
    if (const std::string active = env_text("VIRTUAL_ENV"); !active.empty()) {
        candidates.push_back({fs::path(active), std::string()});
    }
    if (!query.self_exe.empty()) {
        // <venv>/Scripts/natpy.exe or <venv>/bin/natpy
        const fs::path prefix = fs::path(query.self_exe).parent_path().parent_path();
        if (file_exists(prefix / "pyvenv.cfg")) candidates.push_back({prefix, std::string()});
    }
    for (const Candidate& candidate : candidates) {
        if (dir_exists(candidate.path)) return candidate.path.string();
        if (!candidate.source.empty()) {
            warn("the virtual environment '" + utf8(candidate.path) + "' (" + candidate.source +
                 ") does not exist; looking for another");
        }
    }
    return {};
}

DocsListing list_installed_docs(const std::string& venv, const std::string& self_prefix,
                                const std::string& compiler_version) {
    DocsListing listing;
    listing.venv = venv;
    std::map<std::string, InstalledDist> by_name;
    if (!venv.empty()) {
        const fs::path natpy_dir = fs::path(venv) / "lib" / "natpy";
        std::set<std::string> names;
        for (const char* kind : {"docs", "assets"}) {
            std::error_code ec;
            for (const fs::directory_entry& entry : fs::directory_iterator(driver::extended_path(natpy_dir / kind), ec)) {
                if (dir_exists(entry.path())) names.insert(utf8(entry.path().filename()));
            }
        }
        // The payloads of each umbrella, sorted by name; what is left is an umbrella's own, or a directory no marker names.
        for (const auto& [dist, marker] : read_markers(natpy_dir / "dists")) {
            by_name[dist].version = marker.version;
            std::map<std::string, InstalledPayload> payloads;
            for (const UmbrellaMarker::Target& target : marker.targets) {
                for (std::size_t i = 0; i < std::min(target.dists.size(), target.flavors.size()); ++i) {
                    const std::string& name = target.dists[i];
                    if (names.erase(name) == 0 && payloads.count(name) == 0) continue;
                    payloads[name] = {name, target.target, target.flavors[i], read_files(natpy_dir / "docs" / name),
                                      read_files(natpy_dir / "assets" / name)};
                }
            }
            for (auto& [name, payload] : payloads) {
                if (has_files(payload.docs, payload.assets)) by_name[dist].payloads.push_back(std::move(payload));
            }
        }
        for (const std::string& name : names) {
            by_name[name].docs = read_files(natpy_dir / "docs" / name);
            by_name[name].assets = read_files(natpy_dir / "assets" / name);
        }
    }
    // natpy's own manual and spec: the environment's copy (the compiler wheel), else the install prefix's (zip, dmg).
    InstalledDist& natpy = by_name["natpy"];
    natpy.version = compiler_version;
    if (natpy.docs.files.empty() && !self_prefix.empty()) {
        natpy.docs = read_files(fs::path(self_prefix) / "lib" / "natpy" / "docs" / "natpy");
    }
    for (auto& [name, dist] : by_name) {
        if (!has_files(dist.docs, dist.assets) && dist.payloads.empty()) continue;
        dist.dist = name;
        listing.dists.insert(name == "natpy" ? listing.dists.begin() : listing.dists.end(), std::move(dist));
    }
    return listing;
}

std::string render_docs_json(const DocsListing& listing) {
    std::string out = "{\"schema_version\":1,\"venv\":" +
                      (listing.venv.empty() ? std::string("null") : json::json_quote(listing.venv)) +
                      ",\"distributions\":[";
    for (std::size_t i = 0; i < listing.dists.size(); ++i) {
        const InstalledDist& dist = listing.dists[i];
        out += (i != 0 ? "," : "") + std::string("{\"dist\":") + json::json_quote(dist.dist) + ",\"version\":" +
               (dist.version.has_value() ? json::json_quote(*dist.version) : std::string("null"));
        json_files(out, "docs", dist.docs);
        json_files(out, "assets", dist.assets);
        out += ",\"payloads\":[";
        for (std::size_t j = 0; j < dist.payloads.size(); ++j) {
            const InstalledPayload& payload = dist.payloads[j];
            out += (j != 0 ? "," : "") + std::string("{\"dist\":") + json::json_quote(payload.dist) + ",\"target\":" +
                   json::json_quote(payload.target) + ",\"flavor\":" + json::json_quote(payload.flavor);
            json_files(out, "docs", payload.docs);
            json_files(out, "assets", payload.assets);
            out += "}";
        }
        out += "]}";
    }
    return out + "]}";
}

std::string render_docs_text(const DocsListing& listing) {
    std::string out;
    for (const InstalledDist& dist : listing.dists) {
        const std::string title = dist.dist + (dist.version.has_value() ? " " + *dist.version : std::string());
        if (has_files(dist.docs, dist.assets)) {
            text_block(out, title, dist.docs, dist.assets, "");
        } else {
            out += title + "\n";
        }
        for (const InstalledPayload& payload : dist.payloads) {
            text_block(out, payload.target + " " + payload.flavor, payload.docs, payload.assets, "  ");
        }
    }
    return out;
}

int run_list_docs(const cli::ParsedArgs& args, const std::string& exe, const std::string& compiler_version) {
    const fs::path cwd = current_directory();
    EnvironmentQuery query;
    query.root = cwd.string();
    query.self_exe = exe;
    if (!args.venv.empty()) {
        query.named = (cwd / args.venv).lexically_normal().string();
        query.named_source = "--venv";
    } else {
        // A project's `venv` key and root, when one is selected or found; a project that does not load is not needed.
        std::string file = find_project_file(query.root);
        if (!args.project.empty()) {
            const fs::path given = cwd / args.project;
            file = (dir_exists(given) ? given / "pyproject.toml" : given).string();
        }
        diagnostics::DiagnosticSink ignored;
        std::string not_a_project;
        if (declares_tool_natpy(file, not_a_project)) {
            if (const std::optional<ProjectFile> project = load_project(file, ignored)) {
                query.root = project->root;
                query.named = resolve_venv_setting(*project, args, ignored).value_or("");
                query.named_source = "the 'venv' key";
            }
        }
    }
    const std::string venv =
        find_environment(query, [](const std::string& message) {
            std::cerr << cli::status_line("warning: " + message, cli::Tone::Warning, cli::terminal_style()) << "\n";
        });
    const std::string self_prefix = utf8(fs::path(exe).parent_path().parent_path());
    const DocsListing listing = list_installed_docs(venv, self_prefix, compiler_version);
    if (venv.empty() && listing.dists.empty()) {
        std::cerr << cli::status_line("no virtual environment found (--venv, the project's 'venv' key, "
                                      "UV_PROJECT_ENVIRONMENT, .venv, VIRTUAL_ENV) and natpy's own install holds no docs",
                                      cli::Tone::Error, cli::terminal_style())
                  << "\n";
        return 2;
    }
    std::cout << (args.list_docs_json ? render_docs_json(listing) + "\n" : render_docs_text(listing)) << std::flush;
    return 0;
}

}  // namespace natpy::project
