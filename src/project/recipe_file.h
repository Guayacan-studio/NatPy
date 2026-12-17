// recipe_file.h -- the recipe file a library's umbrella wheel publishes (docs/04-compiler-internals/project-config.md
// section 12): `lib/natpy/recipes/<dist>.toml` in the consumer's virtual environment.
//
// The text is deterministic: LF line endings, recipes sorted by name, keys in the fixed order of the recipe
// allowlist, every array one element per line (so a diagnostic points at the element), no key a recipe leaves unset.
// A consumer reads it back with the typed readers of pyproject.cpp, in the strict scope of a recipe file.
#pragma once

#include <string>
#include <vector>

#include "pyproject.h"

namespace natpy::project {

/// The `[natpy-recipes]` table that opens a recipe file.
struct RecipeFileHeader {
    std::string dist;           // the distribution that publishes the recipes
    std::string version;        // its version
    std::string natpy_version;  // the natpy that wrote the file
};

/// The schema version a recipe file carries; a reader refuses any other.
inline constexpr int kRecipeFileSchema = 1;

/// `recipes` rendered as a recipe file. The caller passes them sorted by name.
std::string render_recipe_file(const RecipeFileHeader& header, const std::vector<PublishedRecipe>& recipes);

/// `text` as a TOML basic string, quotes included.
std::string toml_quote(const std::string& text);

}  // namespace natpy::project
