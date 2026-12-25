// interface_io.h -- serialize/deserialize a ResolvedInterface (S4's output,
// interface.h) to/from the `.ntpi` on-disk format that backs precompiled
// library bundles (docs/04-compiler-internals/library-bundles.md §5.3).
//
// This is the piece pipeline.md's own `fp_iface` comment flags as missing
// ("Not persisted/cached yet (no cache store exists)"): everywhere else in
// the compiler a ResolvedInterface only ever lives in memory, re-derived
// from source on every run. A `.ntpi` file lets a *consumer* module load a
// dependency's ResolvedInterface directly -- standing in for the whole
// S1(parse)->S2(outline)->S4(resolve) chain for that module -- without its
// `.py` source present at all.
//
// Raw AstNode* fields cannot cross the serialization boundary as pointers, so ResolvedParam::default_expr and
// GenericAliasInfo::value are carried as deep copies of their ASTs: a consumer fills a skipped defaulted parameter
// and resolves `Alias[int]` exactly as it would against the producing module's own outline.
// User-defined decorator contracts are serialized without their wrapper AST; the defining module's
// generated header carries the wrapper template body.
#pragma once

#include <optional>
#include <string>
#include <string_view>

#include "../diagnostics/diagnostic.h"
#include "interface.h"

namespace natpy::sema {

// Canonical, self-delimiting (netstring-token) text encoding of `iface`.
// Deterministic: two calls on equal ResolvedInterfaces produce byte-identical
// output (std::map iteration is already key-sorted, so this needs no extra
// sorting step).
std::string serialize_interface(const ResolvedInterface& iface);

// `node` and everything under it, without their places: equal for two trees exactly when they are.
std::string ast_text(const natpy::frontend::AstNode& node);

// The content of `iface` an importing module depends on: its encoding without source spans (which only place
// diagnostics) and without `fp_iface` (which folds in the imports' fingerprints). Equal text means an importer's
// front end and emitted C++ are unaffected (pipeline.md §7, an incremental build's early cutoff).
std::string interface_content_text(const ResolvedInterface& iface);

// Parses `data` (as produced by serialize_interface) back into a
// ResolvedInterface. Returns std::nullopt and appends an Error diagnostic
// (Stage::Resolve) on any malformed input -- a bundle's `.ntpi` file is
// untrusted input from the consumer's point of view (a stale/corrupt/
// hand-edited bundle), so this never throws or asserts on bad bytes.
std::optional<ResolvedInterface> deserialize_interface(std::string_view data,
                                                         natpy::diagnostics::DiagnosticSink& diagnostics);

}  // namespace natpy::sema
