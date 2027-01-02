// desugar_async.h -- `async def`, `await` and what is written with them, in the shape the rest of the compiler reads
// (docs/03-semantics/async.md §2).
//
// Runs right after parsing, before outline extraction. An `async def` becomes a plain FunctionDef that carries
// `is_async` and declares what a call of it gives: `Coroutine[T]` for `-> T`, `AsyncGenerator[T]` for one that yields.
// `async for` becomes the `while` loop it means and `async with` a With that carries `is_async` (desugar_with.h). Only
// Await is left for the checker. A module that has any of this gains `import _async as __natpy_async`, the stdlib module
// that holds those classes; one that has none is left untouched.
#pragma once

#include "ast.h"

namespace natpy::frontend {

// The stdlib module, and the name it is imported under.
inline constexpr const char* kAsyncModule = "_async";
inline constexpr const char* kAsyncModuleAlias = "__natpy_async";
// On a FunctionDef: 1 for an `async def`.
inline constexpr const char* kIsAsyncField = "is_async";
inline constexpr const char* kAsyncioAlias = "__natpy_asyncio";
// On a call of `asyncio.gather`, whose function the checker picks by the types of the awaitables (async.md §10).
inline constexpr const char* kGatherField = "__natpy_gather";
// On such a call for a loop over a call, which is the one user of what that gives.
inline constexpr const char* kSoleUserField = "__natpy_sole_user";
// On an `except Exception` that does not catch a CancelledError.
inline constexpr const char* kPassesCancelField = "__natpy_passes_cancel";
// On the `_Pulled(ITER.__aiter__())` of an `async for` and of an async comprehension clause.
inline constexpr const char* kAsyncItemsField = "__natpy_async_items";

inline bool is_async_def(const AstNode& function) { return function.int_field(kIsAsyncField).value_or(0) != 0; }

// `module` is the dotted name of the module. Returns true if it gained the import.
bool desugar_async(AstNode& module_ast, const std::string& module);

}  // namespace natpy::frontend
