// coroutine_bodies.h -- the two C++ functions of an `async def` (docs/03-semantics/async.md §3).
//
// The semantic stages see one function that returns a `Coroutine[T]`. C++ has two: `f(args)`, an ordinary one that makes
// that object, and `__natpy_coro_f(start, args)`, the C++ coroutine that holds the body and that `await f(args)` calls
// directly. The second is added to the interfaces S6 reads, as a function like any other, so it gets its own declaration,
// virtual slot, overrides and forwarders by the rules every method does.
#pragma once

#include <map>
#include <string>

#include "../sema/interface.h"

namespace natpy::codegen {

inline constexpr const char* kCoroPrefix = "__natpy_coro_";
// The body's first parameter, a NatPy::rt::CoroStart.
inline constexpr const char* kCoroStartParam = "__natpy_start";

bool any_async(const std::map<std::string, natpy::sema::ResolvedInterface>& interfaces);

// Adds the body of every `async def` to `interfaces`.
void add_coroutine_bodies(std::map<std::string, natpy::sema::ResolvedInterface>& interfaces);

bool is_coroutine_body_name(const std::string& name);
// The key of the function that `key` names the body of (`C.__natpy_coro_f` -> `C.f`), or `key` itself.
std::string without_coro_prefix(std::string key);
// The key of the body of the function `key` names.
std::string with_coro_prefix(std::string key);

}  // namespace natpy::codegen
