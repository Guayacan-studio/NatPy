#pragma once

#include <string>
#include <vector>

namespace natpy::codegen {

struct LibraryEntryRequest {
    /// `--lib-name`: names the entry points, `natpy_<lib>_init` and `natpy_<lib>_shutdown` (`lib` reduced to an
    /// identifier).
    std::string library_name;
    /// The library's own modules in dependency order (dependencies first); init initializes each.
    std::vector<std::string> modules;
    /// `--main`: the module whose `__main__()` the library's entry function runs as a program. Empty: no entry
    /// function.
    std::string main_module;
    /// `--entry-name`: the entry function's C symbol; empty is `natpy_<lib>_main`.
    std::string entry_name;
};

/// The C identifier of the library's entry points' prefix: `natpy_<lib>`.
std::string library_entry_prefix(const std::string& library_name);

/// The C symbol of the library's entry function: `entry_name`, or `natpy_<lib>_main`.
std::string library_main_entry_name(const LibraryEntryRequest& req);

/// The library entry translation unit linked into a NatPy shared library (shared-libraries.md I5, I6): it pins the
/// library when it loads and defines the C entry points a host calls, `natpy_<lib>_init(argc, argv)` -- the process
/// lifecycle's start, then each module's initialization under the import lock, 0 on success; 1 when one raised, after
/// printing the error, marking the process's modules failed and undoing the start, and on every call after any library
/// marked them -- and `natpy_<lib>_shutdown()`, the lifecycle's end. With a `main_module`, also the entry function
/// (`library_main_entry_name`): a whole program run as a binary's bootstrap does it (modules.md §6.6), returning its
/// exit status, or 1 when the modules are marked failed, when its own initialization raises (which marks them) or
/// when the program body raises; no exception escapes to the C caller.
std::string emit_library_entry(const LibraryEntryRequest& req);

/// `natpy_<lib>.h`, the C header declaring those entry points for a host, shipped in the bundle's `include/`.
std::string emit_library_c_header(const LibraryEntryRequest& req);

}  // namespace natpy::codegen
