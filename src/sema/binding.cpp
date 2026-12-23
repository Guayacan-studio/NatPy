#include "binding.h"

#include "../frontend/outline.h"

namespace natpy::sema {

using natpy::diagnostics::SourceSpan;
using natpy::frontend::AstNode;
using natpy::frontend::ParamKind;

std::variant<BindingPlan, BindingError> bind_call_arguments(const ResolvedFunction& fn,
                                                              const std::vector<const AstNode*>& positional_args,
                                                              const std::vector<CallKeywordArg>& keyword_args,
                                                              const SourceSpan& call_span) {
    const size_t param_count = fn.params.size();
    std::vector<const AstNode*> filled(param_count, nullptr);

    // Locate the (at most one each, validate.cpp enforces this structurally)
    // VarArg/KwArg parameter slots, and the positionally-fillable prefix
    // length -- PositionalOnly/PositionalOrKeyword params only. Extraction
    // order (outline.cpp's extract_params) always places these as: posonly,
    // normal, [vararg], kwonly*, [kwarg] -- so "positionally fillable" is
    // exactly the leading run before the first VarArg/KeywordOnly/KwArg
    // param.
    std::optional<size_t> vararg_index;
    std::optional<size_t> kwarg_index;
    size_t positional_fillable_count = param_count;
    for (size_t i = 0; i < param_count; ++i) {
        ParamKind k = fn.params[i].kind;
        if (k == ParamKind::VarArg) vararg_index = i;
        if (k == ParamKind::KwArg) kwarg_index = i;
        if (positional_fillable_count == param_count &&
            (k == ParamKind::VarArg || k == ParamKind::KeywordOnly || k == ParamKind::KwArg)) {
            positional_fillable_count = i;
        }
    }

    // Step 1 -- positional fill, in declaration order, restricted to the
    // positionally-fillable prefix (keyword-only params -- functions-and-
    // calls.md §8's `*` marker -- are never fillable positionally). Extra
    // positional arguments beyond that prefix collect into `*args` when
    // present; otherwise they're simply not written into `filled` here --
    // step 4 below is what turns that overflow into an error.
    // A call-site `*expr` spread (Starred node) can only be resolved into a
    // trailing `*args` collection -- its element count isn't known until
    // runtime, so it can never statically fill one particular fixed
    // (non-vararg) parameter slot, whether or not the callee even has a
    // `*args` parameter to fall back on. Reject that shape up front, before
    // the fill loops below (which have no way to tell "bind this AstNode
    // into a single parameter" from "spread this sequence's elements")
    // silently mis-bind it.
    for (size_t i = 0; i < positional_args.size(); ++i) {
        if (positional_args[i]->kind() != "Starred") continue;
        if (i < positional_fillable_count || !vararg_index.has_value()) {
            BindingError err;
            err.kind = BindingErrorKind::UnsupportedSpread;
            err.message = "cannot spread '*' argument into '" + fn.name +
                          "': a call-site '*expr' spread can only be collected into a trailing '*args' parameter, "
                          "not a fixed positional parameter (its length isn't known at compile time) -- a fixed tuple can be, "
                          "once it has a name";
            err.span = positional_args[i]->span();
            return err;
        }
    }

    std::vector<const AstNode*> vararg_collected;
    std::vector<bool> vararg_spread_flags;
    size_t positional_used = 0;
    for (; positional_used < positional_args.size() && positional_used < positional_fillable_count;
         ++positional_used) {
        filled[positional_used] = positional_args[positional_used];
    }
    if (vararg_index.has_value()) {
        // A spread entry's stored AstNode is the Starred node's *inner*
        // value expression, not the Starred wrapper itself -- checker.cpp's
        // type_call_arg types that same inner node (its `.ast` stays there,
        // never repointed at the Starred wrapper, so `.ast`-dependent
        // emission like emit_name reading a Name's identifier keeps
        // working), so by_ast lookups keyed on this pointer agree.
        for (size_t i = positional_used; i < positional_args.size(); ++i) {
            const AstNode* arg = positional_args[i];
            if (arg->kind() == "Starred" && arg->child("value") != nullptr) {
                vararg_collected.push_back(arg->child("value"));
                vararg_spread_flags.push_back(true);
            } else {
                vararg_collected.push_back(arg);
                vararg_spread_flags.push_back(false);
            }
        }
        positional_used = positional_args.size();
    }

    // Step 2 -- keyword fill (unknown name rejected here, unless a
    // `**kwargs` slot exists to absorb it) + step 3 -- duplicate rejection
    // (position+keyword or keyword twice), interleaved per keyword argument
    // as the docs' own framing implies ("step 3 only fires on duplicates, so
    // a typo'd name surfaces here as unknown keyword argument"). A name that
    // matches a VarArg or KwArg parameter is deliberately never matched here
    // -- neither `*args` nor `**kwargs` is addressable by its own name as a
    // keyword (mirrors CPython: `def f(**kwargs): f(kwargs=1)` puts
    // `{"kwargs": 1}` into `kwargs`, it does not bind a parameter).
    std::vector<std::pair<std::string, const AstNode*>> kwarg_collected;
    std::vector<const AstNode*> kwarg_spreads;
    for (const CallKeywordArg& kw : keyword_args) {
        if (!kw.name.has_value()) {
            // A call-site `**expr` spread merges into `**kwargs`; its keys are unknown until run time, so it can
            // never fill a named parameter statically.
            if (!kwarg_index.has_value() || kw.value == nullptr) {
                BindingError err;
                err.kind = BindingErrorKind::UnsupportedSpread;
                err.message = "cannot spread '**' argument into '" + fn.name +
                              "': a call-site '**expr' spread can only be collected into a '**kwargs' parameter "
                              "(its keys aren't known at compile time)";
                err.span = kw.span;
                return err;
            }
            kwarg_spreads.push_back(kw.value);
            continue;
        }
        std::optional<size_t> param_index;
        for (size_t i = 0; i < param_count; ++i) {
            ParamKind k = fn.params[i].kind;
            if (k == ParamKind::VarArg || k == ParamKind::KwArg) continue;
            if (fn.params[i].name == *kw.name) {
                param_index = i;
                break;
            }
        }
        if (!param_index.has_value()) {
            if (kwarg_index.has_value()) {
                kwarg_collected.emplace_back(*kw.name, kw.value);
                continue;
            }
            BindingError err;
            err.kind = BindingErrorKind::UnknownKeyword;
            err.message = "unknown keyword argument '" + *kw.name + "'; '" + fn.name +
                          "' has no parameter of that name";
            err.span = kw.span;
            return err;
        }
        if (filled[*param_index] != nullptr) {
            BindingError err;
            err.kind = BindingErrorKind::DuplicateArgument;
            err.message = "duplicate argument for parameter '" + *kw.name + "' of '" + fn.name +
                          "' (supplied more than once, by position and/or keyword)";
            err.span = kw.span;
            return err;
        }
        filled[*param_index] = kw.value;
    }

    // Step 4 -- too many positional arguments. Without a `*args` slot the
    // bound is "positional count <= positionally-fillable parameter count"
    // (functions-and-calls.md §3 step 4 / §8's keyword-only marker rule: a
    // keyword-only parameter is never counted as positionally fillable, so
    // supplying it positionally surfaces here). With `*args` present, excess
    // positional arguments are never an error -- they were already collected
    // into `vararg_collected` above.
    if (!vararg_index.has_value() && positional_args.size() > positional_fillable_count) {
        BindingError err;
        err.kind = BindingErrorKind::TooManyPositional;
        err.message = "too many positional arguments to '" + fn.name + "': expected at most " +
                      std::to_string(positional_fillable_count) + ", got " + std::to_string(positional_args.size());
        err.span = call_span;
        return err;
    }

    // Step 5 -- missing required argument: every parameter without a
    // default must have a value after binding. `*args`/`**kwargs` slots are
    // never "missing" -- an omitted one simply collects zero arguments.
    for (size_t i = 0; i < param_count; ++i) {
        ParamKind k = fn.params[i].kind;
        if (k == ParamKind::VarArg || k == ParamKind::KwArg) continue;
        if (filled[i] == nullptr && !fn.params[i].has_default) {
            BindingError err;
            err.kind = BindingErrorKind::MissingRequired;
            err.message = "missing required argument '" + fn.params[i].name + "' of '" + fn.name + "'";
            err.span = call_span;
            return err;
        }
    }

    BindingPlan plan;
    plan.args_in_param_order = std::move(filled);
    plan.vararg_param_index = vararg_index;
    plan.vararg_args = std::move(vararg_collected);
    plan.vararg_is_spread = std::move(vararg_spread_flags);
    plan.kwarg_param_index = kwarg_index;
    plan.kwarg_args = std::move(kwarg_collected);
    plan.kwarg_spreads = std::move(kwarg_spreads);
    return plan;
}

}  // namespace natpy::sema
