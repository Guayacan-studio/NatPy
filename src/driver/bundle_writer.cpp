// bundle_writer.cpp -- see bundle_writer.h.
#include "bundle_writer.h"

#include <algorithm>
#include <cstdlib>
#include <filesystem>
#include <utility>

#include "../codegen/emit_library_entry.h"
#include "../codegen/type_mapping.h"
#include "../package/pep.h"
#include "../sema/interface_io.h"
#include "bundle_files.h"
#include "deployment.h"
#include "incremental.h"
#include "library_bundle.h"
#include "native_build.h"

namespace natpy::driver {

namespace fs = std::filesystem;

namespace {

std::string file_name(const std::string& path) { return fs::path(path).filename().string(); }

// A shared slot (shared-libraries.md): what consumers link against, and what a program loads and debugs. The library's
// objects and prebuilt link inputs are inside it already.
void write_shared_slot(const BundleContents& contents, const fs::path& link_dir, BundleSlot& slot) {
    const SharedLibraryOutput& library = *contents.shared;
    auto add = [&](const std::string& path, std::vector<std::string>& list) {
        place(path, link_dir / file_name(path));
        list.push_back(file_name(path));
    };
    add(library.link, slot.link);
    add(library.dso, slot.runtime);
    if (path_exists(library.debug)) add(library.debug, slot.debug);
    // The files the library loads in turn (--runtime-file), deployed with it.
    for (const std::string& file : contents.config.runtime_files) {
        for (const std::string& own : {library.link, library.dso, library.debug}) {
            if (same_file_name(file_name(file), file_name(own))) {
                throw BundleError("--runtime-file '" + file + "' has the name of the library's own " + file_name(own));
            }
        }
        add(file, slot.runtime);
    }
}

// A static slot: the library's archives, then each prebuilt `.a`/`.lib` link input copied beside them.
void write_static_slot(const BundleContents& contents, const fs::path& link_dir, BundleSlot& slot) {
    const cli::Config& config = contents.config;
    std::vector<std::string> members = contents.objects;
    std::vector<std::string> prebuilt;
    // `--native-archive`, the original spelling of `--link-input`, comes first.
    for (const std::vector<std::string>* inputs : {&config.native_archives, &config.link_inputs}) {
        for (const std::string& input : *inputs) {
            (classify_link_input(input) == LinkInputKind::Archive ? prebuilt : members).push_back(input);
        }
    }

    // lib.exe cannot write an archive past 4 GiB, which the objects of an LTCG build reach, so its objects are cut into
    // several archives, `<name>.lib`, `<name>_2.lib`, ..., each under kMsvcArchiveMaxObjectBytes of objects
    // (native_build.h); the slot lists them in order and the linker resolves symbols across all of them.
    // NATPY_ARCHIVE_SPLIT_BYTES (test-only) sets the limit for every archiver.
    std::vector<std::uintmax_t> sizes;
    for (const std::string& member : members) {
        std::error_code ec;
        const std::uintmax_t size = fs::file_size(extended_path(fs::path(member)), ec);
        sizes.push_back(ec ? 0 : size);  // the archiver reports a missing one
    }
    // MSVC-ABI archives (cl.exe's lib.exe, clang-cl's llvm-ar) have no `lib` prefix, the GNU convention.
    const bool msvc_abi = backend::uses_msvc_abi(contents.toolchain);
    const std::string first_name = msvc_abi ? config.lib_name + ".lib" : "lib" + config.lib_name + ".a";
    for (const std::vector<std::string>& group : partition_archive_members(
             members, sizes, archive_split_limit(msvc_abi, std::getenv("NATPY_ARCHIVE_SPLIT_BYTES")))) {
        const std::string name = archive_part_name(first_name, slot.link.size());
        // lib.exe fails on an output path of 260+ characters ("LNK1104: cannot open file ''"), and the slot path is the
        // longest in the bundle, so each archive is built next to the objects and moved into the slot.
        const fs::path built = fs::path(contents.out_dir) / ("natpy_bundle_" + name);
        const backend::ArchiveResult archived =
            backend::create_static_archive(group, built.string(), config.verbose, contents.toolchain.compiler_type,
                                           !config.ar.empty() ? config.ar : contents.toolchain.ar_path);
        if (!archived.ok) {
            throw BundleError("archiver failed with exit code " + std::to_string(archived.exit_code) + ":\n" +
                              archived.combined_output);
        }
        place(built, link_dir / name);
        remove_tree(built);
        slot.link.push_back(name);
    }
    // A slot written again over an earlier build that needed more parts loses the parts it no longer has, which nothing
    // lists but a wheel would still pack.
    for (std::size_t part = slot.link.size(); path_exists(link_dir / archive_part_name(first_name, part)); ++part) {
        remove_tree(link_dir / archive_part_name(first_name, part));
    }

    std::map<std::string, std::string> placed;
    for (const std::string& name : slot.link) placed.emplace(name, "the bundle's own archive");
    for (const std::string& input : prebuilt) {
        const auto [holder, free] = placed.emplace(file_name(input), input);
        if (!free) {
            if (holder->second == input) continue;  // the same file named twice
            throw BundleError("link input '" + input + "': the slot already holds a file named '" + holder->first +
                              "' (" + holder->second + ")");
        }
        place(input, link_dir / holder->first);
        slot.link.push_back(holder->first);
    }
}

}  // namespace

std::string write_library_bundle(const BundleContents& contents) {
    const cli::Config& config = contents.config;
    const fs::path bundle_dir = library_bundle_dir(config);
    const fs::path include_dir = bundle_dir / "include";

    BundleManifest manifest;
    manifest.name = config.lib_name;
    manifest.version = config.lib_version;
    manifest.flavor = flavor_id(config);
    manifest.distribution = config.lib_distribution;
    manifest.dependencies = contents.dependencies;
    manifest.compiler_version = package::version_from_git_describe(config.version).value_or(config.version);
    manifest.embeds_source = config.embed_source;
    manifest.compat = compat_from_config(config, detect_toolchain_identity(contents.toolchain),
                                         backend::uses_msvc_abi(contents.toolchain));
    manifest.traits = traits_from_config(config);
    BundleSlot slot;
    slot.platform = slot_target(config);
    slot.backend = slot_backend(config);
    slot.exports = {config.export_ldflags, config.export_ccflags, config.export_defines, config.export_include_dirs};
    const fs::path link_dir = bundle_dir / "lib" / slot.platform / slot.backend;

    try {
        // Rewritten whole: a module the library no longer has leaves no header or interface behind (nor in the headers
        // fingerprint).
        remove_tree(bundle_dir / "interfaces");
        remove_tree(include_dir);
        for (const std::string& module : contents.modules) {
            const sema::ResolvedInterface& iface = contents.interfaces.at(module);
            std::string interface_file = module;
            std::replace(interface_file.begin(), interface_file.end(), '.', '/');
            write(bundle_dir / "interfaces" / (interface_file + ".ntpi"), sema::serialize_interface(iface));
            const std::string header = codegen::module_header_relpath(module);
            place(fs::path(contents.out_dir) / header, include_dir / header);
            if (config.embed_source) {
                // The emitted C++ never varies by --target, so one copy serves every target the bundle has no slot for
                // (library-bundles.md §5.5).
                const std::string source = codegen::module_source_relpath(module);
                place(fs::path(contents.out_dir) / source, bundle_dir / "src" / source);
            }
            manifest.modules.push_back({module, std::to_string(iface.fp_iface)});
        }
        if (contents.shared.has_value()) {
            write_shared_slot(contents, link_dir, slot);
            const std::string entry_header = codegen::library_entry_prefix(config.lib_name) + ".h";
            place(fs::path(contents.out_dir) / entry_header, include_dir / entry_header);
            const bool owns_runtime =
                std::find(contents.modules.begin(), contents.modules.end(), "builtins") != contents.modules.end();
            append_flags(slot.exports.defines,
                         shared_slot_defines(object_format_for(slot.platform, backend::uses_msvc_abi(contents.toolchain)),
                                             codegen::library_identifier(config.lib_name), owns_runtime));
            // What a shared library's consumers compile against, which the libraries linked against it pin.
            manifest.headers_fingerprint = incremental::hash_tree(include_dir).value_or("");
        } else {
            write_static_slot(contents, link_dir, slot);
        }
        manifest.slots.push_back(slot);
        write(bundle_dir / kBundleManifestFile, manifest_text(manifest));
    } catch (const BundleError& error) {
        return error.what();
    }
    return {};
}

}  // namespace natpy::driver
