#include "cli/config.h"
#include "cli/args.h"

#include <cstdlib>

#ifndef NATPY_VERSION
#define NATPY_VERSION "unknown"
#endif

namespace natpy::cli {
std::string compiler_version() { return NATPY_VERSION; }

Config build_config(const ParsedArgs& args, backend::HostPlatform host) {
  Config config;
  config.check_only = args.check;
  config.compile_only = args.compile_only;
  config.error_format = args.error_format;
  config.main_module = args.main_module;
  config.entry_name = args.entry_name;
  config.output = args.output;
  config.out_dir = args.out_dir;
  config.emit = args.emit;
  config.emit_vcxproj = args.emit_vcxproj;
  config.vs_project_name = args.vs_project_name;
  config.vs_version = args.vs_version;
  config.vs_platform = args.vs_platform;
  config.vs_config_name = args.vs_config_name;
  config.vs_debug_dir = args.vs_debug_dir;
  config.vs_debug_args = args.vs_debug_args;
  config.vs_debug_env = args.vs_debug_env;
  config.vs_game_config = args.vs_game_config;
  config.vs_gdk_edition = args.vs_gdk_edition;
  config.vs_regen = args.vs_regen;
  config.invocation = to_argv(args);
  {
    // -o names the linked output (the link key covers it) and --check stops before S6; the rest change no artifact.
    ParsedArgs build = args;
    const ParsedArgs defaults;
    build.check = defaults.check;
    build.error_format = defaults.error_format;
    build.color = defaults.color;
    build.output = defaults.output;
    build.jobs = defaults.jobs;
    build.compile_cache = defaults.compile_cache;
    build.clean = defaults.clean;
    build.no_incremental = defaults.no_incremental;
    build.verbose = defaults.verbose;
    for (const char* name : {"check", "error_format", "color", "output", "jobs", "compile_cache", "clean", "no_incremental",
                             "verbose"}) {
      build.given.erase(name);
    }
    config.build_options = to_argv(build);
  }
  config.jobs = args.jobs;
  config.cache_dir = args.cache_dir;
  config.compile_cache = args.compile_cache;
  if (const char* from_env = std::getenv("NATPY_COMPILE_CACHE"); from_env != nullptr && args.compile_cache.empty()) {
    config.compile_cache = from_env;
  }
  config.unity_build = args.unity_build;
  config.clean = args.clean;
  config.no_incremental = args.no_incremental;
  config.source_paths = args.source_paths;
  config.inputs = args.inputs;
  config.lib_paths = args.lib_paths;
  config.target = args.target;
  config.linkage = args.emit == "shared" && !self_contained_shared_library(args.target) ? "shared" : args.linkage;
  config.embed_source = args.embed_source;
  config.no_deploy = args.no_deploy;
  config.lib_name = args.lib_name;
  config.lib_version = args.lib_version;
  config.require_tag = args.require_tag;
  config.stdlib_flavor = args.stdlib_flavor;
  config.lib_distribution = args.lib_distribution;
  config.lib_bundle_id = args.lib_bundle_id;
  config.native_archives = args.native_archives;
  config.bundle_merge = args.bundle_merge;
  config.host_flags = args.host_flags || args.host_flags_json;
  config.host_flags_json = args.host_flags_json;
  config.cxx = args.cxx;
  config.ar = args.ar;
  config.cxxflags = args.cxxflags;
  config.ldflags = args.ldflags;
  config.optimize = args.optimize;
  config.debug = args.debug;
  config.sanitizers = args.sanitizers;
  config.flto = args.flto;
  config.lto_cache = args.lto_cache;
  config.no_lto_cache = args.no_lto_cache;
  config.no_gc = args.no_gc;
  config.no_stdlib = args.no_stdlib;
  config.rebuild_pch = args.rebuild_pch;
  config.no_pch = args.no_pch;
  config.ast_bridge = args.ast_bridge;
  config.verbose = args.verbose;
  config.no_line_directives = args.no_line_directives;
  config.refcount_opt = args.refcount_opt;
  config.store_effect_pins = args.store_effect_pins;
  config.native_numbers = args.native_numbers;
  config.noexcept_inference = args.noexcept_inference;
  config.forward_decl_imports = args.forward_decl_imports;
  if (args.given.count("rtti") != 0) config.rtti = args.rtti;
  config.windows_toolchain = args.windows_toolchain;
  config.no_section_gc = args.no_section_gc;
  config.file_groups = args.file_groups;
  config.defines = args.defines;
  config.include_dirs = args.include_dirs;
  config.cc = args.cc;
  config.ccflags = args.ccflags;
  config.cflags = args.cflags;
  config.objcflags = args.objcflags;
  config.extra_sources = args.extra_sources;
  config.link_inputs = args.link_inputs;
  config.runtime_files = args.runtime_files;
  config.export_ldflags = args.export_ldflags;
  config.export_ccflags = args.export_ccflags;
  config.export_defines = args.export_defines;
  config.export_include_dirs = args.export_include_dirs;
  config.strict_exports = args.strict_exports;
  config.lib_search = args.lib_search;
  config.venv = args.venv;
  config.lib_flavors = args.lib_flavors;
  config.project = args.project;
  config.variant = args.variant;
  config.list_variants = args.list_variants;
  if (!config.sanitizers.empty()) {
    std::string joined;
    for (const std::string& s : config.sanitizers) joined += (joined.empty() ? "" : ",") + s;
    if (host == backend::HostPlatform::Windows && config.windows_toolchain == "msvc") {
      // cl.exe supports only AddressSanitizer (the driver rejects the other kinds); one driver
      // compiles and links, so the compile flag also pulls in the ASan runtime libraries.
      config.cxxflags.push_back("/fsanitize=address");
    } else {
      config.cxxflags.push_back("-fsanitize=" + joined);
      config.ldflags.push_back("-fsanitize=" + joined);
    }
  }
  config.version = compiler_version();
  return config;
}

}  // namespace natpy::cli
