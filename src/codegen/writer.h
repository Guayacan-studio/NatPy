// writer.h -- S6's compare-and-swap file write (see
// docs/04-compiler-internals/pipeline.md "S6a -- Header emission": "the file
// is rendered to a buffer and written only if its content differs from what
// is on disk"). Shared by emit_header.cpp and emit_source.cpp so a body-only
// edit leaves the header's bytes/mtime untouched and a warm rebuild doesn't
// perturb the external C++ build's own incrementality (S7, out of scope
// here).
#pragma once

#include <string>

namespace natpy::codegen {

// Writes `content` to `path` unless a file already exists at `path` with
// byte-identical content, in which case nothing is touched (mtime included).
// Creates any missing parent directories. Returns true iff a write actually
// happened (useful for logging/testing; callers that don't care may ignore
// it). Throws std::runtime_error if the file cannot be written.
bool write_if_changed(const std::string& path, const std::string& content);

}  // namespace natpy::codegen
