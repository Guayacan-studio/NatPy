// umbrella_marker.cpp -- see umbrella_marker.h.

#include "umbrella_marker.h"

#include "../driver/json_member.h"
#include "../frontend/json.h"
#include "files.h"

namespace natpy::project {

namespace json = natpy::frontend::json;

const UmbrellaMarker::Target* UmbrellaMarker::find_target(const std::string& target) const {
    for (const Target& entry : targets) {
        if (entry.target == target) return &entry;
    }
    return nullptr;
}

std::string json_array(const std::vector<std::string>& items) {
    std::string out;
    for (const std::string& item : items) out += (out.empty() ? "[" : ",") + json::json_quote(item);
    return out.empty() ? "[]" : out + "]";
}

std::string render_marker(const UmbrellaMarker& marker) {
    std::string out = "{\"schema_version\":1,\"dist\":" + json::json_quote(marker.dist) + ",\"version\":" +
                      json::json_quote(marker.version) + ",\"lib_name\":" + json::json_quote(marker.lib_name) +
                      ",\"natpy_version\":" + json::json_quote(marker.natpy_version) + ",\"targets\":[";
    for (std::size_t i = 0; i < marker.targets.size(); ++i) {
        const UmbrellaMarker::Target& target = marker.targets[i];
        out += std::string(i != 0 ? "," : "") + "{\"target\":" + json::json_quote(target.target) + ",\"extra\":" +
               json::json_quote(target.extra) + ",\"flavors\":" + json_array(target.flavors) + ",\"dists\":" +
               json_array(target.dists) + "}";
    }
    return out + "],\"recipes\":" + json_array(marker.recipes) + "}\n";
}

std::optional<UmbrellaMarker> read_marker(const std::filesystem::path& file, std::string& error) {
    const std::optional<std::string> text = read_file(file);
    if (!text.has_value()) {
        error = "cannot read '" + utf8(file) + "'";
        return std::nullopt;
    }
    json::JsonValue document;
    try {
        document = json::parse(*text);
    } catch (const json::JsonParseError& failure) {
        error = "'" + utf8(file) + "' is not a valid marker: " + failure.what();
        return std::nullopt;
    }
    UmbrellaMarker marker;
    marker.dist = driver::string_member(document, "dist");
    marker.version = driver::string_member(document, "version");
    marker.lib_name = driver::string_member(document, "lib_name");
    marker.natpy_version = driver::string_member(document, "natpy_version");
    marker.recipes = driver::string_list(document, "recipes");
    for (const json::JsonValue& entry : driver::member(document, "targets").as_array()) {
        marker.targets.push_back({driver::string_member(entry, "target"), driver::string_member(entry, "extra"),
                                  driver::string_list(entry, "flavors"), driver::string_list(entry, "dists")});
    }
    return marker;
}

}  // namespace natpy::project
