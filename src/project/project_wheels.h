// project_wheels.h -- the contents of the two wheels project mode writes (wheel-distribution.md §3): the payload wheel of
// a built library variant (or of a `wheel-group`) and the metadata-only umbrella wheel. Nothing is written here:
// package::write_wheel does that.
#pragma once

#include <filesystem>
#include <string>
#include <vector>

#include "../package/wheel.h"
#include "pyproject.h"

namespace natpy::project {

/// The payload wheel of `variant` holding `bundles`, whose flavors `flavors` names. Its metadata names the payload
/// distribution and carries the license, and it has no dependencies (the umbrella's extra pulls it in). `error` is set
/// when a bundle cannot be read.
package::WheelSpec payload_wheel(const ProjectFile& model, const ResolvedVariant& variant, const std::string& flavors,
                                 const std::vector<std::filesystem::path>& bundles, const std::string& compiler_version,
                                 std::string& error);

/// The umbrella wheel of the library whose variants are `libraries`, at least one: its dependencies, one extra per
/// target and one per flavor of the published ones, the marker, the recipes, and the project's `docs` and `assets`.
/// `readme` is the text of the readme.
package::WheelSpec umbrella_wheel(const ProjectFile& model, const std::vector<ResolvedVariant>& libraries,
                                  const std::string& compiler_version, const std::string& readme);

}  // namespace natpy::project
