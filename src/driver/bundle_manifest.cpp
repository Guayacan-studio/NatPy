// bundle_manifest.cpp -- see bundle_manifest.h.
#include "bundle_manifest.h"

#include <fstream>
#include <sstream>

#include "json_member.h"
#include "long_path.h"

namespace natpy::driver {

namespace json = natpy::frontend::json;

namespace {

std::string quoted(const std::string& text) { return json::json_quote(text); }

std::string quoted_list(const std::vector<std::string>& items) {
    std::string text;
    for (const std::string& item : items) text += (text.empty() ? "" : ", ") + quoted(item);
    return "[" + text + "]";
}

// 2 unless a slot carries a compile export (3) or the bundle is a shared library, whose slots also list `runtime` and
// `debug` files (4).
int schema_version(const BundleManifest& manifest) {
    if (manifest.compat.shared) return 4;
    for (const BundleSlot& slot : manifest.slots) {
        if (slot.exports.has_compile_exports()) return 3;
    }
    return 2;
}

std::string slot_text(const BundleSlot& slot) {
    std::string text = "{\"platform\": " + quoted(slot.platform) + ", \"backend\": " + quoted(slot.backend) +
                       ", \"link\": " + quoted_list(slot.link);
    const std::pair<const char*, const std::vector<std::string>*> optional[] = {
        {"runtime", &slot.runtime},          {"debug", &slot.debug},
        {"ldflags", &slot.exports.ldflags},  {"ccflags", &slot.exports.ccflags},
        {"defines", &slot.exports.defines},  {"include_dirs", &slot.exports.include_dirs}};
    for (const auto& [key, items] : optional) {
        if (!items->empty()) text += std::string(", \"") + key + "\": " + quoted_list(*items);
    }
    return text + "}";
}

std::string dependency_text(const BundleDependency& dependency) {
    std::string text = "{\"name\": " + quoted(dependency.name) + ", \"version\": " + quoted(dependency.version);
    if (!dependency.headers.empty()) text += ", \"headers\": " + quoted(dependency.headers);
    return text + "}";
}

std::string module_text(const BundleModule& module) {
    return "{\"dotted_name\": " + quoted(module.dotted_name) + ", \"fp_iface\": " + quoted(module.fp_iface) + "}";
}

// A JSON array with one item per line.
template <typename Item, typename Render>
std::string item_lines(const std::vector<Item>& items, Render render) {
    std::string text;
    for (const Item& item : items) text += (text.empty() ? "\n    " : ",\n    ") + render(item);
    return "[" + text + "\n  ]";
}

}  // namespace

std::optional<json::JsonValue> read_manifest_document(const std::filesystem::path& bundle_dir, std::string& why) {
    std::ifstream in(extended_path(bundle_dir / kBundleManifestFile), std::ios::binary);
    if (!in) {
        why = std::string("missing ") + kBundleManifestFile;
        return std::nullopt;
    }
    std::ostringstream text;
    text << in.rdbuf();
    try {
        json::JsonValue document = json::parse(text.str());
        if (document.type() == json::JsonType::Object) return document;
        why = std::string(kBundleManifestFile) + " is not a JSON object";
    } catch (const json::JsonParseError& e) {
        why = std::string("malformed ") + kBundleManifestFile + ": " + e.what();
    }
    return std::nullopt;
}

BundleManifest manifest_from_json(const json::JsonValue& document) {
    BundleManifest manifest;
    manifest.name = string_member(document, "name");
    manifest.version = string_member(document, "version");
    manifest.flavor = string_member(document, "flavor");
    manifest.headers_fingerprint = string_member(document, "headers_fingerprint");
    manifest.distribution = string_member(document, "distribution");
    for (const json::JsonValue& entry : member(document, "dependencies").as_array()) {
        manifest.dependencies.push_back(
            {string_member(entry, "name"), string_member(entry, "version"), string_member(entry, "headers")});
    }
    manifest.compiler_version = string_member(document, "natpy_compiler_version");
    manifest.abi_epoch = member(document, "abi_epoch").as_int();
    manifest.embeds_source = member(document, "embeds_source").as_bool();
    manifest.compat = compat_from_json(member(document, "compat"));
    manifest.traits = traits_from_json(member(document, "traits"));
    for (const json::JsonValue& entry : member(document, "modules").as_array()) {
        manifest.modules.push_back({string_member(entry, "dotted_name"), string_member(entry, "fp_iface")});
    }
    for (const json::JsonValue& entry : member(document, "targets").as_array()) {
        BundleSlot slot;
        slot.platform = string_member(entry, "platform");
        slot.backend = string_member(entry, "backend");
        slot.link = string_list(entry, "link");
        slot.runtime = string_list(entry, "runtime");
        slot.debug = string_list(entry, "debug");
        slot.exports.ldflags = string_list(entry, "ldflags");
        slot.exports.ccflags = string_list(entry, "ccflags");
        slot.exports.defines = string_list(entry, "defines");
        slot.exports.include_dirs = string_list(entry, "include_dirs");
        manifest.slots.push_back(std::move(slot));
    }
    return manifest;
}

std::optional<BundleManifest> read_bundle_manifest(const std::filesystem::path& bundle_dir, std::string& why) {
    const std::optional<json::JsonValue> document = read_manifest_document(bundle_dir, why);
    if (!document.has_value()) return std::nullopt;
    const std::int64_t schema = member(*document, "schema_version").as_int();
    BundleManifest manifest = manifest_from_json(*document);
    if (schema > kManifestSchemaMax) {
        why = "the manifest has schema_version " + std::to_string(schema) +
              ", written by a newer natpy (this compiler reads up to " + std::to_string(kManifestSchemaMax) +
              "); use a natpy at least as new as the one that built it (library-bundles.md §6)";
    } else if (manifest.name.empty()) {
        why = std::string(kBundleManifestFile) + " names no library";
    } else if (member(*document, "modules").type() != json::JsonType::Array) {
        why = std::string(kBundleManifestFile) + " has no 'modules' array";
    } else {
        return manifest;
    }
    return std::nullopt;
}

std::string manifest_text(const BundleManifest& manifest) {
    std::string text = "{\n  \"schema_version\": " + std::to_string(schema_version(manifest)) +
                       ",\n  \"name\": " + quoted(manifest.name) + ",\n  \"version\": " + quoted(manifest.version) +
                       ",\n  \"flavor\": " + quoted(manifest.flavor) + ",\n";
    if (!manifest.headers_fingerprint.empty()) {
        text += "  \"headers_fingerprint\": " + quoted(manifest.headers_fingerprint) + ",\n";
    }
    if (!manifest.distribution.empty()) text += "  \"distribution\": " + quoted(manifest.distribution) + ",\n";
    if (!manifest.dependencies.empty()) {
        text += "  \"dependencies\": " + item_lines(manifest.dependencies, dependency_text) + ",\n";
    }
    return text + "  \"natpy_compiler_version\": " + quoted(manifest.compiler_version) +
           ",\n  \"abi_epoch\": " + std::to_string(manifest.abi_epoch) +
           ",\n  \"embeds_source\": " + (manifest.embeds_source ? "true" : "false") +
           ",\n  \"compat\": " + compat_to_json(manifest.compat) +
           ",\n  \"traits\": " + traits_to_json(manifest.traits) +
           ",\n  \"modules\": " + item_lines(manifest.modules, module_text) +
           ",\n  \"targets\": " + item_lines(manifest.slots, slot_text) + "\n}\n";
}

}  // namespace natpy::driver
