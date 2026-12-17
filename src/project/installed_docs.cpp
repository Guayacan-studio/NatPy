// installed_docs.cpp -- see installed_docs.h and docs/04-compiler-internals/wheel-distribution.md §7.1.

#include "installed_docs.h"

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <sstream>
#include <system_error>
#include <tuple>
#include <utility>

#include "../cli/terminal.h"
#include "../diagnostics/diagnostic.h"
#include "../diagnostics/render.h"
#include "../driver/long_path.h"
#include "../frontend/json.h"
#include "pyproject.h"

namespace natpy::project {

namespace fs = std::filesystem;
namespace json = natpy::frontend::json;

namespace {

std::string utf8(const fs::path& path) {
    const std::u8string text = path.u8string();
    return std::string(reinterpret_cast<const char*>(text.data()), text.size());
}

std::string env_text(const char* name) {
    const char* value = std::getenv(name);
    return value != nullptr ? std::string(value) : std::string();
}

bool dir_exists(const fs::path& path) {
    std::error_code ec;
    return fs::is_directory(driver::extended_path(path), ec);
}

bool file_exists(const fs::path& path) {
    std::error_code ec;
    return fs::is_regular_file(driver::extended_path(path), ec);
}

// The regular files below `dir`, relative and `/`-separated, sorted; symbolic links to directories are not followed.
InstalledFiles read_files(const fs::path& dir) {
    InstalledFiles out;
    if (!dir_exists(dir)) return out;
    out.dir = utf8(dir);
    const fs::path base = driver::extended_path(dir);
    std::error_code ec;
    for (fs::recursive_directory_iterator it(base, ec), end; !ec && it != end; it.increment(ec)) {
        std::error_code kind;
        if (!it->is_regular_file(kind)) continue;
        out.files.push_back(utf8(fs::path(it->path().lexically_relative(base).generic_u8string())));
    }
    std::sort(out.files.begin(), out.files.end());
    return out;
}

// The umbrella markers of `<venv>/lib/natpy/dists/`: dist -> (version, payload dist -> (target, flavor)).
struct Marker {
    std::string version;
    std::map<std::string, std::pair<std::string, std::string>> payloads;
};

std::map<std::string, Marker> read_markers(const fs::path& dists) {
    std::map<std::string, Marker> markers;
    if (!dir_exists(dists)) return markers;
    std::error_code ec;
    for (fs::directory_iterator it(driver::extended_path(dists), ec), end; !ec && it != end; it.increment(ec)) {
        const fs::path file = dists / it->path().filename();
        if (file.extension() != ".json" || !file_exists(file)) continue;
        std::ifstream in(driver::extended_path(file), std::ios::binary);
        std::ostringstream text;
        text << in.rdbuf();
        try {
            const json::JsonValue document = json::parse(text.str());
            const json::JsonValue* dist = document.find("dist");
            if (dist == nullptr || dist->type() != json::JsonType::String) continue;
            Marker& marker = markers[dist->as_string()];
            if (const json::JsonValue* version = document.find("version")) marker.version = version->as_string();
            if (const json::JsonValue* targets = document.find("targets")) {
                for (const json::JsonValue& entry : targets->as_array()) {
                    const json::JsonValue* target = entry.find("target");
                    const json::JsonValue* flavors = entry.find("flavors");
                    const json::JsonValue* payloads = entry.find("dists");
                    if (target == nullptr || flavors == nullptr || payloads == nullptr) continue;
                    const json::JsonArray& flavor_list = flavors->as_array();
                    const json::JsonArray& dist_list = payloads->as_array();
                    for (std::size_t i = 0; i < dist_list.size() && i < flavor_list.size(); ++i) {
                        marker.payloads[dist_list[i].as_string()] = {target->as_string(), flavor_list[i].as_string()};
                    }
                }
            }
        } catch (const json::JsonParseError&) {
            // A damaged marker only costs its version and grouping: its directories are still listed on their own.
        }
    }
    return markers;
}

bool has_files(const InstalledDist& dist) {
    if (!dist.docs.files.empty() || !dist.assets.files.empty()) return true;
    return std::any_of(dist.payloads.begin(), dist.payloads.end(), [](const InstalledPayload& payload) {
        return !payload.docs.files.empty() || !payload.assets.files.empty();
    });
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
        if (!prefix.empty() && file_exists(prefix / "pyvenv.cfg")) candidates.push_back({prefix, std::string()});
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
    std::map<std::string, std::string> owner;   // payload dist -> umbrella dist
    if (!venv.empty()) {
        const fs::path natpy_dir = fs::path(venv) / "lib" / "natpy";
        const std::map<std::string, Marker> markers = read_markers(natpy_dir / "dists");
        for (const auto& [dist, marker] : markers) {
            InstalledDist& entry = by_name[dist];
            entry.dist = dist;
            entry.version = marker.version;
            for (const auto& [payload, where] : marker.payloads) owner[payload] = dist;
        }
        std::map<std::string, bool> names;
        for (const char* kind : {"docs", "assets"}) {
            std::error_code ec;
            const fs::path dir = natpy_dir / kind;
            if (!dir_exists(dir)) continue;
            for (fs::directory_iterator it(driver::extended_path(dir), ec), end; !ec && it != end; it.increment(ec)) {
                std::error_code kind_ec;
                if (it->is_directory(kind_ec)) names[utf8(it->path().filename())] = true;
            }
        }
        for (const auto& [name, unused] : names) {
            const InstalledFiles docs = read_files(natpy_dir / "docs" / name);
            const InstalledFiles assets = read_files(natpy_dir / "assets" / name);
            if (const auto found = owner.find(name); found != owner.end()) {
                InstalledPayload payload;
                payload.dist = name;
                std::tie(payload.target, payload.flavor) = markers.at(found->second).payloads.at(name);
                payload.docs = docs;
                payload.assets = assets;
                by_name[found->second].payloads.push_back(std::move(payload));
                continue;
            }
            InstalledDist& entry = by_name[name];
            entry.dist = name;
            entry.docs = docs;
            entry.assets = assets;
        }
    }
    // natpy's own manual and spec: the environment's copy (the compiler wheel), else the install prefix's (zip, dmg).
    InstalledDist& natpy = by_name["natpy"];
    natpy.dist = "natpy";
    natpy.version = compiler_version;
    if (natpy.docs.files.empty() && !self_prefix.empty()) {
        natpy.docs = read_files(fs::path(self_prefix) / "lib" / "natpy" / "docs" / "natpy");
    }
    if (has_files(natpy)) listing.dists.push_back(natpy);
    for (auto& [name, dist] : by_name) {
        if (name == "natpy" || !has_files(dist)) continue;
        std::sort(dist.payloads.begin(), dist.payloads.end(),
                  [](const InstalledPayload& a, const InstalledPayload& b) { return a.dist < b.dist; });
        listing.dists.push_back(std::move(dist));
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
        const bool own = !dist.docs.files.empty() || !dist.assets.files.empty();
        const std::string title = dist.dist + (dist.version.has_value() ? " " + *dist.version : std::string());
        if (own) {
            text_block(out, title, dist.docs, dist.assets, "");
        } else {
            out += title + "\n";
        }
        for (const InstalledPayload& payload : dist.payloads) {
            if (payload.docs.files.empty() && payload.assets.files.empty()) continue;
            text_block(out, payload.target + " " + payload.flavor, payload.docs, payload.assets, "  ");
        }
    }
    return out;
}

int run_list_docs(const cli::ParsedArgs& args, const std::string& exe, const std::string& compiler_version) {
    const auto usage = [](const std::string& message) {
        std::cerr << cli::status_line(message, cli::Tone::Error, cli::terminal_style()) << "\n";
        return 2;
    };
    std::string clash;
    if (args.list_docs && args.list_docs_json) {
        clash = "each other";
    } else if (!args.inputs.empty()) {
        clash = "an input (" + args.inputs.front() + ")";
    } else if (args.given.count("variant") != 0) {
        clash = "--variant";
    } else if (args.list_variants) {
        clash = "--list-variants";
    } else if (args.check_lock) {
        clash = "--check-lock";
    } else if (args.bundle_merge) {
        clash = "--bundle-merge";
    } else if (args.check) {
        clash = "--check";
    } else if (args.clean) {
        clash = "--clean";
    } else if (args.given.count("emit") != 0) {
        clash = "--emit or -c";
    }
    const char* flag = args.list_docs_json && !args.list_docs ? "--list-docs-json" : "--list-docs";
    if (!clash.empty()) return usage(std::string(flag) + " cannot be combined with " + clash);

    std::error_code ec;
    const fs::path cwd = fs::current_path(ec);
    EnvironmentQuery query;
    query.root = ec ? std::string(".") : cwd.string();
    query.self_exe = exe;
    if (args.given.count("venv") != 0) {
        fs::path named(args.venv);
        if (named.is_relative()) named = cwd / named;
        query.named = named.lexically_normal().string();
        query.named_source = "--venv";
    } else {
        // A project's `venv` key and root, when one is selected or found; a project that does not load is not needed.
        std::string file;
        if (args.given.count("project") != 0) {
            fs::path given(args.project);
            if (given.is_relative()) given = cwd / given;
            file = dir_exists(given) ? (given / "pyproject.toml").string() : given.string();
        } else {
            file = find_project_file(query.root);
        }
        if (!file.empty() && declares_tool_natpy(file)) {
            diagnostics::DiagnosticSink ignored;
            if (const std::optional<ProjectFile> project = load_project(file, ignored)) {
                query.root = project->root;
                if (const std::optional<std::string> named = resolve_venv_setting(*project, args, ignored)) {
                    query.named = *named;
                    query.named_source = "the 'venv' key";
                }
            }
        }
    }
    const std::string venv =
        find_environment(query, [](const std::string& message) {
            std::cerr << cli::status_line("warning: " + message, cli::Tone::Warning, cli::terminal_style()) << "\n";
        });
    const std::string self_prefix = exe.empty() ? std::string() : utf8(fs::path(exe).parent_path().parent_path());
    const DocsListing listing = list_installed_docs(venv, self_prefix, compiler_version);
    if (venv.empty() && listing.dists.empty()) {
        return usage("no virtual environment found (--venv, the project's 'venv' key, UV_PROJECT_ENVIRONMENT, .venv, "
                     "VIRTUAL_ENV) and natpy's own install holds no docs");
    }
    std::cout << (args.list_docs_json ? render_docs_json(listing) + "\n" : render_docs_text(listing)) << std::flush;
    return 0;
}

}  // namespace natpy::project
