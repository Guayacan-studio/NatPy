// bundle_manifest.h -- `natpylib-manifest.json`, the description of a library bundle
// (docs/04-compiler-internals/library-bundles.md §4): its model, and the one reader and the one writer of its text.
#pragma once

#include <cstdint>
#include <filesystem>
#include <optional>
#include <string>
#include <vector>

#include "../frontend/json.h"
#include "flavor.h"

namespace natpy::driver {

inline constexpr const char* kBundleManifestFile = "natpylib-manifest.json";

// Bumped only when a change would affect object/Ref<T>/vtable layout or C++ name mangling (library-bundles.md §6): a
// bundle of another epoch is refused rather than linked, since a layout mismatch would otherwise be silent memory
// corruption. Deliberately not bumped for ordinary feature work. Every triple shares one epoch until one of them needs
// to diverge.
inline constexpr std::int64_t kNatpyAbiEpoch = 10;

// The highest manifest `schema_version` this compiler reads (library-bundles.md §6, "Manifest compatibility").
inline constexpr std::int64_t kManifestSchemaMax = 4;

// One dependency of a bundle: manifest `dependencies[]`.
struct BundleDependency {
    std::string name;
    std::string version;
    std::string headers;  // a shared bundle's only: the dependency's `headers_fingerprint` it was compiled against
};

// What one slot exports to its consumers, as stored: raw, with `${NAME}` references unexpanded.
struct SlotExports {
    std::vector<std::string> ldflags;       // targets[].ldflags: the link line
    std::vector<std::string> ccflags;       // targets[].ccflags: every compile
    std::vector<std::string> defines;       // targets[].defines: "NAME" / "NAME=V"
    std::vector<std::string> include_dirs;  // targets[].include_dirs

    bool has_compile_exports() const { return !ccflags.empty() || !defines.empty() || !include_dirs.empty(); }
};

// One `targets[]` entry: what `lib/<platform>/<backend>/` holds.
struct BundleSlot {
    std::string platform;
    std::string backend;
    std::vector<std::string> link;     // the archives (a shared bundle: the DSO or its import library)
    std::vector<std::string> runtime;  // a shared bundle's: the files a program loads at run time
    std::vector<std::string> debug;    // a shared bundle's: their debug files (an MSVC `.pdb`)
    SlotExports exports;
};

struct BundleModule {
    std::string dotted_name;
    std::string fp_iface;
};

struct BundleManifest {
    std::string name;
    std::string version;
    std::string flavor;
    std::string headers_fingerprint;  // a shared bundle's: the content of its include/ tree
    std::string distribution;         // the umbrella dist name; empty when it has none
    std::vector<BundleDependency> dependencies;
    std::string compiler_version;     // `natpy_compiler_version`
    std::int64_t abi_epoch = kNatpyAbiEpoch;
    bool embeds_source = false;
    BundleCompat compat;
    BundleTraits traits;
    std::vector<BundleModule> modules;
    std::vector<BundleSlot> slots;
};

// The JSON document of `bundle_dir`'s manifest; nullopt, with the reason in `why`, when there is none to read.
std::optional<frontend::json::JsonValue> read_manifest_document(const std::filesystem::path& bundle_dir,
                                                                std::string& why);

// The model of a manifest's document. What the document leaves out is empty.
BundleManifest manifest_from_json(const frontend::json::JsonValue& document);

// The manifest of a bundle this compiler can use: readable, of a schema it knows, naming a library and its modules.
// nullopt, with the reason in `why`, otherwise.
std::optional<BundleManifest> read_bundle_manifest(const std::filesystem::path& bundle_dir, std::string& why);

// The text of a manifest. An optional key that would be empty is left out, and `schema_version` is the lowest one that
// describes the bundle, so a bundle that needs nothing newer stays readable by an older natpy.
std::string manifest_text(const BundleManifest& manifest);

}  // namespace natpy::driver
