// project_wheels.cpp -- see project_wheels.h.

#include "project_wheels.h"

#include <algorithm>
#include <map>
#include <set>
#include <system_error>
#include <utility>

#include "../driver/long_path.h"
#include "../package/pep.h"
#include "files.h"
#include "recipe_file.h"
#include "umbrella_marker.h"

namespace natpy::project {

namespace fs = std::filesystem;

namespace {

using package::Requirement;

package::WheelSpec new_wheel(const ProjectFile& model, const std::string& dist, const std::string& version,
                             const std::string& compiler_version) {
    package::WheelSpec spec;
    spec.generator = "natpy " + compiler_version;
    spec.metadata.name = dist;
    spec.metadata.version = version;
    spec.metadata.summary = model.project.description;
    spec.metadata.license_expression = model.project.license_expression;
    spec.metadata.license = model.project.license_text;
    spec.metadata.license_files = model.project.license_files;
    return spec;
}

void add_file(package::WheelSpec& spec, std::string archive_path, const fs::path& source) {
    spec.files.push_back({std::move(archive_path), source, std::nullopt});
}

// The files every wheel ends with: `docs` and `assets` under <name>.data/data/lib/natpy/{docs,assets}/<dist>/
// (wheel-distribution.md §3; the wheel's own distribution, so no two installed wheels share a file) and the license
// files of the project.
void add_project_files(package::WheelSpec& spec, const ProjectFile& model, const AssetFiles& files) {
    const std::string prefix = package::data_dirname(spec) + "/data/lib/natpy/";
    for (const AssetFile& file : files.docs) add_file(spec, prefix + "docs/" + spec.metadata.name + "/" + file.dest, file.source);
    for (const AssetFile& file : files.assets) add_file(spec, prefix + "assets/" + spec.metadata.name + "/" + file.dest, file.source);
    for (const std::string& relative : model.project.license_files) {
        add_file(spec, package::dist_info_dirname(spec) + "/licenses/" + relative, fs::path(model.root) / fs::path(relative));
    }
}

Requirement pinned(const std::string& name, const std::string& version, std::vector<std::string> extras = {}) {
    Requirement requirement;
    requirement.name = name;
    requirement.extras = std::move(extras);
    requirement.specifier = "==" + version;
    return requirement;
}

bool uses_stdlib(const ResolvedVariant& variant) { return !variant.child.no_stdlib; }

}  // namespace

package::WheelSpec payload_wheel(const ProjectFile& model, const ResolvedVariant& variant, const std::string& flavors,
                                 const std::vector<fs::path>& bundles, const std::string& compiler_version,
                                 std::string& error) {
    package::WheelSpec spec = new_wheel(model, variant.payload_dist, variant.version, compiler_version);
    if (spec.metadata.summary.empty()) {
        spec.metadata.summary = "NatPy bundle of " + variant.dist + " for " + variant.target + " (" + flavors + ")";
    }
    for (const fs::path& bundle : bundles) {
        const std::string prefix = package::data_dirname(spec) + "/data/lib/natpy/bundles/" + variant.target + "/" +
                                   utf8(bundle.filename()) + "/";
        // The walk goes through the extended-length spelling (an installed bundle is deep); every file is handed on by
        // its plain path, because the packaging code extends the paths it opens itself.
        const fs::path base = driver::extended_path(bundle);
        const std::size_t before = spec.files.size();
        std::error_code ec;
        for (fs::recursive_directory_iterator it(base, ec), end; it != end; it.increment(ec)) {
            if (!file_exists(it->path())) continue;
            const fs::path relative = it->path().lexically_relative(base);
            add_file(spec, prefix + utf8(relative.generic_u8string()), bundle / relative);
        }
        if (ec) error = "cannot read the bundle " + utf8(bundle) + ": " + ec.message();
        else if (spec.files.size() == before) error = "the bundle " + utf8(bundle) + " holds no files";
    }
    add_project_files(spec, model, variant.files);
    return spec;
}

package::WheelSpec umbrella_wheel(const ProjectFile& model, const std::vector<ResolvedVariant>& libraries,
                                  const std::string& compiler_version, const std::string& readme) {
    const ProjectMetadata& meta = model.project;
    const ResolvedVariant& first = libraries.front();
    package::WheelSpec spec = new_wheel(model, first.dist, first.version, compiler_version);
    package::CoreMetadata& metadata = spec.metadata;
    metadata.keywords = meta.keywords;
    metadata.authors = meta.authors;
    metadata.maintainers = meta.maintainers;
    metadata.classifiers = meta.classifiers;
    metadata.project_urls = meta.urls;
    metadata.description = readme;
    metadata.description_content_type = meta.readme_content_type;

    std::map<std::string, std::vector<const ResolvedVariant*>> by_extra;
    for (const ResolvedVariant& variant : libraries) {
        if (variant.publish) by_extra[variant.extra].push_back(&variant);
    }

    // Unconditional: the project's own dependencies as written, and the stdlib at natpy's version unless every variant
    // that ships (every variant, when none does) builds without it.
    std::vector<Requirement> dependencies;
    for (const Text& text : meta.dependencies) dependencies.push_back(requirement_of(text));
    metadata.requires_dist = dependencies;
    if (std::any_of(libraries.begin(), libraries.end(), [&](const ResolvedVariant& variant) {
            return uses_stdlib(variant) && (variant.publish || by_extra.empty());
        })) {
        metadata.requires_dist.push_back(pinned("natpy-stdlib", compiler_version));
    }

    std::set<std::string> plain;
    for (const Text& entry : model.plain_dependencies.value.value_or(std::vector<Text>())) {
        plain.insert(package::normalize_name(entry.value));
    }
    // An extra of the umbrella: the payloads, the stdlib's extra and every NatPy dependency's extra of the same name.
    const auto extra_group = [&](const std::string& extra, const std::vector<const ResolvedVariant*>& variants) {
        package::CoreMetadata::ExtraGroup group;
        group.extra = extra;
        std::set<std::string> payloads;   // the variants of a wheel group share one
        bool with_stdlib = false;
        for (const ResolvedVariant* variant : variants) {
            with_stdlib |= uses_stdlib(*variant);
            if (payloads.insert(variant->payload_dist).second) {
                group.requires_dist.push_back(pinned(variant->payload_dist, variant->version));
            }
        }
        if (with_stdlib) group.requires_dist.push_back(pinned("natpy-stdlib", compiler_version, {extra}));
        for (const Requirement& dependency : dependencies) {
            if (plain.count(package::normalize_name(dependency.name)) == 0) {
                group.requires_dist.push_back(package::add_extra(dependency, extra));
            }
        }
        return group;
    };
    // One extra per target, with what the project itself lists under that extra; then one per variant,
    // `<extra>-<flavor>`, that selects a single flavor (a dependency must publish that flavor for that target; the
    // project's own optional-dependencies are not merged into it). The marker tells a build in an environment that this
    // library is a NatPy library, for which targets, and which recipes it publishes (the recipe file holds them).
    UmbrellaMarker marker{first.dist, first.version, first.lib_name, compiler_version, {}, {}};
    for (auto& [extra, variants] : by_extra) {
        std::sort(variants.begin(), variants.end(), [](const auto* a, const auto* b) { return a->flavor < b->flavor; });
        UmbrellaMarker::Target target{variants.front()->target, extra, {}, {}};
        metadata.extras.push_back(extra_group(extra, variants));
        for (const ResolvedVariant* variant : variants) {
            target.flavors.push_back(variant->flavor);
            target.dists.push_back(variant->payload_dist);
            metadata.extras.push_back(extra_group(variant->flavor_extra, {variant}));
        }
        marker.targets.push_back(std::move(target));
    }
    for (const OptionalDependencyGroup& own : meta.optional_dependencies) {
        const std::string extra = package::normalize_extra(own.extra);
        auto group = std::find_if(metadata.extras.begin(), metadata.extras.end(),
                                  [&](const auto& existing) { return existing.extra == extra; });
        if (group == metadata.extras.end()) group = metadata.extras.insert(group, {extra, {}});
        for (const Text& text : own.requirements) group->requires_dist.push_back(requirement_of(text));
    }

    const std::vector<PublishedRecipe> recipes = published_recipes(model);
    for (const PublishedRecipe& recipe : recipes) marker.recipes.push_back(recipe.name);
    const std::string prefix = package::data_dirname(spec) + "/data/lib/natpy/";
    spec.files.push_back({prefix + "dists/" + first.dist + ".json", {}, render_marker(marker)});
    if (!recipes.empty()) {
        spec.files.push_back({prefix + "recipes/" + first.dist + ".toml", {},
                              render_recipe_file({first.dist, first.version, compiler_version}, recipes)});
    }
    add_project_files(spec, model, model.files);
    return spec;
}

}  // namespace natpy::project
