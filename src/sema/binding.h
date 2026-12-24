// binding.h -- S5's call-site argument binding algorithm, implementing
// docs/03-semantics/functions-and-calls.md §3 ("Call-site argument
// binding") exactly, including its §5 error list. Consumed by checker.cpp
// for every Call expression whose callee resolves to a known
// ResolvedFunction (a free function, method, or synthesized constructor).
#pragma once

#include <optional>
#include <string>
#include <variant>
#include <vector>

#include "../diagnostics/diagnostic.h"
#include "../frontend/ast.h"
#include "interface.h"

namespace natpy::sema {

// One resolved argument slot per parameter, in `fn.params` declaration
// order. `value_expr == nullptr` means the parameter received no argument
// at the call site and keeps its C++ default (functions-and-calls.md §3
// step 6) -- only valid for parameters with `has_default == true`; the
// binder itself guarantees this (a missing non-defaulted parameter is
// BindingErrorKind::MissingRequired, never silently left null).
struct BindingPlan {
    std::vector<const natpy::frontend::AstNode*> args_in_param_order;

    // Set iff `fn` has a `*args` parameter: its index into
    // `args_in_param_order` (that slot's own entry is always left nullptr --
    // it never receives a single AstNode -- see `vararg_args` below) and the
    // excess positional arguments collected into it, in call-site order
    // (functions-and-calls.md §8).
    std::optional<size_t> vararg_param_index;
    std::vector<const natpy::frontend::AstNode*> vararg_args;
    // Parallel to `vararg_args`: true at index `i` iff that entry came from a
    // call-site `*expr` spread (a `Starred` AST node) rather than a plain
    // positional argument -- `vararg_args[i]` is then `Starred.value` itself
    // (the sequence expression to spread), not the `Starred` wrapper node.
    // codegen (render_vararg_collection) appends spread entries element-by-
    // element at runtime instead of treating them as a single list element
    // (functions-and-calls.md's call-site argument binding, `*seq` unpacking
    // into a `*args` parameter).
    std::vector<bool> vararg_is_spread;

    // Set iff `fn` has a `**kwargs` parameter: its index, and the excess
    // (name, value)-keyword arguments collected into it -- every keyword
    // argument whose name didn't match a declared parameter, in call-site
    // order.
    std::optional<size_t> kwarg_param_index;
    std::vector<std::pair<std::string, const natpy::frontend::AstNode*>> kwarg_args;
    // The mapping expressions of the call's `**expr` spreads, in call-site order: each is merged into the
    // `**kwargs` collection at run time (their keys are not known at compile time).
    std::vector<const natpy::frontend::AstNode*> kwarg_spreads;

    // The trailing run of `args_in_param_order` that is entirely nullptr
    // (omitted defaulted parameters, §3 step 6) is not meant to be emitted
    // as C++ arguments; `emitted_count` is the prefix length S6 should
    // actually pass positionally. A `*args`/`**kwargs` slot is never
    // "omitted" here -- this call-site binder always renders it explicitly
    // (functions-and-calls.md §8), even when empty -- so trimming never
    // removes it or anything before it, even though its own
    // `args_in_param_order` entry is itself nullptr. The synthesized C++
    // parameter does carry its own native empty-collection default (§8),
    // but that default is for callers this compiler emits without going
    // through `bind_call_arguments` at all (a bare `super().__init__()`,
    // implicit base default-construction) -- never for an ordinary call
    // this binder itself processes.
    size_t emitted_count() const {
        size_t n = args_in_param_order.size();
        size_t floor = 0;
        if (kwarg_param_index.has_value()) {
            floor = *kwarg_param_index + 1;
        } else if (vararg_param_index.has_value()) {
            floor = *vararg_param_index + 1;
        }
        while (n > floor && args_in_param_order[n - 1] == nullptr) --n;
        if (n < floor) n = floor;
        return n;
    }
};

enum class BindingErrorKind {
    UnknownKeyword,
    DuplicateArgument,
    TooManyPositional,
    MissingRequired,
    // A call-site `*expr` spread landed on a fixed (non-`*args`) parameter
    // slot -- unsupported because the spread's element count isn't known at
    // compile time, so it cannot be statically divided between fixed
    // positional parameters and (if any) a trailing `*args` collection.
    UnsupportedSpread,
};

struct BindingError {
    BindingErrorKind kind;
    // A ready-to-emit human message. Deliberately contains the exact
    // substring the test battery's `expect-error:` directive greps for:
    // "keyword" / "positional" / "missing" respectively (duplicate has no
    // fixture yet, but still gets a clear, greppable message).
    std::string message;
    natpy::diagnostics::SourceSpan span;
};

// One `keyword=value` call-site argument. `name == nullopt` represents a
// call-site `**expr` unpack (CPython's `keyword.arg == None`, e.g.
// `f(**opts)`) -- distinct from a callee *declaring* `**kwargs` (supported,
// functions-and-calls.md §8). Its keys are not known at compile time, so it
// can only be merged, at run time, into the callee's own `**kwargs` collection.
struct CallKeywordArg {
    std::optional<std::string> name;
    const natpy::frontend::AstNode* value = nullptr;
    natpy::diagnostics::SourceSpan span;
};

// Binds a call's positional + keyword arguments against `fn`'s already
// -resolved parameter list (self/cls already stripped -- see interface.h),
// per functions-and-calls.md §3's seven-step algorithm:
//   1. positional fill (declaration order)
//   2. keyword fill (unknown name -> UnknownKeyword)
//   3. duplicate rejection (position+keyword or keyword twice)
//   4. too-many-positional rejection
//   5. missing-required rejection
//   6-7. (BindingPlan::emitted_count / args_in_param_order handle the
//        "omit trailing defaulted" + "emit positional" steps for the caller)
// `call_span` anchors error diagnostics that have no more specific
// location of their own (e.g. "too many positional arguments").
std::variant<BindingPlan, BindingError> bind_call_arguments(
    const ResolvedFunction& fn, const std::vector<const natpy::frontend::AstNode*>& positional_args,
    const std::vector<CallKeywordArg>& keyword_args, const natpy::diagnostics::SourceSpan& call_span);

// Why `callee` cannot take a `*expr` that is no fixed tuple with a name.
std::string spread_message(const std::string& callee);

}  // namespace natpy::sema
