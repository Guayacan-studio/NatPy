// umbrella_marker.h -- the marker an umbrella wheel installs (`<venv>/lib/natpy/dists/<dist>.json`, written by project
// mode's --emit umbrella-wheel): which NatPy library a distribution is, for which targets it has payloads, and which
// recipes it publishes (wheel-distribution.md §3).
#pragma once

#include <filesystem>
#include <optional>
#include <string>
#include <vector>

namespace natpy::project {

struct UmbrellaMarker {
    /// One published target: `dists[i]` is the payload distribution that holds `flavors[i]`.
    struct Target {
        std::string target;   // the raw label
        std::string extra;    // the umbrella extra that selects it
        std::vector<std::string> flavors, dists;
    };
    std::string dist, version, lib_name, natpy_version;
    std::vector<Target> targets;
    std::vector<std::string> recipes;

    /// The payloads for `target`; nullptr when the library publishes none.
    const Target* find_target(const std::string& target) const;
};

std::string render_marker(const UmbrellaMarker& marker);

/// Reads a marker; a member that is missing is left empty. nullopt, with `error` set, when the file cannot be read or is
/// not JSON.
std::optional<UmbrellaMarker> read_marker(const std::filesystem::path& file, std::string& error);

/// `["a","b"]`.
std::string json_array(const std::vector<std::string>& items);

}  // namespace natpy::project
