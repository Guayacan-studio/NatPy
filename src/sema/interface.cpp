#include "interface.h"

#include <algorithm>
#include <cctype>
#include <functional>
#include <initializer_list>
#include <set>
#include <sstream>

#include "../frontend/desugar_async.h"
#include "checker.h"
#include "validate.h"
#include "generic_dispatch.h"
#include "instantiation_growth.h"
#include "interface_io.h"
#include "override_binding.h"
#include "variance.h"

namespace natpy::sema {

using natpy::diagnostics::Diagnostic;
using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::diagnostics::Stage;
using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::frontend::ClassDecl;
using natpy::frontend::Field;
using natpy::frontend::FunctionSig;
using natpy::frontend::kAsyncModule;
using natpy::frontend::ModuleOutline;
using natpy::frontend::PropertyKind;
using natpy::frontend::ModuleVar;
using natpy::frontend::Param;
using natpy::frontend::TypeExpr;
using natpy::frontend::TypeParamInfo;

std::map<std::string, ExternalModuleView> build_external_views(
    const std::map<std::string, ResolvedInterface>& already_resolved_imports) {
    std::map<std::string, ExternalModuleView> views;
    for (const auto& [dotted_name, iface] : already_resolved_imports) {
        ExternalModuleView view;
        view.dotted_name = dotted_name;
        for (const auto& [class_name, ci] : iface.classes) {
            std::vector<std::string> tparam_names;
            tparam_names.reserve(ci.type_params.size());
            std::vector<std::vector<TypeId>> tparam_constraints;
            tparam_constraints.reserve(ci.type_params.size());
            std::vector<std::optional<TypeId>> tparam_defaults;
            tparam_defaults.reserve(ci.type_params.size());
            for (const auto& tp : ci.type_params) {
                tparam_names.push_back(tp.name);
                std::vector<TypeId> ids;
                for (const ResolvedType& c : tp.constraints) ids.push_back(c.id);
                tparam_constraints.push_back(std::move(ids));
                tparam_defaults.push_back(tp.default_value.has_value() ? std::optional<TypeId>(tp.default_value->id)
                                                                       : std::nullopt);
            }
            view.classes[class_name] = ExternalClassInfo{ci.id, ci.category, ci.is_value_type, std::move(tparam_names),
                                                         std::move(tparam_constraints), std::move(tparam_defaults)};
        }
        view.type_aliases = iface.type_aliases;
        view.generic_type_aliases = iface.generic_type_aliases;
        for (const auto& [local, ro] : iface.reexports) {
            view.reexports[local] = std::make_pair(ro.module, ro.name);
        }
        views.emplace(dotted_name, std::move(view));
    }
    return views;
}

namespace {

// Finds the classes of module `dotted_name`, still being resolved into `own`, and those of its imports.
ClassLookup lookup_among(const std::string& dotted_name, const std::map<std::string, ClassInterface>& own,
                         const std::map<std::string, ResolvedInterface>& imports) {
    return [&](const TypeId& id) -> const ClassInterface* {
        const std::map<std::string, ClassInterface>* classes = &own;
        if (id.module != dotted_name) {
            auto mod = imports.find(id.module);
            if (mod == imports.end()) return nullptr;
            classes = &mod->second.classes;
        }
        auto it = classes->find(id.name);
        return it != classes->end() ? &it->second : nullptr;
    };
}

// A type argument as a type of its own, classified by its class.
TypeOfId classified_by(const ClassLookup& lookup) {
    return [&lookup](const TypeId& id) {
        ResolvedType t;
        t.id = id;
        t.nullable = id.nullable;
        t.is_type_param = id.is_type_param;
        t.is_native_cpp = is_native_cpp_module(id.module);
        if (t.is_type_param) return t;
        const ClassInterface* ci = lookup(id);
        const bool number = id.module.empty() && (id.name == "int" || id.name == "float" || id.name == "bool");
        t.category = ci != nullptr ? ci->category : number || t.is_native_cpp ? TypeCategory::Value : TypeCategory::Reference;
        return t;
    };
}

// Whether a return annotation is `NoReturn` or `Never`, or an alias of the module for one.
bool is_noreturn_annotation(const AstNode& ann, const TypeResolver& resolver) {
    const std::string name = ann.string_field("id").value_or("");
    if (const natpy::frontend::TypeAliasInfo* alias = resolver.find_own_type_alias(name)) {
        return is_noreturn_annotation(*alias->value, resolver);
    }
    return name == "NoReturn" || name == "Never";
}

// A default whose evaluation builds a new object (a call, a container display or comprehension, a ternary / `or`
// chain of those), whose identity a once-per-def hoist preserves (functions-and-calls.md §6).
bool default_builds_fresh_object(const AstNode& d) {
    for (const char* fresh : {"Call", "List", "Dict", "Set", "ListComp", "SetComp", "DictComp", "IfExp", "BoolOp"}) {
        if (d.kind() == fresh) return true;
    }
    return false;
}

// Whether `p` takes `nullptr` for its default, which the body's prologue replaces (functions-and-calls.md §6). An empty
// tuple is made anew without anyone noticing, but one of a type parameter's items has no spelling at the call.
bool hoists_default(const ResolvedParam& p) {
    if (p.default_expr == nullptr || p.type.category == TypeCategory::Value) return false;
    return default_builds_fresh_object(*p.default_expr) ||
           (p.default_expr->kind() == "Tuple" && !p.type.nullable && mentions_type_param(p.type.id));
}

// The types of `*args: T` and `**kwargs: V`, whatever the module calls `list` and `dict`.
TypeId list_class_type_id(const std::vector<TypeId>& args) { return TypeId{"builtins", "list", args}; }
TypeId dict_class_type_id(const std::vector<TypeId>& args) { return TypeId{"builtins", "dict", args}; }

// ---- generic-variance.md: inferring each class's own type-parameter variance ----
//
// NatPy has no variance-declaring syntax at all (types.h's Variance comment
// has the full rationale): instead, a type parameter's variance is inferred
// purely from how the owning class's own body uses it, mirroring real mypy's
// inference for PEP 695's modern type-parameter syntax. This lattice-based
// walk runs once every class in a module has a fully resolved method/field
// list (resolve_interface calls infer_module_type_param_variance right after
// the classes-resolution loop, since resolve_type_params itself runs too
// early -- mid-class-resolution -- to see the owning class's own body yet).
namespace {

// Infers one type parameter's variance from every occurrence across `ci`'s
// own fields, (non-constructor) method parameter/return types, and its own
// base clauses (audit #2) -- `__init__` is exempt, matching real
// mypy's own carve-out (a constructor's parameters run before any
// covariant/contravariant "view" of the not-yet-constructed instance could
// exist, so they can never be reached through one -- generic-variance.md's
// soundness section has the full rationale, shared with
// walk_type).
//
// A base clause `Base[... T ...]` is walked exactly like a covariant-root
// field of type `Base[... T ...]` would be: walk_type's own generic-slot
// multiplication (`Base`'s own already-inferred per-slot variance) already
// propagates whatever contravariant/invariant use `Base`'s own body makes
// of that slot into `ci`'s own answer for `T`, transitively -- no separate
// "walk the base's body" pass is needed, since that's exactly what already
// determined `Base`'s own type_params[i].variance in the first place.
Variance infer_one_type_param(const ClassInterface& ci, const std::string& type_param_name,
                                     const ClassLookup& lookup, const VarianceWorkingLookup& working_lookup) {
    Variance acc = Variance::Bivariant;
    for (const ResolvedField& f : ci.fields) {
        // An ordinary field is both readable and assignable through the
        // class's own static type, so it is always an invariant root
        // position -- never covariant (an outside reader could store a
        // narrower value back through it) or contravariant.
        walk_type(f.type, type_param_name, Variance::Invariant, acc, lookup, working_lookup);
    }
    for (const ResolvedBase& b : ci.bases) {
        ResolvedType base_type;
        base_type.id = b.id;
        base_type.category = b.category;
        walk_type(base_type, type_param_name, Variance::Covariant, acc, lookup, working_lookup);
    }
    for (const ResolvedFunction& impl : ci.methods) {
        if (impl.name == "__init__") continue;
        // A @final method, or one with its own bracketed type parameters, is never a real C++
        // vtable slot a variance view could override (is_virtual_for_variance, variance.h) --
        // its own occurrences of `type_param_name` are reachable only through `self` at the
        // object's own instantiation, never through a source-instantiation override, so they
        // place no constraint on the class's inferred variance for that parameter.
        if (!is_virtual_for_variance(impl)) continue;
        // An `@overload`-declared method's signatures are its overloads, not
        // its implementation's annotations (functions-and-calls.md §11).
        std::vector<const ResolvedFunction*> signatures;
        for (const ResolvedFunction& ov : impl.overloads) signatures.push_back(&ov);
        if (signatures.empty()) signatures.push_back(&impl);
        for (const ResolvedFunction* m : signatures) {
            for (const ResolvedParam& p : m->params) {
                walk_type(p.type, type_param_name, Variance::Contravariant, acc, lookup, working_lookup);
            }
            if (!m->returns_none) {
                walk_type(m->return_type, type_param_name, Variance::Covariant, acc, lookup, working_lookup);
            }
        }
    }
    return acc;
}

}  // namespace

// Infers Variance for every type parameter of every generic class in this
// module (generic-variance.md), in place on `classes` (ResolvedInterface::
// classes, already fully populated by resolve_interface's own classes loop
// just above its call site). A same-module class can reference another
// same-module class that itself has type parameters still being inferred
// (`_Iterable[T].__iter__() -> _Iterator[T]`, with `_Iterator` itself
// pending) -- resolved via a genuinely monotone fixed-point iteration over
// Variance (Bivariant top, Invariant bottom): every
// parameter's *working* answer starts at Bivariant and only ever moves down
// the lattice, pass over pass (via variance_meet against the previous pass's
// own value, not a raw overwrite), so the loop is guaranteed to reach a
// fixed point with no risk of the oscillation a same-name-but-different-
// direction dependency cycle could previously cause (see
// infer_module_type_param_variance's own body for the mechanics).
void infer_module_type_param_variance(const std::string& module_dotted_name,
                                       std::map<std::string, ClassInterface>& classes,
                                       const std::map<std::string, ResolvedInterface>& already_resolved_imports) {
    const ClassLookup lookup = lookup_among(module_dotted_name, classes, already_resolved_imports);
    // The *true* per-(class, type parameter) answer this fixed point is
    // converging towards. Seeded Bivariant for every parameter: "no evidence
    // yet, could still turn out either way" -- the lattice's own top element
    // and variance_meet's identity.
    std::map<std::string, std::vector<Variance>> working;
    for (auto& [name, ci] : classes) {
        working[name] = std::vector<Variance>(ci.type_params.size(), Variance::Bivariant);
    }
    // walk_type's own recursion (variance.cpp) reads a referenced class's
    // per-slot variance through this lookup whenever the reference lands on
    // a class this same fixed point is still tracking -- `working` directly,
    // not a value written back into ResolvedTypeParam::variance (there is no
    // "still unknown" proxy to write there: a not-yet-resolved slot's true
    // answer is exactly Variance::Bivariant, and walk_type treats
    // that as "no evidence from this subtree yet" rather than any concrete
    // sign). A class outside this
    // fixed point's scope (a different module, already fully resolved) is
    // not in `working` at all, and the lookup returns nullptr so walk_type
    // falls back to its own already-final ResolvedTypeParam::variance.
    VarianceWorkingLookup working_lookup = [&](const TypeId& id) -> const std::vector<Variance>* {
        return id.module == module_dotted_name ? &working.at(id.name) : nullptr;
    };
    // The fixed point itself: each pass (a) computes every class's own
    // parameters fresh, purely from `working`'s current values (never from a
    // stored, already-collapsed ResolvedTypeParam::variance -- no such proxy
    // is written mid-loop any more), then (b) folds that candidate into
    // `working` via variance_meet rather than overwriting it outright -- so
    // `working` only ever moves *down* the four-element lattice, pass over
    // pass, regardless of what a not-yet-converged neighbor's own answer was
    // this particular pass (audit #3: an older design compared/overwrote a
    // tri-valued stored answer directly, which could move back *up* --
    // e.g. Invariant to Covariant -- whenever a neighbor's own answer
    // changed, the actual source of the reported oscillation). Monotone
    // descent over a lattice of height 4 is guaranteed to reach a fixed
    // point -- this stdlib's own mutual-recursion depth (`_Iterable`
    // <-> `_Iterator`) needs exactly two passes.
    for (;;) {
        std::map<std::string, std::vector<Variance>> candidates;
        for (auto& [name, ci] : classes) {
            if (ci.type_params.empty()) continue;
            std::vector<Variance> c(ci.type_params.size());
            for (size_t i = 0; i < ci.type_params.size(); ++i) {
                c[i] = infer_one_type_param(ci, ci.type_params[i].name, lookup, working_lookup);
            }
            candidates[name] = std::move(c);
        }
        bool changed = false;
        for (auto& [name, candidate] : candidates) {
            std::vector<Variance>& w = working[name];
            for (size_t i = 0; i < w.size(); ++i) {
                Variance next = variance_meet(w[i], candidate[i]);
                if (next != w[i]) {
                    w[i] = next;
                    changed = true;
                }
            }
        }
        if (!changed) break;
    }
    for (auto& [name, ci] : classes) {
        const std::vector<Variance>& w = working[name];
        for (size_t i = 0; i < ci.type_params.size(); ++i) {
            // A parameter still at the Bivariant seed after the fixed point
            // has no real occurrence anywhere in the class's own body at all
            // (a "phantom" parameter, e.g. one only ever passed through a
            // Phantom[T]-shaped base with no member exposing it) --
            // stored as Variance::Bivariant, a real
            // fourth resting state (types.h), not folded into Covariant or
            // Invariant: a phantom slot licenses any pair of type arguments
            // in *either* direction, which a stored Covariant (this design's
            // own predecessor) got wrong whenever the phantom was reached
            // contravariantly through some other class's own base clause.
            // An `await` or `async for` of these two takes the coroutine out of the object: a view has none.
            const bool held = module_dotted_name == kAsyncModule && (name == "_Coroutine" || name == "_AsyncGenerator");
            ci.type_params[i].variance = held ? Variance::Invariant : w[i];
        }
    }
}

// ---- generic-variance.md applied to whole *method signatures*, not just one expression ----
//
// A subclass overriding a base method with a narrower-but-sound return type
// (`Iterable[Node]` overriding `Iterable[Base]`) is ordinary, mypy-clean
// Python. But C++ has no covariant-return support across two unrelated
// template instantiations (`Ref<_Iterable<Node>>` doesn't derive from
// `Ref<_Iterable<Base>>`, even though `_Iterable<Node>`/`_Iterable<Base>`
// are soundly related at the Python level via generic-variance.md's own
// inferred-covariance table) -- so emitting each override's own literal
// declared return type produces two incompatible virtual signatures and a
// raw, uninformative "virtual function has a different return type" C++
// compile error (checker.cpp's maybe_mark_variance_conversion never even sees
// this shape: it only fires on an *expression* flowing into a typed slot,
// never on a method declaration's own signature).
//
// Since the returned value already needs to flow through the existing
// covariant-view machinery to become a real Iterable[Base] runtime object,
// the simplest sound fix is to make the override's own *declared* return
// type -- for every purpose this compiler has for it: virtual signature
// emission (S6a), call-site typing, and its own body's return-statement
// checking (S5) -- the base's return type outright. emit_header.cpp then
// naturally renders an identical virtual signature at every level with no
// codegen changes at all, and checker.cpp's pre-existing
// maybe_mark_variance_conversion (run at every return statement via the
// ordinary return_type_stack_ funnel, since return_type_stack_ is seeded
// from this same ResolvedFunction::return_type) wraps the return
// expression's true value into the matching view automatically.
//
// This does trade away a small amount of static precision versus real
// mypy: `child.items()` types as `Iterable[Base]` here even when `child`'s
// static type is exactly `Child`, not the narrower `Iterable[Node]` mypy
// would report -- an accepted, documented simplification rather than the
// substantially larger "two methods under two names, with a static
// devirtualizing short-circuit at every call site that can prove the
// narrower static type" design real covariant-return support would
// otherwise require.
//
// Must run in S4 (interface.cpp), not S5 (checker.cpp): S6a's header
// emission reads S4's ResolvedInterface directly and never waits on S5's
// own output (pipeline.md's stage diagram), so the return-type decision
// has to be finalized before resolve_interface returns.
namespace {

// Why a method cannot stand in for the base method of its name: its parameters do not take every call that one accepts,
// or one of them is narrower than the base's (plan_conversion licenses only the base-to-override direction).
struct OverrideParamMismatch {
    std::string param;
    TypeId base_type;
    TypeId override_type;
    std::string base_class_name;
    std::string problem;  // OverrideBinding::problem, when the parameters themselves do not match up
};

// Phase 1 of override_find_base_method below: walks the base chain purely to *find* the nearest
// same-named, non-generic, non-overloaded declaring method and the substitution (declaring
// class's own type parameters -> concrete args, composed across however many hops) needed to read
// its true signature in `ci`'s own concrete terms -- no comparison happens here. Mirrors
// emit_header.cpp's find_base_method_substituted exactly (this file's own established duplicate,
// not shared -- see override_find_base_method's own header comment), which is why this has to be
// a genuinely separate composing pass rather than comparing at each recursive hop: an intermediate base that is itself still generic and merely
// passes its own type parameter through unresolved (`class IO[T](Writer[T])`, natpy_stdlib's own
// io.py) would otherwise be compared against a concrete override type (`FileIO`'s own
// `write(data: bytes)`) one hop too early, before the outer chain's own substitution
// (`RawIOBase(IOBase[bytes])` -> ... -> `IO[bytes]`) has had a chance to resolve it -- composing
// first and comparing once, after the fact, is what makes that resolve correctly instead of
// spuriously reporting a mismatch between a still-opaque type parameter and a concrete type.
// A method with its own bracketed type parameters (`_Sequence[T].index[U](self, value: U)`,
// natpy_stdlib's own collections/abc.py) can never be virtual in C++ in the first place (a member
// function template constraint -- see this file's own method_is_generic checks elsewhere), so it
// is never a genuine override candidate and is skipped here exactly like an overloaded name is.
const ResolvedFunction* find_declaring_base_method(const ClassInterface& ci, const std::string& name,
                                                   const ClassLookup& lookup, TypeArgs& out_subst,
                                                   const ClassInterface** out_declaring_ci = nullptr) {
    for (const ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = lookup(b.id);
        if (bci == nullptr) continue;
        for (const ResolvedFunction& bm : bci->methods) {
            if (bm.name != name || !bm.overloads.empty() || !bm.type_params.empty()) continue;
            out_subst = bind_type_args(bci->type_params, b.id.args);
            if (out_declaring_ci != nullptr) *out_declaring_ci = bci;
            return &bm;
        }
        if (const ResolvedFunction* found = find_declaring_base_method(*bci, name, lookup, out_subst, out_declaring_ci)) {
            const TypeArgs hop = bind_type_args(bci->type_params, b.id.args);
            for (auto& [_, arg] : out_subst) arg = substitute_type_params(arg, hop);
            return found;
        }
    }
    return nullptr;
}

// The name the source gives a method: a property's accessors are renamed in the outline.
std::string python_method_name(const std::string& name) {
    for (const char* prefix : {"__natpy_get_", "__natpy_set_", "__natpy_del_"}) {
        if (name.rfind(prefix, 0) == 0) return name.substr(std::string(prefix).size());
    }
    return name;
}

// Finds the base method `m` overrides: the nearest one of its name whose every call `m` can take (bind_override), each
// argument being of the parameter's own type or converting to it. `out_mismatch`, when supplied and this
// returns nullptr, says why `m` cannot override the method of that name.
const ResolvedFunction* override_find_base_method(const ClassInterface& ci, const ResolvedFunction& m,
                                                   const ClassLookup& lookup,
                                                   TypeArgs& out_subst,
                                                   std::optional<OverrideParamMismatch>* out_mismatch = nullptr) {
    const ClassInterface* declaring_ci = nullptr;
    const ResolvedFunction* bm =
        is_private_method(m) ? nullptr : find_declaring_base_method(ci, m.name, lookup, out_subst, &declaring_ci);
    if (bm == nullptr) return nullptr;  // no same-named, override-eligible base method at all
    const OverrideBinding binding = bind_override(bm->params, m.params);
    auto mismatch = [&](OverrideParamMismatch why) {
        why.base_class_name = declaring_ci->name;
        if (out_mismatch != nullptr) *out_mismatch = std::move(why);
        return nullptr;
    };
    if (!binding.problem.empty()) return mismatch({{}, {}, {}, {}, binding.problem});
    // A dunder and the forwarder in its base's slot share one C++ name (classes-inheritance.md §5d): a call that names a
    // keyword-only argument has to tell them apart by the arguments before it.
    if (m.name.rfind("__", 0) == 0 && m.name.rfind("__natpy_", 0) != 0) {
        auto split = [](const std::vector<ResolvedParam>& params) {
            std::pair<size_t, std::vector<std::string>> out;
            for (const ResolvedParam& p : params) {
                if (p.kind == natpy::frontend::ParamKind::KeywordOnly) out.second.push_back(p.name);
                else ++out.first;
            }
            return out;
        };
        const auto base = split(bm->params);
        const auto own = split(m.params);
        if (!base.second.empty() && base.first == own.first && base.second != own.second) {
            return mismatch({{}, {}, {}, {}, "changes its keyword-only parameters, which a dunder method cannot"});
        }
    }
    std::optional<OverrideParamMismatch> unsound;
    auto converts = [&](const ResolvedParam& bp, const ResolvedParam& p) {
        const ResolvedType from =
            substitute_type_params(bp.variadic_element_type.value_or(bp.type), out_subst, classified_by(lookup));
        const TypeId& to = p.variadic_element_type.has_value() ? p.variadic_element_type->id : p.type.id;
        if (from.id == to || unsound.has_value()) return;
        if (bp.kind == natpy::frontend::ParamKind::KwArg) {  // both take the same dict, which is invariant
            unsound = OverrideParamMismatch{{}, {}, {}, {}, "collects '**" + p.name + "' as '" + type_id_display(to, true) +
                                                                "', not as the base's '" + type_id_display(from.id, true) + "'"};
        } else if (!plan_conversion(from.id, to, lookup).has_value()) {
            unsound = OverrideParamMismatch{p.name, from.id, to, {}, {}};
        }
    };
    for (size_t i = 0; i < m.params.size(); ++i) {
        const OverrideBinding::Param& bound = binding.params[i];
        if (bound.source == OverrideBinding::Source::Argument) {
            converts(bm->params[bound.base_index], m.params[i]);
        } else if (bound.source == OverrideBinding::Source::Collect) {
            for (size_t c : binding.collected) converts(bm->params[c], m.params[i]);
            if (binding.base_vararg.has_value()) converts(bm->params[*binding.base_vararg], m.params[i]);
        }
    }
    if (unsound.has_value()) return mismatch(*unsound);
    return bm;
}

}  // namespace

// ---- structural `Iterable[T]` conformance, made genuinely nominal at S4 ----
//
// Real CPython recognizes `Iterable` *structurally*:
// `collections.abc.Iterable.__subclasshook__` treats any class providing
// `__iter__` as a virtual subclass, with no explicit base needed. NatPy's
// own `_Iterable[T]` is nominally-dispatched like every other interface
// (classes-inheritance.md), so a class with a bare `__iter__` and
// deliberately no `Iterable[T]` base would otherwise never satisfy an
// `Iterable[T]`-typed slot at all, even though a plain `for x in obj`
// over it always worked fine (control-flow.md's
// `for`-loop desugaring calls `__iter__`/`__next__` directly on the object's
// own concrete type, never through this interface).
//
// Since `_Iterable[T]`'s entire abstract surface is the single method
// `__iter__() -> Iterator[T]` (unlike `_Iterator[T]`, whose extra
// `__next__`/`__value__` split -- NatPy's own two-method iterator protocol,
// not CPython's single `__next__` that returns-or-raises -- has no direct
// CPython-structural equivalent, so scope stays `_Iterable`-only), a class
// that already defines exactly that method soundly and automatically gets a
// real `_Iterable[T]` base here -- ordinary C++ interface inheritance, not a
// wrapper/view -- turning genuine structural conformance into a genuine
// nominal one before any nominal-relationship check anywhere else in the
// compiler (checker.cpp's `find_base_instantiation`, this file's own
// `resolve_override_covariant_returns` below) ever runs, so all of them
// "just work" against a structurally-Iterable class with no special-casing
// anywhere else. A class whose `__iter__` returns something that does NOT
// resolve to exactly this `Iterator[T]` shape is left alone -- checker.cpp's
// `maybe_mark_variance_conversion`/`structural_iterable_conformance_violation`
// still catches that remaining case with a clear diagnostic instead of a
// silent fallthrough.
namespace {
void synthesize_structural_iterable_bases(const std::string& module_dotted_name,
                                          std::map<std::string, ClassInterface>& classes,
                                          const std::map<std::string, ResolvedInterface>& already_resolved_imports,
                                          DiagnosticSink& diagnostics) {
    const ClassLookup lookup = lookup_among(module_dotted_name, classes, already_resolved_imports);
    for (auto& [cls_name, ci] : classes) {
        (void)cls_name;
        if (ci.is_protocol || ci.is_value_type) continue;  // neither can carry a real interface base
        const ResolvedFunction* iter_method = nullptr;
        for (const ResolvedFunction& m : ci.methods) {
            if (m.name == "__iter__") {
                iter_method = &m;
                break;
            }
        }
        if (iter_method == nullptr) continue;
        const std::vector<ResolvedParam>& params = iter_method->params;
        const TypeId& ret = iter_method->return_type.id;
        if (ret.module != "builtins" || ret.name != "_Iterator" || !params.empty() || ret.args.empty()) continue;
        if (find_base_instantiation(lookup, ci.id, "builtins", "_Iterable").has_value()) {
            continue;  // already nominally Iterable (directly, or via _Iterator/list/etc.)
        }
        ResolvedBase synthetic;
        synthetic.id = TypeId{"builtins", "_Iterable", {ret.args[0]}};
        synthetic.category = TypeCategory::Interface;
        ci.bases.push_back(std::move(synthetic));
    }
}

// Whether `m` can fill the slot `slot` of a Protocol exactly as it is written: anything less than the same signature
// would need an adapter, or would make an error of a class that never mentions the protocol.
bool fills_protocol_slot(const ResolvedFunction& m, const ResolvedFunction& slot) {
    const auto plain = [](const ResolvedFunction& f) {
        return !f.is_static && !f.is_classmethod && f.overloads.empty() && f.type_params.empty() &&
               std::none_of(f.params.begin(), f.params.end(), [](const ResolvedParam& p) {
                   return p.has_default || p.kind != natpy::frontend::ParamKind::PositionalOrKeyword;
               });
    };
    if (!plain(m) || !plain(slot) || (slot.is_generator && !m.is_generator) || slot.is_async != m.is_async ||
        m.params.size() != slot.params.size() || m.returns_none != slot.returns_none ||
        !(m.return_type.id == slot.return_type.id)) {
        return false;
    }
    for (size_t i = 0; i < m.params.size(); ++i) {
        if (!(m.params[i].type.id == slot.params[i].type.id) || m.params[i].name != slot.params[i].name) return false;
    }
    return true;
}

// CPython's `isinstance(x, P)` of a `@runtime_checkable` Protocol asks whether `x` has the members of `P`; NTI asks what
// its class derives from (runtime-type-info.md). A class that has them, its own or inherited, is therefore given `P` as a
// base, when `P` is this module's or of one it imports, and declares only methods. check_protocol_tests reports a test
// that would still miss a class.
void derive_from_runtime_checkable_protocols(const ModuleOutline& outline, std::map<std::string, ClassInterface>& classes,
                                             const std::map<std::string, ResolvedInterface>& imports) {
    const ClassLookup lookup = lookup_among(outline.dotted_name, classes, imports);
    std::vector<const ClassInterface*> protocols;
    const auto collect = [&](const std::map<std::string, ClassInterface>& from) {
        for (const auto& [_, ci] : from) {
            if (ci.is_protocol && ci.is_runtime_checkable && ci.type_params.empty() && ci.bases.empty() &&
                ci.fields.empty() && ci.properties.empty() && !ci.methods.empty()) {
                protocols.push_back(&ci);
            }
        }
    };
    collect(classes);
    std::set<std::string> imported;
    for (const natpy::frontend::ImportDecl& imp : outline.imports) {
        if (imported.insert(imp.module).second) collect(imports.at(imp.module).classes);
    }
    for (const ClassInterface* proto : protocols) {
        std::vector<ClassInterface*> conforming;
        for (auto& [_, ci] : classes) {
            if (ci.is_protocol || ci.is_value_type ||
                find_base_instantiation(lookup, ci.id, proto->id.module, proto->id.name).has_value()) {
                continue;
            }
            const bool conforms = std::all_of(proto->methods.begin(), proto->methods.end(), [&](const ResolvedFunction& slot) {
                const std::vector<TypeId> mro = class_mro(ci.id, lookup);
                for (const TypeId& id : mro) {
                    const ClassInterface* owner = lookup(id);
                    if (owner == nullptr) continue;
                    for (const ResolvedFunction& m : owner->methods) {
                        if (m.name == slot.name) return fills_protocol_slot(m, slot);
                    }
                }
                return false;
            });
            if (conforms) conforming.push_back(&ci);
        }
        // A class whose base conforms has the protocol through it.
        std::vector<ClassInterface*> roots;
        for (ClassInterface* ci : conforming) {
            const std::vector<TypeId> mro = class_mro(ci->id, lookup);
            if (std::none_of(conforming.begin(), conforming.end(), [&](const ClassInterface* c) {
                    return c != ci && std::any_of(mro.begin(), mro.end(), [&](const TypeId& id) {
                        return id.module == c->id.module && id.name == c->id.name;
                    });
                })) {
                roots.push_back(ci);
            }
        }
        for (ClassInterface* ci : roots) {
            ResolvedBase base;
            base.id = proto->id;
            base.category = TypeCategory::Interface;
            ci->bases.push_back(std::move(base));
        }
    }
}

// `id` (with its nullability) spelled so that two annotations whose C++ types may be the same type on some target
// spell the same: a scalar becomes the family of C++ types it may be (assign_overload_cpp_names).
std::string cpp_identity_key(const TypeId& id, bool nullable) {
    static const std::map<std::pair<std::string, std::string>, std::string> kFamilies = {
        {{"", "float"}, "f64"},
        {{"cython", "double"}, "f64"},
        {{"", "int"}, "i64"},
        {{"cython.libc.stdint", "int64_t"}, "i64"},
        {{"cython", "longlong"}, "i64"},
        {{"cython", "long"}, "i64"},  // `long` is int64_t on LP64 Linux
        {{"cython.libc.stdint", "uint64_t"}, "u64"},
        {{"cython", "ulonglong"}, "u64"},
        {{"cython", "ulong"}, "u64"},
        {{"cython", "size_t"}, "u64"},
        {{"cython", "int"}, "i32"},
        {{"cython.libc.stdint", "int32_t"}, "i32"},
        {{"cython", "short"}, "i16"},
        {{"cython.libc.stdint", "int16_t"}, "i16"},
        {{"", "bool"}, "bool"},
        {{"cython", "bint"}, "bool"},
    };
    std::string module = id.module == "builtins" ? std::string() : id.module;
    auto it = kFamilies.find({module, id.name});
    std::string out = it != kFamilies.end() ? "%" + it->second : module + "." + id.name;
    if (!id.args.empty()) {
        out += "[";
        for (const TypeId& a : id.args) out += cpp_identity_key(a, a.nullable) + ",";
        out += "]";
    }
    if (nullable) out += "?";
    return out;
}

// Whether `id` is `exception`, one of the exceptions the runtime itself defines, or derives from it.
bool is_exception_below(const TypeId& id, const std::string& exception, const ClassLookup& lookup) {
    if (id.module.empty() && is_builtin_exception_name(id.name)) {
        return id.name == exception || (id.name != "Exception" && is_exception_below({"", builtin_exception_base_name(id.name), {}}, exception, lookup));
    }
    const ClassInterface* ci = lookup(id);
    return ci != nullptr && std::any_of(ci->bases.begin(), ci->bases.end(), [&](const ResolvedBase& b) {
        return is_exception_below(b.id, exception, lookup);
    });
}

// Why `list[Node]` is no `list[Base]`: the first type argument that differs at an invariant type parameter.
std::string invariance_hint(const TypeId& have, const TypeId& want, const ClassLookup& lookup) {
    const std::optional<TypeId> matching = find_base_instantiation(lookup, have, want.module, want.name);
    const ClassInterface* ci = lookup(want);
    if (!matching.has_value() || ci == nullptr) return "";
    if (matching->args.size() != want.args.size()) return "";  // `class Numbers(Iterable)`, which has its own diagnostic
    for (size_t i = 0; i < want.args.size(); ++i) {
        if (matching->args[i] == want.args[i] || ci->type_params[i].variance != Variance::Invariant) continue;
        return " -- type parameter '" + ci->type_params[i].name + "' of '" + ci->name + "' is invariant";
    }
    return "";
}

// Whether a method of `ci` declared to return `have` can override one that returns `want`: every value of the first is,
// or converts to, one of the second (classes-inheritance.md §5c).
bool returns_as(const TypeId& have, const TypeId& want, const ClassInterface& ci, const ClassLookup& lookup) {
    if (have.nullable && !want.nullable) return false;
    if (want.module.empty() && is_builtin_exception_name(want.name)) return is_exception_below(have, want.name, lookup);
    if (is_native_cpp_module(have.module) || is_native_cpp_module(want.module)) {
        return cpp_identity_key(have, false) == cpp_identity_key(want, false);
    }
    if (have.name == "type" && want.name == "type") {
        return want.args.empty() || (!have.args.empty() && returns_as(have.args[0], want.args[0], ci, lookup));
    }
    if (have.module == "builtins" && have.name == "range") return returns_as({"builtins", "list", {{"", "int", {}}}}, want, ci, lookup);
    const TypeParamBoundLookup bound_of = [&](const std::string& name) -> const ResolvedType* {
        for (const ResolvedTypeParam& tp : ci.type_params) {
            if (tp.name == name && tp.bound.has_value()) return &*tp.bound;
        }
        return nullptr;
    };
    return plan_conversion(have, want, lookup, bound_of).has_value();
}
}  // namespace

// Run once per module, right after infer_module_type_param_variance -- both
// need every class's method list fully resolved first, and this one
// additionally needs every class's own type-parameter variance already
// inferred (the licensing table below reads `iface->type_params[i].
// variance`).
void resolve_override_covariant_returns(const std::string& module_dotted_name,
                                        std::map<std::string, ClassInterface>& classes,
                                        const std::map<std::string, ResolvedInterface>& already_resolved_imports,
                                        DiagnosticSink& diagnostics) {
    const ClassLookup lookup = lookup_among(module_dotted_name, classes, already_resolved_imports);
    for (auto& [cls_name, ci] : classes) {
        (void)cls_name;
        for (ResolvedFunction& m : ci.methods) {
            if (m.name == "__init__" || m.is_static || m.is_classmethod) continue;
            if (!m.overloads.empty()) continue;  // @overload's own signatures are a separate concern
            TypeArgs subst;
            const ResolvedFunction* base_m = override_find_base_method(ci, m, lookup, subst);
            if (base_m == nullptr) continue;                     // not an override at all
            // A generator's slot holds the coroutine itself, which no other iterator converts to.
            if (base_m->is_generator && !m.is_generator) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "'" + ci.name + "." + m.name +
                                             "' overrides a generator method and must be a generator too "
                                             "(`yield from` the iterator it returns)",
                                         m.span);
                continue;
            }
            // `await base.m()` runs the body of `m`, which only another `async def` has.
            if (base_m->is_async && !m.is_async) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "'" + ci.name + "." + m.name +
                                             "' overrides an async method and must be an 'async def' too (async.md §3)",
                                         m.span);
                continue;
            }
            // A call through the base's `-> NoReturn` is taken never to complete (definite assignment): an override
            // must keep that promise -- NoReturn is the bottom type, so nothing else is a subtype of it.
            if (base_m->is_noreturn && !m.is_noreturn) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "'" + ci.name + "." + m.name +
                                             "' overrides a method declared NoReturn and must be declared NoReturn too",
                                         m.span);
                continue;
            }
            if (base_m->returns_none || m.returns_none) continue;  // nothing to vary / a real mismatch elsewhere
            ResolvedType base_return = substitute_type_params(base_m->return_type, subst, classified_by(lookup));
            if (base_return.id == m.return_type.id) continue;  // already identical -- nothing to do
            if (base_m->is_async && !base_m->is_async_generator && !m.is_async_generator) {
                // What an `await` of each gives is compared, and a narrower one has a slot of its own.
                const TypeId& have = m.return_type.id.args[0];
                const TypeId& want = base_return.id.args[0];
                const bool none_differs = have.name == "_NoneType" || want.name == "_NoneType";
                if (none_differs || !ci.type_params.empty() || !returns_as(have, want, ci, lookup)) {
                    diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                             "'" + ci.name + "." + m.name + "' overrides an async method that returns '" +
                                                 type_id_display(want, true) + "' and cannot return '" + type_id_display(have, true) +
                                                 "'" + (ci.type_params.empty() ? invariance_hint(have, want, lookup)
                                                                               : " in a generic class; declare the base's type") +
                                                 " (async.md §3)",
                                             m.span);
                }
                continue;
            }
            const TypeId& have = m.return_type.id;
            const TypeId& want = base_return.id;
            const ClassInterface* returned = lookup(have);
            if (returned != nullptr && returned->type_params.size() != have.args.size()) continue;  // `list[Unknown]`, reported
            if (!returns_as(have, want, ci, lookup)) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "'" + ci.name + "." + m.name + "' overrides a method that returns '" +
                                             type_id_display(want, true) + "' and cannot return '" +
                                             type_id_display(have, true) + "'" +
                                             invariance_hint(have, want, lookup),
                                         m.span);
                continue;
            }
            // A generator's body is typed by its element type, so it can take the base's return type where a hidden slot
            // cannot give it a narrower one (classes-inheritance.md §5c).
            auto return_as_base = [&] {
                m.return_type = base_return;
                if (!m.suspends() || base_return.id.args.size() != 1) return;
                ResolvedType item{TypeId{"", "T", {}, /*is_type_param=*/true}, TypeCategory::Reference};
                item.is_type_param = true;
                m.element_type = substitute_type_params(item, {{"T", base_return.id.args[0]}}, classified_by(lookup));
            };
            const bool slot_differs = want.args.empty() || want.module != have.module || want.name != have.name;
            const bool has_keyword_only = std::any_of(m.params.begin(), m.params.end(), [](const ResolvedParam& p) {
                return p.kind == natpy::frontend::ParamKind::KeywordOnly;
            });
            if (m.is_generator && slot_differs && (!ci.type_params.empty() || has_keyword_only)) {
                return_as_base();
                continue;
            }
            if (!ci.type_params.empty() && slot_differs && !have.is_type_param) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "'" + ci.name + "." + m.name + "' cannot narrow the return type '" +
                                             type_id_display(want, true) + "' of the method it overrides to '" +
                                             type_id_display(have, true) + "': '" + ci.name +
                                             "' is generic (classes-inheritance.md §5c); declare the base's type",
                                         m.span);
                continue;
            }
            // Two instantiations of one class are unrelated in C++; any other difference is a covariant return there, or
            // a forwarder converts it.
            const std::optional<TypeId> matching = find_base_instantiation(lookup, have, want.module, want.name);
            if (!matching.has_value() || matching->args == want.args || lookup(want) == nullptr) continue;
            return_as_base();  // codegen and every downstream S5 check now agree with the base
        }
    }
}

// Rejects a method that cannot take every call the base method it overrides accepts (classes-inheritance.md §5d).
void check_override_params(const std::string& module_dotted_name,
                                     std::map<std::string, ClassInterface>& classes,
                                     const std::map<std::string, ResolvedInterface>& already_resolved_imports,
                                     DiagnosticSink& diagnostics) {
    const ClassLookup lookup = lookup_among(module_dotted_name, classes, already_resolved_imports);
    for (auto& [cls_name, ci] : classes) {
        (void)cls_name;
        for (ResolvedFunction& m : ci.methods) {
            if (m.name == "__init__" || m.is_static || m.is_classmethod) continue;
            if (m.name == "__post_init__" || !m.type_params.empty()) continue;
            if (!m.overloads.empty()) continue;  // @overload's own signatures are a separate concern
            for (const ResolvedBase& b : ci.bases) {
                ClassInterface through;
                through.bases = {b};
                TypeArgs subst;
                std::optional<OverrideParamMismatch> mismatch;
                override_find_base_method(through, m, lookup, subst, &mismatch);
                if (mismatch.has_value()) {
                    const std::string method = "'" + ci.name + "." + python_method_name(m.name) + "' overrides '" +
                                               mismatch->base_class_name + "." + python_method_name(m.name) + "'";
                    diagnostics.emplace_back(
                        Severity::Error, Stage::Resolve,
                        !mismatch->problem.empty()
                            ? method + " and " + mismatch->problem + ": a call through '" + mismatch->base_class_name +
                                  "' could not reach it"
                            : method + " with an incompatible parameter '" + mismatch->param + "': '" +
                                  type_id_display(mismatch->override_type, true) + "' is narrower than '" +
                                  type_id_display(mismatch->base_type, true) +
                                  "' -- an override's own parameter type may only be identical to or *wider* than the "
                                  "base's (generic-variance.md §8), since a caller reaching this method through the "
                                  "base's own (narrower) contract may pass exactly the base's type",
                        m.span);
                    break;
                }
            }
        }
    }
}

// Rejects two unrelated bases whose methods of one name one object cannot have both: where the class declares none itself,
// the first one's has to take the calls of the others (classes-inheritance.md §1b); and two C++ virtual functions of the
// same parameters cannot return different types.
void check_methods_of_two_bases(const std::string& module_dotted_name, std::map<std::string, ClassInterface>& classes,
                                const std::map<std::string, ResolvedInterface>& already_resolved_imports,
                                DiagnosticSink& diagnostics) {
    const ClassLookup lookup = lookup_among(module_dotted_name, classes, already_resolved_imports);
    // `name` as each class of the base chain that declares it does, in the terms of the class at its bottom.
    using Declared = std::map<const ClassInterface*, ResolvedFunction>;
    std::function<void(const ClassInterface&, const TypeArgs&, const std::string&, Declared&)> collect =
        [&](const ClassInterface& ci, const TypeArgs& subst, const std::string& name, Declared& out) {
            for (const ResolvedBase& b : ci.bases) {
                const ClassInterface* bci = lookup(b.id);
                if (bci == nullptr) continue;
                const TypeArgs hop = bind_type_args(bci->type_params, substitute_type_params(b.id, subst).args);
                for (const ResolvedFunction& m : bci->methods) {
                    if (m.name != name) continue;
                    ResolvedFunction seen = m;
                    for (ResolvedParam& p : seen.params) p.type = substitute_type_params(p.type, hop, classified_by(lookup));
                    seen.return_type = substitute_type_params(m.return_type, hop, classified_by(lookup));
                    out.emplace(bci, std::move(seen));
                }
                collect(*bci, hop, name, out);
            }
        };
    auto same_params = [](const ResolvedFunction& a, const ResolvedFunction& b) {
        if (a.params.size() != b.params.size()) return false;
        for (size_t i = 0; i < a.params.size(); ++i) {
            if (a.params[i].type.id != b.params[i].type.id || a.params[i].kind != b.params[i].kind) return false;
        }
        return true;
    };
    for (auto& [cls_name, ci] : classes) {
        if (ci.is_value_type || ci.bases.size() < 2) continue;
        struct Attribute {
            const ClassInterface* owner;
            bool is_property;
        };
        std::map<std::string, Attribute> attributes;
        for (const TypeId& id : class_mro(ci.id, lookup)) {
            const ClassInterface* c = lookup(id);
            if (c == nullptr) continue;
            std::vector<std::pair<std::string, bool>> own;
            for (const std::vector<ResolvedField>* fields : {&c->class_constants, &c->class_vars, &c->fields}) {
                for (const ResolvedField& f : *fields) own.emplace_back(f.name, false);
            }
            for (const PropertyInfo& p : c->properties) own.emplace_back(p.name, true);
            for (const auto& [name, is_property] : own) {
                auto [it, fresh] = attributes.emplace(name, Attribute{c, is_property});
                const ClassInterface* first = it->second.owner;
                // Two properties are two methods, below.
                if (fresh || first == &ci || (is_property && it->second.is_property)) continue;
                const std::vector<TypeId> above = class_mro(first->id, lookup);
                if (std::any_of(above.begin(), above.end(), [&](const TypeId& a) { return a.module == c->id.module && a.name == c->id.name; })) {
                    continue;
                }
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "class '" + ci.name + "' has the attribute '" + name + "' from both '" + first->name +
                                             "' and '" + c->name + "': a read through a '" + c->name +
                                             "' would not see the first one's (classes-inheritance.md §1b)",
                                         ci.span);
            }
        }
        ClassInterface bases_only;  // its choices are those `ci` would have without its own methods
        bases_only.id = ci.id;
        bases_only.bases = ci.bases;
        const ClassLookup without_own = [&](const TypeId& id) { return id == ci.id ? &bases_only : lookup(id); };
        for (const InheritedChoice& choice : inherited_choices(bases_only, without_own)) {
            if (choice.name == "__init__") continue;
            const ResolvedFunction* own = nullptr;
            for (const ResolvedFunction& m : ci.methods) {
                if (m.name == choice.name) own = &m;
            }
            Declared declared;
            collect(ci, {}, choice.name, declared);
            const ResolvedFunction& first = declared.at(choice.owner);
            const std::string name = python_method_name(choice.name);
            for (const ClassInterface* other : choice.others) {
                const ResolvedFunction& second = declared.at(other);
                const bool first_static = first.is_static || first.is_classmethod;
                const bool second_static = second.is_static || second.is_classmethod;
                std::string why;
                if (first_static != second_static) {
                    why = "one is an instance method and the other a static or class method";
                } else if (first_static) {
                    continue;
                } else if (!first.type_params.empty() || !second.type_params.empty() || !first.overloads.empty() ||
                           !second.overloads.empty()) {
                    if (own != nullptr) continue;
                    why = "a call through '" + other->name + "' could not reach the first, since one is generic or overloaded";
                } else if (first.is_generator != second.is_generator) {
                    why = "only one of them is a generator";
                } else if (first.is_async != second.is_async) {
                    why = "only one of them is an 'async def'";
                } else if (same_params(first, second) &&
                           (first.returns_none != second.returns_none ||
                            (!first.returns_none && first.return_type.id != second.return_type.id))) {
                    why = "they take the same arguments and return different types ('" +
                          (first.returns_none ? std::string("None") : type_id_display(first.return_type.id, true)) + "' and '" +
                          (second.returns_none ? std::string("None") : type_id_display(second.return_type.id, true)) + "')";
                } else if (own == nullptr) {
                    const OverrideBinding binding = bind_override(second.params, first.params);
                    why = binding.problem;
                    for (size_t i = 0; why.empty() && i < first.params.size(); ++i) {
                        if (binding.params[i].source != OverrideBinding::Source::Argument) continue;
                        const ResolvedParam& given = second.params[binding.params[i].base_index];
                        if (!plan_conversion(given.type.id, first.params[i].type.id, lookup).has_value()) {
                            why = "the first does not take the second's '" + given.name + "'";
                        }
                    }
                    if (why.empty() && first.returns_none != second.returns_none) why = "only one returns a value";
                    if (why.empty() && !first.returns_none &&
                        !plan_conversion(first.return_type.id, second.return_type.id, lookup).has_value()) {
                        why = "the first does not return what the second does";
                    }
                    if (!why.empty() && !binding.problem.empty()) why = "the first " + why;
                }
                if (why.empty()) continue;
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "class '" + ci.name + "' has '" + name + "' from both '" + choice.owner->name +
                                             "' and '" + other->name + "', and " + why + " (classes-inheritance.md §1b)",
                                         own != nullptr ? own->span : ci.span);
            }
        }
    }
}

// Rejects classes that C++ cannot order: each has to be defined before the next, by deriving from it or naming its
// `type[...]` (classes_named_as_type), all the way round.
void check_type_value_cycles(const std::string& module, const std::map<std::string, ClassInterface>& classes,
                             DiagnosticSink& diagnostics) {
    std::map<std::string, std::set<std::string>> before;
    for (const auto& [name, ci] : classes) {
        std::set<std::string>& deps = before[name];
        deps = classes_named_as_type(ci, module);
        deps.erase(name);  // a class may name its own
        for (const ResolvedBase& b : ci.bases) {
            if (b.id.module == module) deps.insert(b.id.name);
        }
    }
    for (const auto& [name, ci] : classes) {
        for (const std::string& named : classes_named_as_type(ci, module)) {
            if (named == name) continue;
            std::set<std::string> reached{named};
            std::vector<std::string> pending{named};
            while (!pending.empty() && reached.count(name) == 0) {
                const std::string cur = pending.back();
                pending.pop_back();
                for (const std::string& d : before.at(cur)) {
                    if (reached.insert(d).second) pending.push_back(d);
                }
            }
            if (reached.count(name) == 0) continue;
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "class '" + name + "' names 'type[" + named + "]' in a field or signature, and '" + named +
                                         "' needs '" + name + "' to be defined first (it derives from it, or names its "
                                         "'type[...]'): declare it as 'type' here, or as 'type[...]' of a common base",
                                     ci.span);
        }
    }
}

// Resolves each of a class's/function's own PEP 695 bracketed type
// parameters (generics.md's "Resolved" section: bounded/defaulted type
// parameters). A bound is resolved exactly like any other outline type
// expression, via the same TypeResolver/resolver_.resolve(...) machinery
// used for every other annotation in this file. A bound naming a real
// class/interface resolves normally and its ResolvedType is kept
// (`ResolvedTypeParam::bound`) -- emit_header.cpp turns that into a genuine
// `std::derived_from<T, Bound>` C++20 constraint. A bound naming an
// abstract protocol-style name with no backing NatPy class anywhere in the
// program is expected not to resolve -- that failure is swallowed here (a
// throwaway diagnostic sink) rather than surfaced as "unresolved type name",
// and simply leaves `bound` unset, which codegen treats as "no constraint"
// (the type parameter stays unbounded at the C++ level). A default value is
// expected to always resolve to a real concrete type (`T = int`), so its
// resolution diagnostics DO propagate to the caller's real sink.
std::vector<ResolvedTypeParam> resolve_type_params(const std::vector<natpy::frontend::TypeParamInfo>& type_params,
                                                    TypeResolver& resolver, DiagnosticSink& diagnostics) {
    std::vector<ResolvedTypeParam> out;
    out.reserve(type_params.size());
    for (const auto& tp : type_params) {
        ResolvedTypeParam rtp;
        rtp.name = tp.name;
        // rtp.variance starts Invariant (the struct default) and is later
        // overwritten by infer_module_type_param_variance, once every class
        // in the module has a fully resolved method/field list to infer
        // from -- resolve_type_params itself runs too early (mid-class-
        // resolution) to see the owning class's own body yet.
        if (tp.bound != nullptr) {
            if (tp.bound->kind() == "Name") {
                rtp.bound_name = tp.bound->string_field("id");
            }
            DiagnosticSink throwaway;
            rtp.bound = resolver.resolve(tp.bound, throwaway);
        }
        // A constraint set's members are the admissible concrete type
        // arguments themselves (generics.md §6), so unlike a bound each one
        // must resolve, and a failure is a real diagnostic.
        for (const natpy::frontend::TypeExpr& c : tp.constraints) {
            std::optional<ResolvedType> resolved = resolver.resolve(c, diagnostics);
            if (resolved.has_value()) rtp.constraints.push_back(std::move(*resolved));
        }
        if (tp.default_value != nullptr) {
            rtp.default_value = resolver.resolve(tp.default_value, diagnostics);
            if (rtp.default_value.has_value() && rtp.default_value->is_none_marker) {  // as `Future[None]` has it
                rtp.default_value = ResolvedType{};
                rtp.default_value->id = TypeId{"builtins", "_NoneType", {}};
                rtp.default_value->category = TypeCategory::Value;
            }
        }
        out.push_back(std::move(rtp));
    }
    return out;
}

// The dunders whose overloads a caller reaches through overload-aware
// dispatch: the binary arithmetic/bitwise operators and `divmod()` (forward
// and reflected), resolved per operand type by checker.cpp's
// type_of_binop_core. Every other
// dunder is reached by a protocol path that binds one fixed signature
// (`len()`, `hash()`, `for`, subscripting, construction, ...).
bool is_overloadable_dunder(const std::string& name) {
    static const std::set<std::string> known = {
        "__add__",  "__radd__",  "__sub__",      "__rsub__",      "__mul__",     "__rmul__",
        "__truediv__", "__rtruediv__", "__floordiv__", "__rfloordiv__", "__mod__", "__rmod__",
        "__pow__",  "__rpow__",  "__matmul__",   "__rmatmul__",   "__and__",     "__rand__",
        "__or__",   "__ror__",   "__xor__",      "__rxor__",      "__lshift__",  "__rlshift__",
        "__rshift__", "__rrshift__", "__divmod__", "__rdivmod__",
        // Item-access dunders and __init__ (unions.md / functions-and-calls.md
        // §11): a container's `__getitem__`/`__setitem__`/`__delitem__` and a
        // class's `__init__` legitimately take a key/value/argument union
        // (e.g. `list.__setitem__`'s `SupportsIndex` vs `slice` key), so both
        // explicit `@overload` and union-param expansion may target them.
        "__getitem__", "__setitem__", "__delitem__", "__init__",
    };
    return known.count(name) != 0;
}

ResolvedFunction resolve_function(const FunctionSig& fn, bool is_method, TypeResolver& resolver,
                                   DiagnosticSink& diagnostics);

// Whether `id` names a `cython.*` type, at any depth (`list[cython.float]`): a value of it only exists in NatPy, so
// CPython never makes a call that binds it.
bool names_native_type(const TypeId& id) {
    if (is_virtual_module(id.module)) return true;
    for (const TypeId& a : id.args) {
        if (names_native_type(a)) return true;
    }
    return false;
}

// Resolves one `@overload` stub of `impl_sig` (functions-and-calls.md §11).
// An overload is compiled from the implementation's own body, so it must
// declare the implementation's parameter list -- same names, kinds and
// order; only the annotations differ -- and it takes the implementation's
// default for every parameter the stub marks optional. nullopt (with a
// diagnostic) for a stub this lowering cannot compile.
std::optional<ResolvedFunction> resolve_overload(const FunctionSig& impl_sig, const ResolvedFunction& impl,
                                                  const FunctionSig& stub, bool is_method, TypeResolver& resolver,
                                                  DiagnosticSink& diagnostics) {
    auto reject = [&](const std::string& why) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "@overload of '" + python_method_name(impl_sig.name) + "' is not supported: " + why, stub.span);
        return std::nullopt;
    };
    bool is_dunder = impl_sig.name.size() > 4 && impl_sig.name.rfind("__", 0) == 0 &&
                     impl_sig.name.compare(impl_sig.name.size() - 2, 2, "__") == 0;
    if (is_dunder && !is_overloadable_dunder(impl_sig.name)) {
        return reject("only the binary operator dunders (and ordinary methods, functions, and the item-access/"
                      "__init__ dunders) can be overloaded");
    }
    if (impl_sig.property_kind != PropertyKind::None) {  // its stubs share its accessor name, so its kind
        return reject("a property accessor cannot be overloaded");
    }
    if (impl_sig.is_generator) return reject("a generator cannot be overloaded");
    if (!impl_sig.decorator_apps.empty() || !stub.decorator_apps.empty()) {
        return reject("a function with a user-defined decorator cannot be overloaded");
    }
    if (!impl_sig.type_params.empty() || !stub.type_params.empty()) {
        return reject("a generic function (with its own type parameters) cannot be overloaded");
    }
    if (stub.is_static != impl_sig.is_static || stub.is_classmethod != impl_sig.is_classmethod) {
        return reject("every overload must agree with the implementation on @staticmethod/@classmethod");
    }
    ResolvedFunction ov = resolve_function(stub, is_method, resolver, diagnostics);
    for (const ResolvedParam& p : ov.params) {
        if (p.alternatives.size() >= 2) {
            return reject("an @overload signature names one type per parameter (unions.md)");
        }
    }
    if (stub.has_own_body) {
        bool native = false;
        for (const ResolvedParam& p : ov.params) native = native || names_native_type(p.type.id);
        if (!native) {
            return reject("only an overload whose parameters name a 'cython.*' type may have a body of its own: CPython "
                          "never runs an @overload's body, so every call it can make must run the implementation's "
                          "(functions-and-calls.md §11a)");
        }
        if (stub.is_inline) {
            return reject("@__inline__ goes on the implementation, which makes every overload inline, its own bodies "
                          "included");
        }
    }
    if (ov.params.size() != impl.params.size()) {
        return reject("each overload must declare the implementation's parameters (NatPy compiles every overload "
                      "from the implementation's body)");
    }
    for (size_t i = 0; i < ov.params.size(); ++i) {
        ResolvedParam& p = ov.params[i];
        const ResolvedParam& ip = impl.params[i];
        if (p.kind != ip.kind) {
            return reject("parameter '" + p.name + "' and the implementation's parameter '" + ip.name +
                          "' do not both take an argument by position, by keyword, or collected");
        }
        if (p.name != ip.name) {
            return reject("parameter '" + p.name + "' does not match the implementation's parameter '" + ip.name +
                          "' (NatPy compiles every overload from the implementation's body)");
        }
        if (p.has_default && !ip.has_default) {
            return reject("parameter '" + p.name + "' is optional here but has no default in the implementation");
        }
        if (p.kind == natpy::frontend::ParamKind::KeywordOnly) {
            // Keyword-only parameters lower to one bundle struct per function name
            // (type_mapping.h), which the overloads' differing parameter types cannot share.
            return reject("keyword-only parameter '" + p.name + "' in an overloaded signature");
        }
        p.default_expr = p.has_default ? ip.default_expr : nullptr;
        if (!stub.has_own_body) {
            // A body of its own is checked against its own annotations and rebinds its own parameters.
            p.annotation = ip.annotation;
            p.is_reassigned_in_body = ip.is_reassigned_in_body;
            p.is_mutated_in_body = ip.is_mutated_in_body;
        }
        p.should_hoist_default = hoists_default(p);
    }
    ov.name = impl.name;
    ov.is_overload = true;
    ov.is_inline = impl.is_inline;
    if (!stub.has_own_body) {
        // An overload with a body of its own keeps its own `@__noexcept__` (resolve_function read it off the stub).
        ov.noexcept_spec = impl.noexcept_spec;
        ov.nothrow = impl.nothrow;
    }
    ov.is_final = impl.is_final;
    return ov;
}

// The overloads of `rf` whose C++ parameter types may be another overload's (functions-and-calls.md §11a): C++ tells
// overloads apart by parameter types alone, and a native scalar may be the very C++ type of a Python one or of another
// native scalar -- `cython.double` and `float` are both `double`, `cython.longlong` and `int` both `int64_t` on some
// targets. Within each group of such overloads the first one that names no `cython.*` type (else the first one)
// keeps the function's name, and every other is emitted as `<name>__natpy_overload_<index>`. The grouping is a
// conservative, target-independent approximation, so the emitted names do not depend on the target. A method's C++
// overloads are reached through virtual dispatch, member pointers and operators, which have no second name, so a
// colliding method is an error instead.
void assign_overload_cpp_names(ResolvedFunction& rf, bool is_method, const natpy::diagnostics::SourceSpan& span,
                               DiagnosticSink& diagnostics) {
    std::map<std::string, std::vector<size_t>> by_signature;
    for (size_t i = 0; i < rf.overloads.size(); ++i) {
        std::string key;
        for (const ResolvedParam& p : rf.overloads[i].params) key += cpp_identity_key(p.type.id, p.type.nullable) + ";";
        by_signature[key].push_back(i);
    }
    auto names_python_types = [&](size_t i) {
        const std::vector<ResolvedParam>& params = rf.overloads[i].params;
        return std::none_of(params.begin(), params.end(), [](const ResolvedParam& p) { return names_native_type(p.type.id); });
    };
    for (const auto& [_, same] : by_signature) {
        if (same.size() < 2) continue;
        if (is_method) {
            diagnostics.emplace_back(
                Severity::Error, Stage::Resolve,
                "@overload of method '" + rf.name + "' declares two overloads whose parameters are the same C++ "
                "types (a 'cython.*' scalar next to the Python type it is, such as 'cython.double' and 'float'); "
                "only a free function's overloads may (functions-and-calls.md §11a)",
                span);
            return;
        }
        auto keeper = std::find_if(same.begin(), same.end(), names_python_types);
        if (keeper == same.end()) keeper = same.begin();
        for (size_t i : same) {
            if (i != *keeper) rf.overloads[i].cpp_suffix = "__natpy_overload_" + std::to_string(i);
        }
    }
}

// `@functools.lru_cache` / `@cache` supports what a memoizing wrapper can key on: a plain function or an instance method
// with positional-or-keyword parameters and a result (runtime/python/natpy_stdlib/functools.py). Anything else is
// named here rather than miscompiled.
void validate_lru_cached_function(const FunctionSig& fn, const ResolvedFunction& rf, DiagnosticSink& diagnostics) {
    auto reject = [&](const std::string& why) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "@lru_cache on '" + python_method_name(fn.name) + "': " + why, fn.span);
    };
    if (fn.lru_cache_malformed) {
        reject("maxsize must be an int literal >= 0 or None, and `typed` may only be False");
    }
    if (fn.is_generator) reject("a generator cannot be cached");
    if (fn.is_async) reject("a coroutine can be awaited once, so it cannot be cached");
    if (!fn.type_params.empty()) reject("a generic function cannot be cached");
    if (rf.returns_none) reject("a function returning None has nothing to cache");
    if (fn.is_static || fn.is_classmethod || fn.property_kind != natpy::frontend::PropertyKind::None ||
        fn.is_abstract || !fn.overloads.empty() || !fn.decorator_apps.empty()) {
        reject("only a plain function or instance method can be cached (no static/class/property/overload/abstract "
               "or custom decorator)");
    }
    for (const ResolvedParam& p : rf.params) {
        if (p.alternatives.size() >= 2) {
            reject("parameter '" + p.name + "' is a union, for which NatPy compiles one function per type; a cache holds "
                   "one function's results");
        }
        if (p.kind != natpy::frontend::ParamKind::PositionalOrKeyword) {
            reject("parameter '" + p.name + "' is variadic or keyword-only; only positional-or-keyword parameters "
                   "form the cache key");
        }
    }
}

// Whether a generator can be declared to return `id`: an iterator, or a type it converts to. `Iterator[T]` with no import
// of `Iterator` keeps its bare name.
bool can_return_generator(const TypeId& id) {
    static const std::set<std::string> kNames = {"object", "_Iterator", "_Iterable", "Iterator", "Iterable"};
    return (id.module.empty() || id.module == "builtins") && kNames.count(id.name) != 0;
}

// The type a generator's `yield` takes, once every class it may name has its category.
void set_element_type(ResolvedFunction& fn, const ClassLookup& lookup) {
    if (!fn.suspends()) return;
    const std::vector<TypeId>& args = fn.return_type.id.args;
    fn.element_type = classified_by(lookup)(args.empty() ? TypeId{"", "object", {}} : args[0]);
    for (ResolvedFunction& overload : fn.overloads) set_element_type(overload, lookup);
}

ResolvedFunction resolve_function(const FunctionSig& fn, bool is_method, TypeResolver& resolver,
                                   DiagnosticSink& diagnostics) {
    ResolvedFunction rf;
    rf.name = fn.name;
    rf.is_static = fn.is_static;
    rf.is_classmethod = fn.is_classmethod;
    rf.uses_cls_value = fn.uses_cls_value;
    rf.is_overload = fn.is_overload;
    rf.is_abstract = fn.is_abstract;
    rf.is_stub = fn.is_abstract && !fn.has_own_body;
    rf.is_inline = fn.is_inline;
    rf.noexcept_spec = fn.noexcept_spec;
    rf.nothrow = fn.noexcept_spec == natpy::frontend::NoexceptSpec::On;
    rf.is_final = fn.is_final;
    rf.is_lru_cached = fn.is_lru_cached;
    rf.lru_cache_maxsize = fn.lru_cache_maxsize;
    rf.type_params = resolve_type_params(fn.type_params, resolver, diagnostics);
    rf.span = fn.span;

    // A generic *free* function manages its own active-type-params scope
    // around resolving its own params/return (generics.md §3-4). A generic
    // *method* may also declare its own bracketed type params in addition to
    // the enclosing class's -- resolve_class already has class-level params
    // active, so we save the class-level set, merge in the method's own
    // params, resolve, then restore.
    bool owns_active_type_params = !fn.type_params.empty();
    std::set<std::string> saved_active_type_params;
    if (is_method && owns_active_type_params) {
        saved_active_type_params = resolver.active_type_params();
    }
    if (owns_active_type_params) {
        std::vector<std::string> names;
        names.reserve(fn.type_params.size());
        for (const TypeParamInfo& tp : fn.type_params) {
            names.push_back(tp.name);
            if (saved_active_type_params.count(tp.name) == 0) continue;
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "type parameter '" + tp.name + "' of method '" + fn.name +
                                         "' is already a type parameter of its class: rename one of them",
                                     fn.span);
        }
        if (is_method) {
            // Stack method-level params on top of class-level (already active).
            for (const auto& n : saved_active_type_params) names.push_back(n);
        }
        resolver.set_active_type_params(std::move(names));
    }

    // The receiver (instance-method `self`, classmethod `cls`) is dropped
    // positionally -- the first parameter of any non-static method, whatever
    // it's spelled -- matching CPython, where self/cls are naming
    // conventions, not reserved keywords (modules.md §4). A @staticmethod
    // has no receiver to strip at all, and S2 rejects any other method without one.
    const bool has_receiver = is_method && !fn.is_static;
    const size_t start = has_receiver ? 1 : 0;

    rf.params.reserve(fn.params.size());
    for (size_t i = start; i < fn.params.size(); ++i) {
        const Param& p = fn.params[i];
        ResolvedParam rp;
        rp.name = p.name;
        rp.has_default = p.has_default;
        rp.default_expr = p.default_expr;
        rp.annotation = p.type;
        rp.span = p.span;
        rp.kind = p.kind;
        // A plain (non-vararg/kwarg) parameter annotation may be a real 2+-arm
        // union (unions.md): scope the resolver so resolve_union_of records
        // the arms into `param_alternatives` instead of diagnosing "only
        // allowed in a parameter annotation". Harmless (never populated) for
        // the vararg/kwarg branches below, which don't consult it.
        resolver.set_param_union_context(true);
        std::optional<ResolvedType> resolved = p.type != nullptr ? resolver.resolve(p.type, diagnostics)
                                                                   : std::nullopt;
        std::vector<ResolvedType> param_alternatives = resolver.take_last_alternatives();
        resolver.set_param_union_context(false);
        if (param_alternatives.size() >= 2 && (p.kind == natpy::frontend::ParamKind::VarArg ||
                                               p.kind == natpy::frontend::ParamKind::KwArg)) {
            // `*xs: int | str`: one list holds them all, so each is an `object` (unions.md).
            const bool nullable = resolved->nullable;
            resolved = ResolvedType{TypeId{"", "object", {}}, TypeCategory::Reference, false, false};
            resolved->set_nullable(nullable);
        }
        // `with` gives `__exit__` three Nones when nothing was raised, which `tb: object` takes in Python.
        if ((fn.name == "__exit__" || fn.name == "__aexit__") && resolved.has_value() && resolved->id.module.empty() && resolved->id.name == "object") {
            resolved->set_nullable(true);
        }
        if (p.kind == natpy::frontend::ParamKind::VarArg) {
            // `*args: T` -> `list[T]` (functions-and-calls.md §8). The
            // annotation on a vararg parameter names the *element* type, not
            // the collection -- wrap it here so cpp_param_type/cpp_storage_type
            // (which only know how to spell already-resolved list[T]/dict[K,V]
            // shapes, not "this bare T came from a vararg") see the same
            // TypeId shape an ordinary `x: list[T]` parameter would produce.
            //
            // This parameter's *type* is declared as the concrete `list[T]`
            // rather than the read-oriented `Sequence[T]` view (which
            // `list[T]` genuinely inherits, collections.md §9) that would
            // otherwise better express "the body shouldn't mutate something
            // it doesn't own": for a *generic* function, declaring
            // `Sequence[T]` breaks C++ template argument deduction outright
            // -- deduction from an argument's concrete `Ref<list<ConcreteT>>`
            // against a declared `Ref<Sequence<T>>` parameter does not look
            // through the `list<T> : Sequence<T>` base-class relationship
            // once it's nested one level inside `Ref<...>` (e.g.
            // `first_of(1, 2, 3)` against `def first_of[T](*items: T) -> T`
            // fails to compile with "could not match 'Sequence' against
            // 'list'"). `list[T]` is deduction-friendly and is exactly what
            // the collected call-site storage actually is; see
            // vararg_sequence.py's tests.
            ResolvedType elem = resolved.value_or(ResolvedType{});
            if (std::optional<std::string> misuse = enum_base_marker_misuse(elem, "variadic parameter")) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve, *misuse, rp.span);
            }
            rp.variadic_element_type = elem;
            rp.type = ResolvedType{list_class_type_id({elem.id}), TypeCategory::Reference, false, false};
            rp.passing = rp.type.passing();
            rp.has_default = false;  // *args is never individually defaulted
        } else if (p.kind == natpy::frontend::ParamKind::KwArg) {
            // `**kwargs: V` -> `dict[str, V]`; key is always `str`.
            ResolvedType elem = resolved.value_or(ResolvedType{});
            if (std::optional<std::string> misuse = enum_base_marker_misuse(elem, "variadic parameter")) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve, *misuse, rp.span);
            }
            rp.variadic_element_type = elem;
            TypeId key_id{"builtins", "str", {}};
            rp.type = ResolvedType{dict_class_type_id({key_id, elem.id}), TypeCategory::Reference, false, false};
            rp.passing = rp.type.passing();
            rp.has_default = false;  // **kwargs is never individually defaulted
        } else {
            rp.type = resolved.value_or(ResolvedType{});
            rp.alternatives = std::move(param_alternatives);
            if (is_enum_base_marker(rp.type.id) && rp.type.id.name == "Enum" && rp.has_default) {
                // C++ cannot deduce a template argument from a default
                // argument, so `f()` on a defaulted enum-kind parameter would
                // have no type to instantiate with at all.
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                          "parameter '" + rp.name + "' annotated '" + rp.type.id.name +
                                              "' cannot have a default value: the enum kind is inferred from the "
                                              "argument, so an omitted argument has no type to infer from "
                                              "(value-vs-reference.md §7)",
                                          rp.span);
            } else if (is_enum_base_marker(rp.type.id) && rp.type.id.name != "Enum") {
                // A bare `IntEnum`/`StrEnum` annotation needs no type
                // parameter: both erase to their underlying primitive
                // (value-vs-reference.md §7), so the parameter simply *is*
                // an `int`/`str` slot that every enum of that kind already
                // satisfies. Only a plain `Enum`, which cannot erase, still
                // desugars to the implicit bounded type parameter below.
            } else if (is_enum_base_marker(rp.type.id)) {
                // `def f(v: StrEnum)` desugars to `def f[__E0: StrEnum](v: __E0)`
                // (value-vs-reference.md §7): a bare enum base names a *family*
                // of flat value structs with no common C++ base, so the only
                // lowering that keeps them flat and zero-cost is a real
                // template parameter bounded by the kind. Synthesized here
                // rather than in the frontend because the marker is only
                // recognizable after resolution (a module declaring its own
                // `class StrEnum:` resolves to that class instead).
                //
                // `category` is deliberately Value, not the `Reference`
                // "harmless default" an ordinary type param gets: codegen
                // consults it to pick `.` over `->` for the member reads this
                // parameter's whole point is to allow (`v.name`/`v.value`).
                ResolvedTypeParam rtp;
                rtp.name = "__E" + std::to_string(rf.type_params.size());
                rtp.bound_name = rp.type.id.name;
                rtp.bound = rp.type;
                rf.type_params.push_back(rtp);
                rp.type = ResolvedType{TypeId{"", rtp.name, {}, /*is_type_param=*/true}, TypeCategory::Value};
                rp.type.is_type_param = true;
            }
            if (std::optional<std::string> misuse = enum_base_marker_misuse(rp.type, "container element type")) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve, *misuse, rp.span);
            }
            // A fixed tuple or @value_type is a `const T&` (assign_aggregate_param_passing, once every class
            // is resolved -- value-vs-reference.md §4a).
            rp.passing = rp.type.passing();
            // A `const T&` parameter the body reassigns or writes through is NOT given a different
            // `rp.passing`: a virtual method's C++ parameter type must stay byte-identical across every
            // override in its family (a subclass override with a different parameter type isn't a C++
            // override at all, "marked 'override' but does not override any member functions"), and the
            // signature must not depend on a body. emit_source.cpp's function/method/constructor prologues
            // give such a parameter a real, mutable *shadow local* instead, copied once from the const-ref
            // actual parameter -- see emit_reassigned_param_shadow_prologue.
            rp.is_reassigned_in_body = p.is_reassigned_in_body;
            rp.is_mutated_in_body = p.is_mutated_in_body;
            // Mutable/reference-typed default hoisting (functions-and-calls.md
            // §6): only a default that builds a fresh object -- a `Call` AST (e.g.
            // `list()`, `dict()`, `MC()`), a container literal or comprehension (`[]`,
            // `{}`, the idiomatic Python "mutable default" spelling), or a ternary /
            // `or` chain of those -- whose
            // resolved type is Reference/Interface category needs hoisting.
            // A bare scalar literal/`None` default (any category) and any
            // Value-category default (a primitive or an always-frozen
            // `@value_type` dataclass) keep ordinary per-call-site
            // re-evaluation, since their identity is never observable.
            rp.should_hoist_default = hoists_default(rp);
        }
        rf.params.push_back(std::move(rp));
    }

    bool resolved_return = false;
    if (fn.return_type == nullptr) {
        rf.returns_none = true;
    } else {
        // A union return annotation is legal only on an `@overload`
        // implementation (unions.md): never emitted (each stub declares its
        // own concrete return), so its arms are discarded, not expanded.
        bool allow_union_return = !fn.overloads.empty();
        if (allow_union_return) resolver.set_param_union_context(true);
        resolver.set_generator_return_context(fn.is_generator);
        std::optional<ResolvedType> rt = resolver.resolve(fn.return_type, diagnostics);
        resolver.set_generator_return_context(false);
        if (allow_union_return) {
            resolver.take_last_alternatives();
            resolver.set_param_union_context(false);
        }
        resolved_return = rt.has_value();
        if (resolved_return) {
            if (std::optional<std::string> misuse = enum_base_marker_misuse(*rt, "return type")) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve, *misuse, fn.span);
            }
            rf.return_type = *rt;
            rf.returns_none = rt->is_none_marker;
            rf.is_noreturn = rt->is_none_marker && is_noreturn_annotation(*fn.return_type, resolver);
        } else {
            rf.returns_none = true;  // best-effort: an unresolved return type still yields *a* signature
        }
    }

    rf.is_generator = fn.is_generator;
    if (rf.is_generator && resolved_return && !can_return_generator(rf.return_type.id)) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "'" + python_method_name(fn.name) + "' is a generator: declare what it returns as "
                                     "'Iterator[T]', T being the type of the values it yields (control-flow.md §3)",
                                 fn.span);
    }

    rf.is_async = fn.is_async;
    rf.is_async_generator = fn.is_async_generator;
    if (fn.is_async_generator && !(rf.return_type.id.module == kAsyncModule && rf.return_type.id.name == "_AsyncGenerator")) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "'" + python_method_name(fn.name) + "' is an async generator: declare what it returns as "
                                     "'AsyncIterator[T]', T being the type of the values it yields (async.md §7)",
                                 fn.span);
    }
    if (fn.is_async && (fn.name == "__init__" || fn.name == "__post_init__" || fn.name == "__del__")) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve, "'" + fn.name + "' cannot be an 'async def': nothing awaits it",
                                 fn.span);
    }

    if (owns_active_type_params) {
        if (is_method) {
            resolver.set_active_type_params(std::vector<std::string>(saved_active_type_params.begin(),
                                                                      saved_active_type_params.end()));
        } else {
            resolver.clear_active_type_params();
        }
    }
    for (const FunctionSig& stub : fn.overloads) {
        std::optional<ResolvedFunction> ov = resolve_overload(fn, rf, stub, is_method, resolver, diagnostics);
        if (!ov.has_value()) continue;
        auto same_params = [&](const ResolvedFunction& other) {
            for (size_t i = 0; i < other.params.size(); ++i) {
                const ResolvedType& a = other.params[i].type;
                const ResolvedType& b = ov->params[i].type;
                if (a.id != b.id) return false;
            }
            return true;
        };
        if (std::any_of(rf.overloads.begin(), rf.overloads.end(), same_params)) {
            // Each overload is its own C++ overload, told apart by parameter types alone.
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "@overload of '" + fn.name + "' repeats an earlier overload's parameter types",
                                     stub.span);
            continue;
        }
        ov->overload_index = rf.overloads.size();
        rf.overloads.push_back(std::move(*ov));
    }
    assign_overload_cpp_names(rf, is_method, fn.span, diagnostics);
    if (fn.is_lru_cached) validate_lru_cached_function(fn, rf, diagnostics);
    return rf;
}

// Union-param overload expansion (unions.md): a non-stub function/method
// whose parameters carry real (2+-arm) unions is sugar for one C++ overload
// per arm combination, reusing the identical `ResolvedFunction::overloads`
// machinery `@overload` itself drives (per-overload body key, call-site
// selection, C++ emission, `.ntpi` serialization) -- see resolve_function's
// own `fn.overloads` loop just above, which this mirrors for the implicit
// case. Only called on `rf`s that came out of resolve_function with
// `fn.overloads.empty()` (an explicit `@overload` set's own unions, if any,
// are documentation only -- never expanded, functions-and-calls.md §11) and
// that are not themselves an `@overload` stub (resolve_overload's own
// `resolve_function` call for a stub never reaches this function).
void expand_union_param_overloads(const FunctionSig& fn, ResolvedFunction& rf, bool is_method,
                                   DiagnosticSink& diagnostics) {
    std::vector<size_t> union_param_idx;
    for (size_t i = 0; i < rf.params.size(); ++i) {
        if (rf.params[i].alternatives.size() >= 2) union_param_idx.push_back(i);
    }
    if (union_param_idx.empty()) return;

    for (size_t idx : union_param_idx) {
        for (const ResolvedType& arm : rf.params[idx].alternatives) {
            if (arm.is_type_param) {
                diagnostics.emplace_back(
                    Severity::Error, Stage::Resolve,
                    "union parameter '" + rf.params[idx].name + "' of '" + fn.name +
                        "' cannot expand over a type parameter (unions.md)",
                    fn.span);
                return;
            }
        }
    }
    if (!rf.type_params.empty()) {
        diagnostics.emplace_back(
            Severity::Error, Stage::Resolve,
            "union parameter of '" + fn.name + "' cannot expand over a type parameter: '" + fn.name +
                "' declares its own type parameters (unions.md)",
            fn.span);
        return;
    }
    bool is_dunder = fn.name.size() > 4 && fn.name.rfind("__", 0) == 0 &&
                     fn.name.compare(fn.name.size() - 2, 2, "__") == 0;
    if (is_dunder && !is_overloadable_dunder(fn.name)) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "union parameter of '" + fn.name +
                                     "' is not supported: only the binary operator dunders (and ordinary methods, "
                                     "functions, and the item-access/__init__ dunders) can be overloaded",
                                 fn.span);
        return;
    }
    if (fn.property_kind != PropertyKind::None) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "union parameter of '" + python_method_name(fn.name) + "': a property accessor cannot be overloaded",
                                 fn.span);
        return;
    }
    if (!fn.decorator_apps.empty()) {
        diagnostics.emplace_back(
            Severity::Error, Stage::Resolve,
            "union parameter of '" + fn.name + "': a function with a user-defined decorator cannot be overloaded",
            fn.span);
        return;
    }
    for (const ResolvedParam& p : rf.params) {
        if (p.kind == natpy::frontend::ParamKind::KeywordOnly) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "union parameter of '" + fn.name + "': keyword-only parameter '" + p.name +
                                         "' in an overloaded signature",
                                     fn.span);
            return;
        }
    }

    size_t total = 1;
    for (size_t idx : union_param_idx) total *= rf.params[idx].alternatives.size();
    if (total > 64) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "union parameters of '" + fn.name + "' expand to " + std::to_string(total) +
                                     " signatures (limit 64)",
                                 fn.span);
        return;
    }

    // Cartesian product: first union param outermost, arms in written order.
    std::vector<std::vector<size_t>> combos{{}};
    for (size_t idx : union_param_idx) {
        size_t n = rf.params[idx].alternatives.size();
        std::vector<std::vector<size_t>> next;
        next.reserve(combos.size() * n);
        for (const std::vector<size_t>& c : combos) {
            for (size_t arm = 0; arm < n; ++arm) {
                std::vector<size_t> nc = c;
                nc.push_back(arm);
                next.push_back(std::move(nc));
            }
        }
        combos = std::move(next);
    }

    for (const std::vector<size_t>& combo : combos) {
        ResolvedFunction ov = rf;  // copies params/return/decorators as-is
        ov.overloads.clear();
        ov.is_overload = true;
        ov.is_union_expansion = false;  // meaningless on an overload entry itself
        ov.overload_index = rf.overloads.size();
        for (size_t k = 0; k < union_param_idx.size(); ++k) {
            size_t idx = union_param_idx[k];
            ov.params[idx].type = rf.params[idx].alternatives[combo[k]];
            ov.params[idx].passing = ov.params[idx].type.passing();
            ov.params[idx].alternatives.clear();
            ov.params[idx].should_hoist_default = hoists_default(ov.params[idx]);
        }
        rf.overloads.push_back(std::move(ov));
    }
    for (ResolvedParam& p : rf.params) p.alternatives.clear();
    rf.is_union_expansion = true;
    assign_overload_cpp_names(rf, is_method, fn.span, diagnostics);
}

// operators-dunders.md §4: "In-place dunders on immutable types are a
// compile-time error." A type is immutable here iff it's a `TypeCategory::
// Value` (numeric primitives + any `@value_type` dataclass -- their fields
// are `const`/pass-by-value, nothing to mutate in place through), OR it's
// `str`/`tuple` by (module, name) identity (they're TypeCategory::Reference
// in the type system but share structural, not exclusive, backing -- see
// the doc section for the full rationale -- so they don't fall out of the
// bare category check above), OR its `DataclassInfo.frozen` is set (a
// frozen `@dataclass` that is NOT also `@value_type`, a distinct case from
// the first bullet). "Identity, not spelling" (see this file's other
// (module, name) checks): only the exact builtins-module `str`/`tuple`
// count, not a same-named user type.
bool is_immutable_type(const ClassInterface& ci) {
    if (ci.category == TypeCategory::Value) return true;
    return ci.dataclass.frozen || (ci.id.module == "builtins" && ci.id.name == "str");
}

// The 12 in-place dunders (operators-dunders.md §4) that a class must not
// declare when `is_immutable_type` holds for it -- there is no C++ member
// for such a body to mutate through (a frozen struct's fields are `const`;
// `str`/`tuple` share structural, not exclusive, backing), so a declared
// in-place dunder on one of these types can never be meaningfully
// dispatched to.
bool is_inplace_dunder_name(const std::string& name) {
    static const std::set<std::string> known = {
        "__iadd__", "__isub__", "__imul__", "__itruediv__", "__ifloordiv__", "__imod__",
        "__ipow__",  "__imatmul__", "__iand__", "__ior__",  "__ixor__",     "__ilshift__",  "__irshift__",
    };
    return known.count(name) != 0;
}

// A class-constant initializer must be a genuine compile-time-shaped pure
// construction, evaluated once with no dependency on anything outside itself:
// a numeric/bool literal (optionally negated), or a constructor call whose
// every argument is itself one. Nothing here can read another
// translation unit's global, so the resulting C++ `static inline const`
// member has no static-initialization-order hazard even though its
// initializer is not formally constexpr (a generated @value_type constructor
// is an ordinary inline member-init constructor).
bool class_constant_initializer_is_pure(const AstNode& expr, TypeResolver& resolver) {
    if (expr.kind() == "Constant") {
        const AstValue* v = expr.get("value");
        return v->is_bool() || v->is_int() || v->is_double();
    }
    if (expr.kind() == "UnaryOp") {
        const AstNode& op = expr.node("op");
        const AstNode& operand = expr.node("operand");
        if (op.kind() != "USub" && op.kind() != "UAdd") return false;
        return class_constant_initializer_is_pure(operand, resolver);
    }
    if (expr.kind() == "Call") {
        const AstNode& func = expr.node("func");
        // A function runs when the class body does, once: its result is no constant.
        if (func.kind() != "Name" ||
            !resolver.classify_class_by_name(func.string_field("id").value_or("")).has_value()) {
            return false;
        }
        if (!expr.list("keywords").empty()) return false;
        for (const AstNode& a : expr.nodes("args")) {
            if (!class_constant_initializer_is_pure(a, resolver)) return false;
        }
        return true;
    }
    return false;
}

// `ClassVar[T]` as a class-body annotation: nullopt when the annotation is something else,
// nullptr for a bare `ClassVar`, otherwise `T`.
std::optional<const AstNode*> classvar_inner_impl(const AstNode* ann) {
    auto names_classvar = [](const AstNode& n) { return n.string_field("id") == "ClassVar"; };
    if (names_classvar(*ann)) return static_cast<const AstNode*>(nullptr);
    if (ann->kind() == "Subscript") {
        const AstNode& value = ann->node("value");
        if (names_classvar(value)) return &ann->node("slice");
    }
    return std::nullopt;
}

// Does this class-body `Final[T] = <init>` field lower to a real C++ `static
// inline const` class member instead of per-instance storage? See
// ClassInterface::class_constants for the full contract. `ci` must already
// carry its dataclass flag (resolve_class sets it before the field loop runs).
bool is_class_constant_field(const ClassInterface& ci, const ResolvedField& f, TypeResolver& resolver) {
    if (!f.is_final || f.default_expr == nullptr) return false;
    // A dataclass field's class-body default is its synthesized
    // constructor's parameter default, and an enum member's is the member
    // value itself -- both already have their own, different lowering.
    if (ci.dataclass.present) return false;
    // Value category only: a Ref<T> constant would be a namespace-scope
    // refcounted/GC handle built before main(), exactly the cross-TU static
    // initialization order hazard `__natpy_init_module__()`'s lazy module-var
    // machinery exists to avoid (modules.md). Such a field stays an ordinary
    // field, unchanged.
    if (f.type.category != TypeCategory::Value) return false;
    return class_constant_initializer_is_pure(*f.default_expr, resolver);
}

// The int value of an enum member's right-hand side when it is a compile-time int expression, as CPython's class
// body sees it (an earlier member is its raw value there): int literals, earlier members of the class by bare
// name, unary `-` `+` `~` and the binary `+ - * // % << >> | & ^` (value-vs-reference.md §7, composite flags
// such as `RW = R | W`). nullopt for anything else, including overflow and division by zero.
std::optional<int64_t> eval_enum_int_expr(const AstNode& e, const std::vector<ResolvedEnumMember>& earlier) {
    const std::string& k = e.kind();
    if (k == "Constant") {
        const AstValue* v = e.get("value");
        if (!v->is_int()) return std::nullopt;
        return v->as_int();
    }
    if (k == "Name") {
        const std::string id = e.string_field("id").value_or("");
        for (const ResolvedEnumMember& m : earlier) {
            if (m.name == id) return m.int_value;
        }
        return std::nullopt;
    }
    if (k == "UnaryOp") {
        const AstNode& op = e.node("op");
        const AstNode& operand = e.node("operand");
        std::optional<int64_t> v = eval_enum_int_expr(operand, earlier);
        if (!v.has_value()) return std::nullopt;
        if (op.kind() == "USub") return *v == INT64_MIN ? std::nullopt : std::optional<int64_t>(-*v);
        if (op.kind() == "UAdd") return v;
        if (op.kind() == "Invert") return ~*v;
        return std::nullopt;
    }
    if (k == "BinOp") {
        const AstNode& op = e.node("op");
        const AstNode& left = e.node("left");
        const AstNode& right = e.node("right");
        std::optional<int64_t> a = eval_enum_int_expr(left, earlier);
        std::optional<int64_t> b = eval_enum_int_expr(right, earlier);
        if (!a.has_value() || !b.has_value()) return std::nullopt;
        const std::string& o = op.kind();
        if (o == "BitOr") return *a | *b;
        if (o == "BitAnd") return *a & *b;
        if (o == "BitXor") return *a ^ *b;
        if (o == "Add") {
            if ((*b > 0 && *a > INT64_MAX - *b) || (*b < 0 && *a < INT64_MIN - *b)) return std::nullopt;
            return *a + *b;
        }
        if (o == "Sub") {
            if ((*b < 0 && *a > INT64_MAX + *b) || (*b > 0 && *a < INT64_MIN + *b)) return std::nullopt;
            return *a - *b;
        }
        if (o == "Mult") {
            constexpr int64_t kLimit = int64_t{1} << 31;
            if (*a >= kLimit || *a <= -kLimit || *b >= kLimit || *b <= -kLimit) return std::nullopt;
            return *a * *b;
        }
        if (o == "LShift") {
            if (*b < 0 || *b > 62 || *a < 0 || *a > (INT64_MAX >> *b)) return std::nullopt;
            return *a << *b;
        }
        if (o == "RShift") {
            if (*b < 0) return std::nullopt;
            return *b > 63 ? (*a < 0 ? -1 : 0) : (*a >> *b);
        }
        if (o == "FloorDiv" || o == "Mod") {
            if (*b == 0 || (*a == INT64_MIN && *b == -1)) return std::nullopt;
            int64_t q = *a / *b;
            int64_t m = *a % *b;
            if (m != 0 && ((m < 0) != (*b < 0))) {
                --q;
                m += *b;
            }
            return o == "FloorDiv" ? q : m;
        }
    }
    return std::nullopt;
}

// `class P(Protocol):` -- the marker is matched by its literal spelling
// (bare `Protocol` or `typing.Protocol`), the same way every other recognized
// marker base is: it resolves to no type at all, so there is nothing further
// down the pipeline that could tell it apart from an absent base.
bool class_declares_protocol_base(const ClassDecl& cls) {
    return std::any_of(cls.bases.begin(), cls.bases.end(),
                       [](TypeExpr base) { return base->string_field("id") == "Protocol"; });
}

ClassInterface resolve_class(const ClassDecl& cls, const std::string& own_module, TypeResolver& resolver,
                              DiagnosticSink& diagnostics) {
    ClassInterface ci;
    ci.name = cls.name;
    ci.id = TypeId{own_module, cls.name, {}};
    ci.category = resolver.classify_class_by_name(cls.name).value_or(TypeCategory::Reference);
    ci.is_value_type = cls.is_value_type;

    // `enum.Enum`/`IntEnum`/`StrEnum` (value-vs-reference.md §7): a base
    // whose bare, module-empty spelling matches one of the three enum
    // families makes this class an enum -- it always also gets
    // category/is_value_type == Value (classify_class_by_name already
    // classified it that way above), enum_kind just selects the extra
    // codegen layered on top (Value enum class, EnumType marker base).
    for (TypeExpr base : cls.bases) {
        std::optional<std::string> base_name = base->string_field("id");
        if (!base_name.has_value()) continue;
        if (*base_name == "Enum") ci.enum_kind = EnumKind::Plain;
        else if (*base_name == "IntEnum") ci.enum_kind = EnumKind::IntEnum;
        else if (*base_name == "StrEnum") ci.enum_kind = EnumKind::StrEnum;
        if (ci.enum_kind != EnumKind::None) break;
    }
    if (ci.enum_kind != EnumKind::None) {
        ci.is_value_type = true;
        bool any_int = false, any_str = false, any_other = false;
        std::optional<int64_t> highest;  // of the int members so far: `auto()` continues from it, as CPython's does
        for (const Field& f : cls.fields) {
            if (f.default_expr == nullptr) continue;
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "'" + cls.name + "." + f.name + "' is an enum member, whose type is the enum itself: "
                                         "write it without an annotation ('" + f.name + " = ...')",
                                     f.span);
        }
        for (const ClassDecl::EnumMember& em : cls.enum_members) {
            ResolvedEnumMember rem;
            rem.name = em.name;
            rem.span = em.span;
            const bool is_auto = em.value->kind() == "Call" && em.value->node("func").string_field("id") == "auto" &&
                                 em.value->list("args").empty();
            const std::optional<std::string> text =
                em.value->kind() == "Constant" ? em.value->string_field("value") : std::nullopt;
            std::optional<int64_t> number = eval_enum_int_expr(*em.value, ci.enum_members);
            if (is_auto && ci.enum_kind != EnumKind::StrEnum && highest != INT64_MAX) number = highest.value_or(0) + 1;
            if (is_auto && ci.enum_kind == EnumKind::StrEnum) {
                // CPython's `StrEnum._generate_next_value_`: the member's name in lowercase.
                std::string lowered = em.name;
                for (char& c : lowered) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
                rem.str_value = lowered;
            } else if (ci.enum_kind == EnumKind::IntEnum ? text.has_value() : ci.enum_kind == EnumKind::StrEnum && number.has_value()) {
                // CPython converts the other kind (`int("7")`, `str(1)`); NatPy asks for the literal itself.
                const char* kind_name = ci.enum_kind == EnumKind::IntEnum ? "IntEnum" : "StrEnum";
                const char* want = ci.enum_kind == EnumKind::IntEnum ? "int" : "str";
                diagnostics.emplace_back(Severity::Error, Stage::Check,
                                         std::string("enum member '") + em.name + "' on " + kind_name +
                                             " class '" + cls.name + "' must be assigned a constant " + want +
                                             " literal (value-vs-reference.md §7)",
                                         em.span);
                any_other = true;
            } else if (text.has_value()) {
                rem.str_value = text;
            } else if (number.has_value()) {
                rem.int_value = number;
                highest = std::max(number, highest);
            } else {
                diagnostics.emplace_back(
                    Severity::Error, Stage::Check,
                    "enum member '" + em.name + "' on class '" + cls.name +
                        "' must be assigned a constant int/str literal (value-vs-reference.md §7), or an int "
                        "expression of literals and earlier members (RW = R | W); an enum member cannot hold an "
                        "object or a tuple -- keep those in a dict keyed by the member, or in a method that "
                        "returns them for 'self'",
                    em.span);
                any_other = true;
            }
            if (rem.str_value.has_value()) {
                rem.value_type.id = TypeId{"builtins", "str", {}};
                rem.value_type.category = TypeCategory::Reference;
                any_str = true;
            } else if (rem.int_value.has_value()) {
                rem.value_type.id = TypeId{"", "int", {}};
                rem.value_type.category = TypeCategory::Value;
                any_int = true;
            }
            ci.enum_members.push_back(std::move(rem));
        }
        // A member repeating an earlier member's value is, in CPython, an alias of that member (same object,
        // skipped by iteration). A plain Enum lowers every member to its own discriminant, which an alias would
        // duplicate -- rejected rather than miscompiled.
        if (ci.enum_kind == EnumKind::Plain || cls.enum_unique) {
            for (size_t i = 0; i < ci.enum_members.size(); ++i) {
                const ResolvedEnumMember& m = ci.enum_members[i];
                for (size_t j = 0; j < i; ++j) {
                    const ResolvedEnumMember& e = ci.enum_members[j];
                    const bool same = (m.int_value.has_value() && e.int_value == m.int_value) ||
                                      (m.str_value.has_value() && e.str_value == m.str_value);
                    if (!same) continue;
                    diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                             "enum member '" + cls.name + "." + m.name + "' repeats the value of '" +
                                                 e.name + "', which makes it an alias of '" + e.name +
                                                 "' in CPython -- enum aliases are not supported; give each member "
                                                 "its own value, or refer to '" + cls.name + "." + e.name + "'",
                                             m.span);
                    break;
                }
            }
        }
        if (any_other || (any_int && any_str)) {
            ci.enum_value_shape = EnumValueShape::Mixed;
        } else if (any_int) {
            ci.enum_value_shape = EnumValueShape::AllInt;
        } else {
            ci.enum_value_shape = EnumValueShape::AllStr;
        }
    }

    ci.dataclass = cls.dataclass;
    ci.cpp_includes = cls.cpp_includes;
    ci.emit_cpp = cls.emit_cpp;
    ci.is_final = cls.is_final;
    ci.match_args = cls.match_args;
    for (const FunctionSig& m : cls.methods) {
        for (const std::string& name : m.super_calls) {
            if (std::find(ci.super_call_names.begin(), ci.super_call_names.end(), name) == ci.super_call_names.end()) {
                ci.super_call_names.push_back(name);
            }
        }
    }
    ci.is_interface = (ci.category == TypeCategory::Interface);
    ci.is_protocol = class_declares_protocol_base(cls);
    ci.is_runtime_checkable = cls.is_runtime_checkable;
    ci.type_params = resolve_type_params(cls.type_params, resolver, diagnostics);
    ci.span = cls.span;

    // A generic class's own type parameters are in scope for its whole body
    // (bases, fields, and every method's annotations, generics.md §3-4) --
    // set once here, cleared once at the end, rather than per-member.
    bool owns_active_type_params = !cls.type_params.empty();
    if (owns_active_type_params) {
        std::vector<std::string> names;
        names.reserve(cls.type_params.size());
        for (const TypeParamInfo& tp : cls.type_params) names.push_back(tp.name);
        resolver.set_active_type_params(std::move(names));
    }

    for (TypeExpr base : cls.bases) {
        std::optional<ResolvedType> resolved = resolver.resolve(base, diagnostics);
        if (resolved.has_value()) {
            ci.bases.push_back(ResolvedBase{resolved->id, resolved->category});
        }
        // Unresolved bases (e.g. the `ABC` marker from `class IBase(ABC)`)
        // are silently skipped -- resolve() only diagnoses genuine unknowns.
    }

    for (const Field& f : cls.fields) {
        // `x: ClassVar[T] = value` (classes-inheritance.md §4c): class state, not a field.
        if (std::optional<const AstNode*> inner = classvar_inner_impl(f.type)) {
            ResolvedField cv;
            cv.name = f.name;
            cv.span = f.span;
            if (*inner == nullptr || natpy::frontend::final_annotation_kind(*inner) != natpy::frontend::FinalAnnotation::None) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "class variable '" + f.name + "' must be annotated 'ClassVar[T]' with a "
                                         "type T (not a bare 'ClassVar', nor 'ClassVar[Final[...]]')",
                                         f.span);
                continue;
            }
            if (f.default_expr == nullptr || f.field_call != nullptr) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "class variable '" + f.name + "' needs a value in the class body "
                                         "('" + f.name + ": ClassVar[T] = value'): it has no per-instance storage "
                                         "for '__init__' to fill",
                                         f.span);
                continue;
            }
            std::optional<ResolvedType> resolved = resolver.resolve(*inner, diagnostics);
            if (!resolved.has_value()) continue;
            cv.type = *resolved;
            if (mentions_type_param(cv.type.id)) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "class variable '" + f.name + "' cannot mention a type parameter: one value "
                                         "is shared by every parametrization of the class",
                                         f.span);
                continue;
            }
            cv.has_default = true;
            cv.default_expr = f.default_expr;
            cv.annotation = *inner;
            ci.class_vars.push_back(std::move(cv));
            continue;
        }
        ResolvedField rfield;
        rfield.name = f.name;
        rfield.span = f.span;
        // A bare-`Final` field with an initializer names no type of its own: resolve_interface
        // infers it from the initializer (modules.md §8) once every class is resolved.
        const bool bare_final = f.default_expr != nullptr &&
                                natpy::frontend::final_annotation_kind(f.type) == natpy::frontend::FinalAnnotation::Bare;
        std::optional<ResolvedType> resolved = bare_final ? std::nullopt : resolver.resolve(f.type, diagnostics);
        rfield.type = resolved.value_or(ResolvedType{});
        if (std::optional<std::string> misuse = enum_base_marker_misuse(rfield.type, "field type")) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve, *misuse, rfield.span);
        }
        rfield.has_default = f.has_default;
        rfield.default_expr = f.default_expr;
        rfield.annotation = bare_final ? nullptr : f.type;
        rfield.default_factory = f.default_factory;
        rfield.has_default_factory = f.default_factory != nullptr;
        rfield.compare = f.compare;
        rfield.repr = f.repr;
        rfield.init = f.init;
        rfield.hash = f.hash;
        rfield.is_final = f.is_final;
        if (bare_final) {
            ci.fields.push_back(std::move(rfield));
            continue;
        }
        if (is_class_constant_field(ci, rfield, resolver)) {
            ci.class_constants.push_back(std::move(rfield));
            continue;
        }

        ci.fields.push_back(std::move(rfield));
    }

    // Class-body PEP-695 `type X = <value>` aliases (ClassInterface::
    // type_aliases' own comment): resolved the same way a bare type
    // expression is resolved anywhere else (annotations, module-level
    // aliases) -- `resolver.resolve` needs no special class-scope
    // registration since the RHS (`_GridBaseAP` for `type AP =
    // _GridBaseAP`) is just an ordinary already-declared name.
    for (const natpy::frontend::TypeAliasInfo& alias : cls.type_aliases) {
        std::optional<ResolvedType> resolved_alias = resolver.resolve(alias.value, diagnostics);
        if (resolved_alias.has_value()) {
            ci.type_aliases[alias.name] = *resolved_alias;
        }
    }

    for (const FunctionSig& method : cls.methods) {
        // v1 limitation (function-decorators.md §1): custom decorators on
        // methods are rejected at the interface stage rather than silently
        // ignored -- the S6 method path (receiver threading through the
        // adapter) is the next step after free functions.
        if (!method.decorator_apps.empty()) {
            diagnostics.emplace_back(
                Severity::Error, Stage::Resolve,
                "method '" + cls.name + "." + method.name +
                    "' is decorated with a user-defined decorator, which is not yet implemented "
                    "(function-decorators.md §1); decorate free functions only",
                method.span);
        }
        ResolvedFunction method_rf = resolve_function(method, /*is_method=*/true, resolver, diagnostics);
        if (method.overloads.empty()) expand_union_param_overloads(method, method_rf, /*is_method=*/true, diagnostics);
        ci.methods.push_back(std::move(method_rf));
        if (method.is_lru_cached && (ci.is_value_type || !ci.type_params.empty())) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "@lru_cache on '" + cls.name + "." + method.name +
                                         "': only a method of a non-generic reference class can be cached",
                                     method.span);
        }
    }

    // operators-dunders.md §4: reject any of this class's own (not
    // inherited -- ci.methods here holds only cls.methods, this class's own
    // declared methods) in-place dunders when the class itself is immutable.
    if (is_immutable_type(ci)) {
        for (const FunctionSig& method : cls.methods) {
            if (is_inplace_dunder_name(method.name)) {
                diagnostics.emplace_back(
                    Severity::Error, Stage::Check,
                    method.name + " cannot be declared on " + cls.name +
                        ": it is an immutable type (fields cannot be mutated in place)",
                    method.span);
            }
        }
    }

    // Properties (plan-properties.md Phase C): group the renamed
    // `__natpy_get_*`/`__natpy_set_*`/`__natpy_del_*` methods (which stay in
    // `ci.methods`, in the same order as `cls.methods`, so the S2 PropertyDecl
    // method indices map 1:1 onto ci.methods) into per-name PropertyInfo
    // entries. Validation here is best-effort and keeps going -- each failure
    // produces a diagnostic but never aborts resolution.
    for (const ClassDecl::PropertyDecl& pd : cls.properties) {
        PropertyInfo info;
        info.name = pd.name;
        if (!pd.getter_method.has_value()) {
            diagnostics.emplace_back(
                Severity::Error, Stage::Check,
                "property '" + pd.name + "' has no getter -- a property requires a @property getter "
                "(add '@property' above a getter method, and attach @<name>.setter/@<name>.deleter "
                "to a method of the same name)",
                cls.span);
            continue;  // a setter/deleter cannot attach without a getter -- drop the whole property
        }
        info.getter = *pd.getter_method;
        info.value_type = ci.methods[info.getter].return_type;
        info.setter_value_type = info.value_type;

        if (pd.setter_method.has_value()) {
            info.setter = *pd.setter_method;
            const ResolvedFunction& setter = ci.methods[*info.setter];
            // `self` is stripped from ResolvedFunction::params, so the value
            // parameter is the first (index 0) of what remains. Its type is
            // independent of the getter's (an asymmetric property).
            if (setter.params.empty()) {
                diagnostics.emplace_back(Severity::Error, Stage::Check,
                                         "property '" + pd.name + "' setter must take a value parameter after 'self'",
                                         setter.span);
            } else {
                info.setter_value_type = setter.params[0].type;
            }
        }
        info.deleter = pd.deleter_method;
        ci.properties.push_back(std::move(info));
    }

    std::set<std::string> declared;
    auto declare = [&](const std::string& name, const natpy::diagnostics::SourceSpan& span) {
        if (declared.insert(name).second) return;
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "'" + cls.name + "." + python_method_name(name) + "' is declared twice in the class", span);
    };
    for (const Field& f : cls.fields) declare(f.name, f.span);
    for (const FunctionSig& m : cls.methods) {
        declare(m.property_kind == PropertyKind::Getter ? python_method_name(m.name) : m.name, m.span);
    }

    if (owns_active_type_params) resolver.clear_active_type_params();
    return ci;
}

// ---- FP_iface: canonical serialization + hash ----------------------------

std::string canonical_type_ref(const ResolvedType& t) { return canonical_resolved_type(t); }

std::string join_type_params(const std::vector<ResolvedTypeParam>& type_params) {
    std::string out;
    for (size_t i = 0; i < type_params.size(); ++i) {
        if (i != 0) out += ",";
        out += type_params[i].name + ":bound_name=" + type_params[i].bound_name.value_or("-") +
               ":bound=" + (type_params[i].bound.has_value() ? canonical_resolved_type(*type_params[i].bound) : "-") +
               ":constraints=(";
        for (const ResolvedType& c : type_params[i].constraints) out += canonical_resolved_type(c) + ",";
        out += "):default=" +
               (type_params[i].default_value.has_value() ? canonical_resolved_type(*type_params[i].default_value)
                                                           : "-");
    }
    return out;
}

std::string canonical_store_summary(const StoreSummary& s) {
    std::string out = std::string(s.top ? "T" : "") + (s.type_callbacks ? "C" : "") + (s.receiver_callbacks ? "R" : "") +
                      (s.synchronizes ? "S" : "") + "[";
    for (const std::string& n : s.fields) out += n + ",";
    out += "|";
    for (const std::string& n : s.self_fields) out += n + ",";
    out += "|";
    for (const std::string& n : s.globals) out += n + ",";
    return out + "]";
}

std::string canonical_function(const ResolvedFunction& fn) {
    std::ostringstream out;
    out << "fn:" << fn.name << "(";
    for (const ResolvedParam& p : fn.params) {
        out << p.name << ":" << canonical_type_ref(p.type) << ":pass=" << static_cast<int>(p.passing)
            << ":own=" << static_cast<int>(p.ownership) << ":def=" << (p.has_default ? "1" : "0")
            << ":hoist=" << (p.should_hoist_default ? "1" : "0") << ":cell=" << p.default_cell
            << ":kind=" << static_cast<int>(p.kind) << ",";
    }
    out << ")->" << canonical_type_ref(fn.return_type) << ":none=" << fn.returns_none
        << ":static=" << fn.is_static << ":cls=" << fn.is_classmethod << ":clsval=" << fn.uses_cls_value << ":dispatch=" << fn.dispatches
        << ":slot=" << fn.has_static_slot << fn.has_reflected_slot << ":ovl=" << fn.is_overload
        << ":abs=" << fn.is_abstract << ":stub=" << fn.is_stub << ":inline=" << fn.is_inline << ":noexcept=" << static_cast<int>(fn.noexcept_spec) << ":nothrow=" << fn.nothrow
        << ":gnothrow=" << fn.gen_body_nothrow << ":dnothrow=" << fn.defaults_nothrow
        << ":nxinf=" << fn.noexcept_inferred << ":stores=" << canonical_store_summary(fn.store_effects)
        << ":final=" << fn.is_final << ":lru=" << fn.is_lru_cached << "/" << fn.lru_cache_maxsize
        << ":unionexp=" << fn.is_union_expansion << ":noreturn=" << fn.is_noreturn
        << ":loopsafe=" << fn.loop_safe << ":tparams=" << join_type_params(fn.type_params) << ":overloads(";
    for (const ResolvedFunction& ov : fn.overloads) out << ov.overload_index << ov.cpp_suffix << canonical_function(ov);
    out << ");";
    return out.str();
}

std::string canonical_interface_string(const ResolvedInterface& iface, const ModuleOutline& outline,
                                        const std::map<std::string, ResolvedInterface>& already_resolved_imports) {
    std::ostringstream out;
    const auto write_includes = [&](const std::vector<natpy::frontend::CppIncludeSpec>& specs) {
        for (const natpy::frontend::CppIncludeSpec& spec : specs) {
            out << "[" << spec.header << ":cpp_only=" << spec.cpp_only << ":";
            for (const natpy::frontend::CppIncludeCapture& cap : spec.undef_capture) {
                out << cap.symbol << "=" << cap.cpp_type.value_or("-") << ",";
            }
            out << "]";
        }
    };
    out << "module:" << iface.dotted_name << "\n";
    out << "cpp_includes:";
    write_includes(iface.cpp_includes);
    out << "\n";

    out << "classes[\n";
    for (const auto& [name, cls] : iface.classes) {
        out << "class:" << name << ":cat=" << static_cast<int>(cls.category) << ":value=" << cls.is_value_type
            << ":iface=" << cls.is_interface << ":final=" << cls.is_final
            << ":fdnothrow=" << cls.field_defaults_nothrow << ":tglue=" << cls.trusted_glue << ":dataclass=" << cls.dataclass.present << ","
            << cls.dataclass.frozen << "," << cls.dataclass.eq << "," << cls.dataclass.order << ","
            << cls.dataclass.unsafe_hash << "," << cls.dataclass.init << "," << cls.dataclass.repr << "," << cls.dataclass.match_args
            << ":match_args=" << cls.match_args.has_value();
        for (const std::string& n : cls.match_args.value_or(std::vector<std::string>{})) out << "," << n;
        out << ":cpp_includes=";
        write_includes(cls.cpp_includes);
        out << ":tparams=" << join_type_params(cls.type_params) << ":bases(";
        for (const ResolvedBase& b : cls.bases) out << canonical_type_id(b.id) << "=" << static_cast<int>(b.category) << ",";
        out << ")\n";
        for (const ResolvedField& f : cls.fields) {
            out << "  field:" << f.name << ":" << canonical_type_ref(f.type) << ":default=" << f.has_default
                << ":factory=" << f.has_default_factory << ":compare=" << f.compare << ":repr=" << f.repr << ":init=" << f.init
                << ":hash=" << (f.hash.has_value() ? (*f.hash ? "1" : "0") : "-") << ":cell=" << f.default_cell
                << ":shared=" << f.default_shared << "\n";
        }
        for (const ResolvedField& f : cls.class_constants) {
            out << "  class_const:" << f.name << ":" << canonical_type_ref(f.type) << "\n";
        }
        for (const std::string& n : cls.super_call_names) out << "  super_call:" << n << "\n";
        for (const ResolvedField& f : cls.class_vars) {
            out << "  class_var:" << f.name << ":" << canonical_type_ref(f.type) << ":cell=" << f.default_cell << "\n";
        }
        for (const auto& [alias_name, aliased] : cls.type_aliases) {
            out << "  class_alias:" << alias_name << ":" << canonical_type_ref(aliased) << "\n";
        }
        for (const PropertyInfo& p : cls.properties) {
            out << "  prop:" << p.name << ":" << canonical_type_ref(p.value_type)
                << ":setv=" << canonical_type_ref(p.setter_value_type) << ":get=" << p.getter
                << ":set=" << (p.setter.has_value() ? std::to_string(*p.setter) : "-")
                << ":del=" << (p.deleter.has_value() ? std::to_string(*p.deleter) : "-") << "\n";
        }
        for (const std::string& raw : cls.emit_cpp) {
            out << "  emit_cpp:" << raw << ";\n";
        }
        for (const ResolvedFunction& m : cls.methods) {
            out << "  " << canonical_function(m) << "\n";
        }
    }
    out << "]\n";

    out << "functions[\n";
    for (const auto& [name, fn] : iface.functions) {
        (void)name;
        out << canonical_function(fn) << "\n";
    }
    out << "]\n";

    out << "decorators[\n";
    for (const auto& [name, schema] : iface.decorators) {
        out << "decorator:" << name << ":module=" << schema.defining_module
            << ":origin=" << schema.origin_name << ":factory=" << schema.is_factory << ":args=";
        for (const DecoratorCustomArg& arg : schema.custom_args) {
            out << arg.name << ":default=" << (arg.default_expr != nullptr ? ast_text(*arg.default_expr) : "-")
                << ",";
        }
        out << ":metadata=";
        for (const std::string& attr : schema.read_metadata) out << attr << ",";
        out << ":bare_return=" << schema.bare_return << "\n";
    }
    out << "]\n";

    out << "variables[\n";
    for (const auto& [name, var] : iface.variables) {
        out << "var:" << name << ":" << canonical_type_ref(var) << "\n";
    }
    out << "]\n";

    out << "type_aliases[\n";
    for (const auto& [name, rt] : iface.type_aliases) {
        out << "alias:" << name << ":" << canonical_type_ref(rt) << "\n";
    }
    out << "]\n";

    out << "generic_type_aliases[\n";
    for (const auto& [name, gai] : iface.generic_type_aliases) {
        out << "galias:" << name << ":tparams(";
        for (size_t i = 0; i < gai.type_param_names.size(); ++i) {
            if (i != 0) out << ",";
            out << gai.type_param_names[i];
        }
        out << "):value=" << ast_text(*gai.value)
            << (gai.resolved.has_value() ? ":" + canonical_type_ref(*gai.resolved) : "") << "\n";
    }
    out << "]\n";

    out << "symbols[\n";
    for (const auto& [name, entry] : iface.symbol_table) {
        out << "sym:" << name << ":" << entry.module << ":" << entry.name << "\n";
    }
    out << "]\n";

    out << "literal_finals[\n";
    for (const auto& [name, lit] : iface.literal_final_values) {
        out << "const:" << name << ":" << lit.value << ":" << lit.is_bool << "\n";
    }
    out << "]\n";

    out << "reexports[\n";
    for (const auto& [name, ro] : iface.reexports) {
        out << "reexport:" << name << ":" << ro.module << ":" << ro.name << ":" << static_cast<int>(ro.kind) << "\n";
    }
    out << "]\n";

    // Fold every import's FP_iface in, keyed by dotted module name (sorted --
    // outline.imports is a std::vector in whatever order they were declared,
    // so collect + sort explicitly for determinism independent of
    // declaration order).
    std::vector<std::string> import_modules;
    for (const auto& imp : outline.imports) import_modules.push_back(imp.module);
    std::sort(import_modules.begin(), import_modules.end());
    import_modules.erase(std::unique(import_modules.begin(), import_modules.end()), import_modules.end());
    out << "imports[\n";
    for (const std::string& module : import_modules) {
        out << "import:" << module << ":fp=" << already_resolved_imports.at(module).fp_iface << "\n";
    }
    out << "]\n";

    return out.str();
}

// Mirrors outline.cpp's fnv1a_hash_local -- kept local for the same reason
// (this stage has no other reason to depend on outline.cpp's translation
// unit, and it's a handful of lines).
uint64_t fnv1a_hash_local(const std::string& bytes) {
    constexpr uint64_t offset_basis = 14695981039346656037ULL;
    constexpr uint64_t prime = 1099511628211ULL;
    uint64_t hash = offset_basis;
    for (unsigned char byte : bytes) {
        hash ^= byte;
        hash *= prime;
    }
    return hash;
}

}  // namespace

std::optional<const AstNode*> classvar_annotation_inner(const AstNode* annotation) {
    return classvar_inner_impl(annotation);
}

DataclassHashAction dataclass_hash_action(const ClassInterface& ci) {
    if (!ci.dataclass.present) return DataclassHashAction::Inherit;
    bool own_hash = false;
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == "__hash__") own_hash = true;
    }
    if (own_hash) return DataclassHashAction::Inherit;
    if (ci.dataclass.unsafe_hash) return DataclassHashAction::Synthesize;
    if (!ci.dataclass.eq) return DataclassHashAction::Inherit;
    return ci.dataclass.frozen ? DataclassHashAction::Synthesize : DataclassHashAction::Unhashable;
}

bool dataclass_field_hashed(const ResolvedField& f) { return f.hash.value_or(f.compare); }

namespace {

void collect_dataclass_fields_rec(const ClassInterface& ci, const ClassLookup& find_class,
                                  std::vector<ResolvedField>& out, std::set<std::string>& visited) {
    if (!visited.insert(ci.id.module + ":" + ci.id.name).second) return;
    for (const ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = find_class(b.id);
        if (bci == nullptr) continue;
        const size_t first = out.size();
        collect_dataclass_fields_rec(*bci, find_class, out, visited);
        // `D[int]`'s field `x: T` is an `int` of the class that derives from it.
        for (size_t i = first; i < out.size(); ++i) {
            out[i].type = substitute_type_params(out[i].type, bci->type_params, b.id.args, classified_by(find_class));
        }
    }
    if (!ci.is_value_type && !ci.dataclass.present) return;
    for (const ResolvedField& f : ci.fields) {
        auto it = std::find_if(out.begin(), out.end(), [&](const ResolvedField& g) { return g.name == f.name; });
        if (it != out.end()) {
            *it = f;
        } else {
            out.push_back(f);
        }
    }
}

}  // namespace

std::vector<ResolvedField> dataclass_fields(const ClassInterface& ci, const ClassLookup& find_class) {
    std::vector<ResolvedField> out;
    std::set<std::string> visited;
    collect_dataclass_fields_rec(ci, find_class, out, visited);
    return out;
}

const ResolvedFunction* dataclass_post_init(const ClassInterface& ci, const ClassLookup& find_class, TypeId* owner) {
    for (const TypeId& id : class_mro(ci.id, find_class)) {
        const ClassInterface* cls = id.module == ci.id.module && id.name == ci.id.name ? &ci : find_class(id);
        if (cls == nullptr) continue;
        for (const ResolvedFunction& m : cls->methods) {
            if (m.name != "__post_init__") continue;
            if (owner != nullptr) *owner = cls->id;
            return &m;
        }
    }
    // A value type's base is no part of class_mro.
    if (!ci.is_value_type || ci.bases.empty()) return nullptr;
    const ClassInterface* base = find_class(ci.bases[0].id);
    return base != nullptr ? dataclass_post_init(*base, find_class, owner) : nullptr;
}

bool dataclass_init_is_method(const ClassInterface& ci, const ClassLookup& find_class) {
    if (dataclass_post_init(ci, find_class) != nullptr) return true;
    const std::vector<ResolvedField> fields = dataclass_fields(ci, find_class);
    return std::any_of(fields.begin(), fields.end(), [](const ResolvedField& f) { return !f.init; });
}

namespace {

bool inline_type_is_standard_layout(const TypeId& id, const ClassLookup& find_class) {
    if (id.module.empty() && id.name == "tuple") {
        // `std::tuple` of two or more slots keeps them in more than one class of its own hierarchy
        // (libc++'s leaves, libstdc++'s recursive `_Tuple_impl`, MSVC's recursive base), so it is
        // never standard-layout, whatever the slots; an empty or one-slot tuple is when its slot is.
        if (id.args.size() > 1) return false;
        for (const TypeId& a : id.args) {
            if (!inline_type_is_standard_layout(a, find_class)) return false;
        }
        return true;
    }
    if (id.module.empty() && id.name == "Callable") return false;  // holds a std::function: libstdc++'s has two classes with fields
    const ClassInterface* ci = find_class(id);
    if (ci == nullptr || !ci->is_value_type) return true;
    int classes_with_fields = 0;
    for (const ClassInterface* cur = ci; cur != nullptr; cur = cur->bases.empty() ? nullptr : find_class(cur->bases[0].id)) {
        if (!cur->fields.empty()) ++classes_with_fields;
    }
    if (classes_with_fields > 1) return false;
    for (const ResolvedField& f : dataclass_fields(*ci, find_class)) {
        TypeId field_id = substitute_type_params(f.type.id, ci->type_params, id.args);
        if (!inline_type_is_standard_layout(field_id, find_class)) return false;
    }
    return true;
}

}  // namespace

bool value_type_is_standard_layout(const ClassInterface& ci, const std::vector<TypeId>& args,
                                   const ClassLookup& find_class) {
    TypeId id = ci.id;
    id.args = args;
    return inline_type_is_standard_layout(id, find_class);
}

bool is_aggregate_param_type(const ResolvedType& type) {
    if (type.nullable || type.is_type_param || type.is_generator || is_native_cpp(type)) return false;
    if (type.id.module.empty() && type.id.name == "tuple") return true;
    const std::string& n = type.id.name;
    return type.category == TypeCategory::Value && n != "int" && n != "float" && n != "bool";
}

std::optional<ParamPassing> aggregate_param_passing(const ResolvedType& type, bool in_generator,
                                                    const ClassLookup& lookup) {
    if (!is_aggregate_param_type(type)) return std::nullopt;
    const bool is_tuple = type.id.module.empty() && type.id.name == "tuple";
    if (!is_tuple) {
        const ClassInterface* ci = lookup(type.id);
        if (ci == nullptr || is_erased_enum_kind(ci->enum_kind)) return std::nullopt;
    }
    if (in_generator) return is_tuple ? type.passing() : ParamPassing::ByValue;
    return ParamPassing::ConstRef;
}

std::vector<ResolvedParam> dataclass_init_params(const std::vector<ResolvedField>& fields, const TypeId& owner) {
    std::vector<ResolvedParam> params;
    for (const ResolvedField& f : fields) {
        if (!f.init) continue;
        ResolvedParam p;
        p.name = f.name;
        p.type = f.type;
        p.passing = f.type.passing();
        p.has_default = f.has_default;
        p.default_expr = f.default_expr;
        if (f.has_default) p.dataclass_default_owner = owner;
        p.span = f.span;
        params.push_back(std::move(p));
    }
    return params;
}

std::optional<std::vector<std::string>> class_match_args(const ClassInterface& ci, const ClassLookup& find_class) {
    for (const TypeId& id : class_mro(ci.id, find_class)) {
        const ClassInterface* cls = find_class(id);
        if (cls == nullptr) continue;
        if (cls->match_args.has_value()) return cls->match_args;
        if (!cls->dataclass.present || !cls->dataclass.match_args) continue;
        std::vector<std::string> names;
        for (const ResolvedParam& p : dataclass_init_params(dataclass_fields(*cls, find_class), cls->id)) names.push_back(p.name);
        return names;
    }
    return std::nullopt;
}

Constructor constructor_of(const ClassInterface& ci, const ClassLookup& find_class) {
    std::vector<TypeId> chain = class_mro(ci.id, find_class);
    if (ci.is_value_type) {  // whose bases, value types too, an MRO leaves out
        for (const ClassInterface* cur = &ci; cur != nullptr && !cur->bases.empty(); cur = find_class(cur->bases[0].id)) {
            chain.push_back(cur->bases[0].id);
        }
    }
    for (size_t i = 0; i < chain.size(); ++i) {
        if (is_builtin_exception_id(chain[i])) return {Constructor::Kind::Exception};
        const ClassInterface* cur = i == 0 ? &ci : find_class(chain[i]);
        if (cur == nullptr) continue;  // a marker such as `Enum`
        const auto init = std::find_if(cur->methods.begin(), cur->methods.end(),
                                       [](const ResolvedFunction& m) { return m.name == "__init__"; });
        if (init != cur->methods.end()) return {Constructor::Kind::Init, cur, &*init};
        if (cur->dataclass.present && cur->dataclass.init) return {Constructor::Kind::Dataclass, cur};
    }
    return {};
}

std::optional<std::vector<ResolvedParam>> constructor_params(const ClassInterface& ci, const ClassLookup& find_class) {
    const Constructor constructor = constructor_of(ci, find_class);
    if (constructor.kind == Constructor::Kind::Init) return constructor.init->params;
    if (constructor.kind != Constructor::Kind::Dataclass) return std::nullopt;
    return dataclass_init_params(dataclass_fields(*constructor.owner, find_class), ci.id);
}

bool exception_ctor_is_builtin(const ClassInterface& ci, const ClassLookup& find_class) {
    return constructor_of(ci, find_class).kind == Constructor::Kind::Exception;
}

bool dataclass_synthesizes_dunder(const ClassInterface& ci, const std::string& name) {
    if (!ci.dataclass.present) return false;
    if (name == "__eq__") return ci.dataclass.eq;
    if (name == "__repr__") return ci.dataclass.repr;
    if (name == "__hash__") return dataclass_hash_action(ci) != DataclassHashAction::Inherit;
    if (name == "__lt__" || name == "__le__" || name == "__gt__" || name == "__ge__") return ci.dataclass.order;
    return false;
}

// ---- user-defined decorator synthesis (function-decorators.md §5) -------

// The boxed `object | None` element type the wrapper's *args/**kwargs
// collections carry (function-decorators.md §6) -- `natpy_box()` produces a
// `Ref<object>` which converts to `NullableRef<object>`.
ResolvedType decorator_boxed_element_type() {
    ResolvedType t;
    t.id = TypeId{"", "object", {}};
    t.id.nullable = true;
    t.category = TypeCategory::Reference;
    t.nullable = true;
    return t;
}

// Synthesized C++-default AST constants for the wrapper template's hidden
// params (synthesize_wrapper_template's trailing-default run; never observed,
// since every application binds every param explicitly). `""` for a metadata
// str param; an empty `List` literal for the `*args` collector -- each renders
// via the existing render_default_value_expr machinery (emit_header.cpp).
// Cheap owning ASTs: only a `kind` + `value`/`elts` field is consulted by
// that renderer.
const natpy::frontend::AstNode* make_default_str_constant(const natpy::diagnostics::SourceSpan& span) {
    auto* c = new natpy::frontend::AstNode("Constant", span);
    c->set_field("value", natpy::frontend::AstValue(std::string("")));
    return c;
}
const natpy::frontend::AstNode* make_default_empty_list_constant(const natpy::diagnostics::SourceSpan& span) {
    auto* l = new natpy::frontend::AstNode("List", span);
    l->set_field("elts", natpy::frontend::AstValue(std::vector<natpy::frontend::AstValue>{}));
    return l;
}

// Synthesizes the shared wrapper template ResolvedFunction for `schema`
// (function-decorators.md §5): a generic free function `template<typename R>`
// whose params are [func adapter, custom args..., metadata str params...,
// *args, **kwargs]. Only `R` (the template's TypeVar) becomes a C++ template
// parameter; `**P` is erased. The adapter param is
// `Callable[[list[object | None], dict[str, object | None]], R]`, so the
// wrapper body's `func(*args, **kwargs)` lowers to a plain two-argument
// `func(__args, __kwargs)` call through `std::function`.
ResolvedFunction synthesize_wrapper_template(const DecoratorSchema& schema, TypeResolver& resolver,
                                             DiagnosticSink& diagnostics) {
    ResolvedFunction wf;
    wf.name = schema.name + "__natpy_wrapper";
    wf.span = schema.span;

    ResolvedTypeParam rtp;
    rtp.name = schema.return_var;
    wf.type_params.push_back(std::move(rtp));

    ResolvedType r_type;
    r_type.id = TypeId{"", schema.return_var, {}};
    r_type.id.is_type_param = true;
    r_type.is_type_param = true;
    wf.return_type = r_type;

    ResolvedType elem = decorator_boxed_element_type();
    TypeId str_id{"builtins", "str", {}};
    TypeId list_id = list_class_type_id({elem.id});
    TypeId dict_id = dict_class_type_id({str_id, elem.id});
    TypeId callable_id{"", "Callable", {list_id, dict_id, r_type.id}};

    ResolvedParam func_p;
    func_p.name = schema.func_param;
    func_p.span = schema.span;
    func_p.type = ResolvedType{callable_id, TypeCategory::Reference};
    func_p.passing = func_p.type.passing();
    wf.params.push_back(std::move(func_p));

    for (const DecoratorCustomArg& custom : schema.custom_args) {
        ResolvedParam p;
        p.name = custom.name;
        p.span = schema.span;
        if (custom.type_ann != nullptr) {
            p.type = resolver.resolve(custom.type_ann, diagnostics).value_or(ResolvedType{});
        }
        p.passing = p.type.passing();
        p.has_default = custom.default_expr != nullptr;
        p.default_expr = custom.default_expr;
        wf.params.push_back(std::move(p));
    }

    // Metadata attributes read off the callable parameter inside the wrapper
    // body (function-decorators.md §10) -- hidden `str` params appended after
    // the custom args, bound to the decorated function's own metadata at each
    // application. Sorted for deterministic emission.
std::vector<std::string> metadata_attrs(schema.read_metadata.begin(), schema.read_metadata.end());
    std::sort(metadata_attrs.begin(), metadata_attrs.end());
    // A custom-argument default (shape B) may precede these in the
    // signature, and C++ requires every later parameter to carry a default
    // too -- an empty string (never observed: every application always
    // binds every metadata param explicitly) keeps the trailing-default run
    // valid (render_params's own trailing-default comment).
    for (const std::string& attr : metadata_attrs) {
        ResolvedParam p;
        p.name = "__natpy_" + attr;
        p.span = schema.span;
        p.type = ResolvedType{str_id, TypeCategory::Reference};
        p.passing = p.type.passing();
        p.has_default = true;
        p.default_expr = make_default_str_constant(schema.span);
        wf.params.push_back(std::move(p));
    }

    ResolvedParam args_p;
    args_p.name = schema.args_param;
    args_p.span = schema.span;
    args_p.kind = natpy::frontend::ParamKind::VarArg;
    args_p.type = ResolvedType{list_id, TypeCategory::Reference};
    args_p.variadic_element_type = elem;
    args_p.passing = args_p.type.passing();
    // Same trailing-default rule as the metadata params above: an empty-list
    // default (never observed, for the same reason) lets a preceding custom
    // arg's default coexist with this `*args` slot in the forward declaration.

    args_p.has_default = true;
    args_p.default_expr = make_default_empty_list_constant(schema.span);
    wf.params.push_back(std::move(args_p));

    ResolvedParam kwargs_p;
    kwargs_p.name = schema.kwargs_param;
    kwargs_p.span = schema.span;
    kwargs_p.kind = natpy::frontend::ParamKind::KwArg;
    kwargs_p.type = ResolvedType{dict_id, TypeCategory::Reference};
    kwargs_p.variadic_element_type = elem;
    kwargs_p.passing = kwargs_p.type.passing();
    wf.params.push_back(std::move(kwargs_p));

    return wf;
}

// Validates one decorator *application* (`@<name>(...)` on a function) against
// its schema (function-decorators.md §3/§7): custom args are keyword-only,
// values must be compile-time constants, unknown names and missing required
// args are errors. `app_span`/`app_args` come from FunctionSig::decorator_apps.
bool validate_decorator_application(const DecoratorSchema& schema, const std::vector<natpy::frontend::DecoratorArg>& app_args,
                                    const natpy::diagnostics::SourceSpan& app_span, DiagnosticSink& diagnostics) {
    std::set<std::string> seen;
    if (!schema.is_factory && !app_args.empty()) {
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                  "decorator '@" + schema.name + "' takes no arguments: only a factory, whose first parameter "
                                  "is '" + schema.func_param + ": Callable[P, R] | None = None', does (function-decorators.md §3)",
                                  app_span);
        return false;
    }
    for (const natpy::frontend::DecoratorArg& a : app_args) {
        if (!a.name.has_value()) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                      "decorator '@" + schema.name + "' custom arguments must be passed by keyword "
                                      "(function-decorators.md §7)",
                                      a.span);
            return false;
        }
        bool known = false;
        for (const DecoratorCustomArg& custom : schema.custom_args) {
            if (custom.name == *a.name) known = true;
        }
        if (!known) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                      "decorator '@" + schema.name + "' does not take a custom argument '" + *a.name +
                                          "' (function-decorators.md §7)",
                                      a.span);
            return false;
        }
        if (!seen.insert(*a.name).second) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                      "duplicate custom argument '" + *a.name + "' on decorator '@" + schema.name +
                                          "' (function-decorators.md §7)",
                                      a.span);
            return false;
        }
        if (!decorator_arg_is_constant(*a.value)) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                      "decorator custom argument '" + *a.name + "' on '@" + schema.name +
                                          "' must be a compile-time constant (literal or 'None'); no variables or "
                                          "function calls (function-decorators.md §7)",
                                      a.span);
            return false;
        }
    }
    for (const DecoratorCustomArg& custom : schema.custom_args) {
        if (custom.default_expr == nullptr && seen.count(custom.name) == 0) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                      "decorator '@" + schema.name + "' is missing required custom argument '" +
                                          custom.name + "' (function-decorators.md §7)",
                                      app_span);
            return false;
        }
    }
    return true;
}

// The compiler-recognized decorator names that are folded into declaration
// metadata (outline.cpp's is_recognized_compiler_decorator, kept in sync
// by hand the same way every other duplicate list is) -- excluded from the
// "unknown user-defined decorator" rejection below.
const std::set<std::string> kRecognizedCompilerDecorators = {
    "property", "staticmethod", "classmethod", "overload", "abstractmethod",
    "final", "__inline__", "__noexcept__", "__opaque_body__", "lru_cache", "cache"};

// Rejects one decorator_list's applications whose callee resolves to no local
// or imported decorator contract and is not a compiler-recognized decorator
// (function-decorators.md §3: "v1 never silently ignores an unrecognized
// decorator"). Property setter/deleter attributes remain compiler-recognized;
// qualified module attributes are retained for imported decorator resolution.
void reject_unknown_decorators(const AstNode& function, const std::set<std::string>& module_fn_names,
                               DiagnosticSink& diagnostics) {
    for (const AstNode& deco : function.nodes("decorator_list")) {
        const AstNode& callee_node = natpy::frontend::decorator_callee(deco);
        if (callee_node.kind() != "Name") continue;
        const std::string callee = callee_node.string_field("id").value_or("");
        if (kRecognizedCompilerDecorators.count(callee) != 0 || module_fn_names.count(callee) != 0) continue;
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                              "decorator '@" + callee + "' is not a valid user-defined decorator definition "
                              "(function-decorators.md §3)",
                              deco.span());
    }
}

// Walks every decorated function/method's decorator_list in the module (both
// module-level defs and class-body methods) rejecting applications of names
// that are neither recognized compiler decorators nor same-module templates --
// see reject_unknown_decorators.

void check_unknown_decorator_applications(const ModuleOutline& outline, const std::set<std::string>& module_fn_names,
                                          DiagnosticSink& diagnostics) {
    for (const AstNode& node : outline.ast.nodes("body")) {
        if (node.kind() == "ClassDef") {
            for (const AstNode& member : node.nodes("body")) {
                if (member.kind() != "FunctionDef") continue;
                reject_unknown_decorators(member, module_fn_names, diagnostics);
            }
            continue;
        }
        if (node.kind() != "FunctionDef") continue;
        reject_unknown_decorators(node, module_fn_names, diagnostics);
    }
}

namespace {
bool same_enum_value(const ResolvedEnumMember& a, const ResolvedEnumMember& b) {
    return (a.int_value.has_value() && a.int_value == b.int_value) || (a.str_value.has_value() &&
        a.str_value == b.str_value);
}
}  // namespace

std::vector<size_t> iterated_enum_members(const ClassInterface& ci) {
    std::vector<size_t> out;
    for (size_t i = 0; i < ci.enum_members.size(); ++i) {
        const auto end = ci.enum_members.begin() + static_cast<std::ptrdiff_t>(i);
        if (std::none_of(ci.enum_members.begin(), end,
                         [&](const ResolvedEnumMember& e) { return same_enum_value(ci.enum_members[i], e); })) {
            out.push_back(i);
        }
    }
    return out;
}

// The interface that declares what `own` calls `name`, which becomes the name it has there.
static const ResolvedInterface& declaring_interface(std::string& name, const ResolvedInterface& own,
                                                    const std::map<std::string, ResolvedInterface>& imports) {
    auto sym = own.symbol_table.find(name);
    if (sym == own.symbol_table.end() || sym->second.module == own.dotted_name) return own;
    name = sym->second.name;
    return imports.at(sym->second.module);
}

bool default_is_evaluated_once(const AstNode& d, const ResolvedInterface& own,
                        const std::map<std::string, ResolvedInterface>& imports) {
    const std::string& k = d.kind();
    auto any_child = [&](std::initializer_list<const char*> node_fields, std::initializer_list<const char*> list_fields) {
        for (const char* f : node_fields) {
            if (default_is_evaluated_once(d.node(f), own, imports)) return true;
        }
        for (const char* f : list_fields) {
            for (const AstNode& v : d.nodes(f)) {
                if (default_is_evaluated_once(v, own, imports)) return true;
            }
        }
        return false;
    };
    if (k == "Constant") return false;
    if (k == "UnaryOp") return any_child({"operand"}, {});
    if (k == "BinOp") return any_child({"left", "right"}, {});
    if (k == "BoolOp") return any_child({}, {"values"});
    if (k == "Compare") return any_child({"left"}, {"comparators"});
    if (k == "IfExp") return any_child({"test", "body", "orelse"}, {});
    if (k == "Tuple") return !d.list("elts").empty();
    if (k == "Name") {
        std::string name = d.string_field("id").value_or("");
        const ResolvedInterface& origin = declaring_interface(name, own, imports);
        if (origin.classes.count(name) != 0 || origin.functions.count(name) != 0) return false;
        auto var = origin.variables.find(name);
        return var == origin.variables.end() || !var->second.is_final;
    }
    if (k == "Attribute") {
        const AstNode& base = d.node("value");
        if (base.kind() != "Name") return true;
        std::string base_name = base.string_field("id").value_or("");
        const ResolvedInterface& origin = declaring_interface(base_name, own, imports);
        return origin.classes.count(base_name) == 0;
    }
    return true;
}

namespace {

// Whether default `d` of a parameter of type `slot` has a C++ spelling every module can write from its syntax: None, a
// literal, `()`, a `Final` module constant, or a member of the enum the parameter takes. Any other default is read from
// its cell, which a caller in another module reaches too (functions-and-calls.md §6).
bool default_is_spelled_inline(const AstNode& d, const ResolvedType& slot, const ResolvedInterface& own,
                               const std::map<std::string, ResolvedInterface>& imports) {
    const std::string& k = d.kind();
    if (default_is_evaluated_once(d, own, imports)) return false;
    if (k == "Constant" || k == "Tuple") return true;
    if (k == "UnaryOp") {
        const AstNode& op = d.node("op");
        const AstNode& operand = d.node("operand");
        return op.kind() == "USub" && operand.kind() == "Constant";
    }
    if (k != "Name" && k != "Attribute") return false;
    // A name that is not evaluated once is declared by some interface, and one with an attribute is a class.
    std::string name = (k == "Name" ? d : d.node("value")).string_field("id").value_or("");
    const ResolvedInterface& origin = declaring_interface(name, own, imports);
    if (k == "Name") return origin.variables.count(name) != 0;
    return origin.classes.at(name).enum_kind != EnumKind::None && slot.id.module == origin.dotted_name && slot.id.name == name;
}

bool ast_mentions_name(const AstNode& n, const std::set<std::string>& names) {
    if (n.kind() == "Name" && names.count(n.string_field("id").value_or("")) != 0) return true;
    return any_child(n, [&](const AstNode& c) { return ast_mentions_name(c, names); });
}

bool names_type_param(const TypeId& id, const std::string& name) {
    return (id.is_type_param && id.name == name) ||
           std::any_of(id.args.begin(), id.args.end(), [&](const TypeId& a) { return names_type_param(a, name); });
}

std::string default_cell_name(const std::vector<std::string>& path, const std::string& param) {
    // Length-prefixed segments: no two (qualified name, parameter) pairs share a spelling.
    // A parameter default and a class-body value (no parameter) use distinct stems.
    std::string name = param.empty() ? "__natpy_classattr" : "__natpy_default";
    for (const std::string& seg : path) name += "_" + std::to_string(seg.size()) + seg;
    return param.empty() ? name : name + "_" + std::to_string(param.size()) + param;
}

// Gives every default that is not spelled inline (default_is_spelled_inline) its once-evaluated cell. A default whose type or expression
// depends on a type parameter has one value per C++ instantiation: it keeps the per-instantiation hoisting, or its cell is
// a function template (functions-and-calls.md §6).
void assign_default_cells(ResolvedInterface& result, const std::map<std::string, ResolvedInterface>& imports,
                          DiagnosticSink& diagnostics) {
    std::map<std::pair<int, int>, std::string> cells;  // by where the default is written
    auto assign = [&](ResolvedFunction& fn, const std::vector<std::string>& path,
                      const std::vector<ResolvedTypeParam>& class_type_params) {
        // The signatures a call reaches: an overloaded or union-expanded function itself is none.
        std::vector<ResolvedFunction*> variants;
        for (ResolvedFunction& ov : fn.overloads) variants.push_back(&ov);
        if (variants.empty()) variants.push_back(&fn);
        for (ResolvedParam& p : fn.params) p.default_module = result.dotted_name;
        for (ResolvedFunction* v : variants) {
            for (ResolvedParam& p : v->params) p.default_module = result.dotted_name;
        }
        for (size_t i = 0; i < fn.params.size(); ++i) {
            ResolvedParam& own = fn.params[i];
            const AstNode* const written = own.default_expr;
            if (written == nullptr) continue;
            const std::string& kind = written->kind();
            if ((kind == "Constant" || kind == "UnaryOp") && default_is_spelled_inline(*written, own.type, result, imports)) continue;
            // The variants that take the default, by the type they give the parameter.
            std::vector<std::vector<ResolvedFunction*>> by_type;
            for (ResolvedFunction* v : variants) {
                if (v->params[i].default_expr != written) continue;
                auto same = std::find_if(by_type.begin(), by_type.end(), [&](const std::vector<ResolvedFunction*>& group) {
                    return canonical_type_ref(group.front()->params[i].type) == canonical_type_ref(v->params[i].type);
                });
                if (same == by_type.end()) by_type.push_back({v});
                else same->push_back(v);
            }
            const bool evaluated_once = default_is_evaluated_once(*written, result, imports);
            if (by_type.size() > 1 && evaluated_once) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "unsupported default value expression: parameter '" + own.name +
                                             "' takes a different type in each overload, so its default, which CPython evaluates "
                                             "once when the function is defined, has no single type -- use a literal or None default",
                                         own.span);
                continue;
            }
            // A default is typed and emitted for the type it is given, so each type but the first has an expression of its own.
            bool original_taken = !fn.is_union_expansion && !fn.overloads.empty();  // by the implementation, for its type
            for (size_t g = 0; g < by_type.size(); ++g) {
                const std::vector<ResolvedFunction*>& group = by_type[g];
                const ResolvedType type = group.front()->params[i].type;
                const AstNode* expr = written;
                if (original_taken && !(g == 0 && canonical_type_ref(type) == canonical_type_ref(own.type))) {
                    expr = natpy::frontend::clone_ast_node(*written).release();  // lives as long as the outline's own
                }
                original_taken = true;
                const std::string suffix = g == 0 ? "" : "_" + std::to_string(g);
                for (ResolvedFunction* v : group) {
                    ResolvedParam& p = v->params[i];
                    p.default_expr = expr;
                    std::vector<ResolvedType> args;
                    for (const std::vector<ResolvedTypeParam>* list : {&class_type_params, &std::as_const(v->type_params)}) {
                        for (const ResolvedTypeParam& tp : *list) {
                            if (!names_type_param(type.id, tp.name) && !ast_mentions_name(*expr, {tp.name})) continue;
                            ResolvedType arg;
                            arg.id = TypeId{"", tp.name, {}, /*is_type_param=*/true};
                            arg.is_type_param = true;
                            args.push_back(std::move(arg));
                        }
                    }
                    if (!args.empty()) {
                        // Such a default may be hoisted behind a `nullptr` sentinel, which a `None` argument would also hit, and
                        // which a fixed tuple or a Callable, held by value, has not.
                        const bool by_value = type.id.module.empty() && (type.id.name == "tuple" || type.id.name == "Callable");
                        if (evaluated_once && p.should_hoist_default && (type.nullable || by_value)) {
                            diagnostics.emplace_back(
                                Severity::Error, Stage::Resolve,
                                "unsupported default value expression: parameter '" + p.name + "' " +
                                    (type.nullable ? "accepts None and its default builds an object whose type"
                                                   : "has a default that is evaluated once, whose type") +
                                    " depends on a type parameter -- default it to None and build the object in the body",
                                p.span);
                        }
                        if (p.should_hoist_default) continue;
                        p.default_cell = default_cell_name(path, p.name) + suffix;
                        p.default_type_args = std::move(args);
                    } else if (!default_is_spelled_inline(*expr, type, result, imports)) {
                        // A method given a second name (desugar_method_alias.h) is one function: both names read one default.
                        const std::pair<int, int> at{written->span().line.value_or(0), written->span().column.value_or(0)};
                        p.default_cell = cells.emplace(at, default_cell_name(path, p.name)).first->second + suffix;
                        // The cell already shares one object across calls: the parameter keeps its own type and its
                        // C++ default argument reads the cell, with no `nullptr` sentinel to confuse with a `None` argument.
                        p.should_hoist_default = false;
                    }
                    own.default_cell = p.default_cell;
                    own.default_type_args = p.default_type_args;
                    own.should_hoist_default = p.should_hoist_default;
                }
            }
        }
    };
    for (auto& [name, fn] : result.functions) assign(fn, {name}, {});
    for (auto& [cls_name, ci] : result.classes) {
        for (ResolvedFunction& m : ci.methods) assign(m, {cls_name, m.name}, ci.type_params);
        if (ci.is_protocol) continue;
        if (ci.enum_kind != EnumKind::None) continue;
        std::set<std::string> tps;
        for (const ResolvedTypeParam& tp : ci.type_params) tps.insert(tp.name);
        // A ClassVar is its cell, whatever its value.
        for (ResolvedField& cv : ci.class_vars) {
            if (!tps.empty() && ast_mentions_name(*cv.default_expr, tps)) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "class variable '" + cv.name + "' cannot be computed from a type parameter: "
                                         "one value is shared by every parametrization of the class",
                                         cv.span);
                continue;
            }
            cv.default_cell = default_cell_name({cls_name, cv.name}, "");
            cv.default_cell_module = result.dotted_name;
        }
        // A class-body default is evaluated once, when the class body runs; every instance starts from it.
        for (ResolvedField& f : ci.fields) {
            if (f.default_expr == nullptr || f.default_factory != nullptr) continue;
            const bool shared = default_is_evaluated_once(*f.default_expr, result, imports);
            bool generic = mentions_type_param(f.type.id) ||
                           (!tps.empty() && ast_mentions_name(*f.default_expr, tps));
            if (generic) {
                if (!shared) continue;
                // A dataclass's own per-parametrization helper covers it (dataclasses.md §6).
                if (ci.dataclass.present) continue;
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "unsupported default value expression: the class-body value of '" +
                                             cls_name + "." + f.name +
                                             "' depends on a type parameter, but CPython evaluates it once for "
                                             "every parametrization of the class -- assign it in '__init__' instead",
                                         f.span);
                continue;
            }
            f.default_cell = default_cell_name({cls_name, f.name}, "");
            f.default_cell_module = result.dotted_name;
            f.default_shared = shared;
        }
    }
}

// Stamps every aggregate parameter's passing convention (value-vs-reference.md §4a). It runs once every
// class -- which tells an erased enum apart -- is resolved, and it reads the type alone, never a body. An
// override takes its base slot's convention, so the two C++ signatures still match: the same type gives
// the same answer anyway, and a slot declared on a bare type parameter (`def m(self, v: T)`, by value in
// C++) makes a concrete override (`def m(self, v: Body)`) take its argument by value too.
void assign_aggregate_param_passing(ResolvedInterface& result,
                                    const std::map<std::string, ResolvedInterface>& already_resolved_imports) {
    const ClassLookup lookup = lookup_among(result.dotted_name, result.classes, already_resolved_imports);
    std::function<void(ResolvedFunction&)> apply = [&](ResolvedFunction& rf) {
        for (ResolvedParam& p : rf.params) {
            if (p.variadic_element_type.has_value() || p.should_hoist_default) continue;
            if (std::optional<ParamPassing> pass = aggregate_param_passing(p.type, rf.suspends(), lookup)) {
                p.passing = *pass;
            }
        }
        for (ResolvedFunction& ov : rf.overloads) apply(ov);
    };
    for (auto& [name, rf] : result.functions) apply(rf);

    std::set<std::string> done;
    std::function<void(ClassInterface&)> visit = [&](ClassInterface& ci) {
        if (!done.insert(ci.name).second) return;
        for (const ResolvedBase& b : ci.bases) {
            if (b.id.module != result.dotted_name) continue;
            visit(result.classes.at(b.id.name));
        }
        for (ResolvedFunction& m : ci.methods) {
            apply(m);
            if (m.is_static || m.is_classmethod || !m.overloads.empty() || !m.type_params.empty()) continue;
            TypeArgs subst;
            const ResolvedFunction* bm = find_declaring_base_method(ci, m.name, lookup, subst);
            if (bm == nullptr || bm->params.size() != m.params.size()) continue;
            for (size_t i = 0; i < m.params.size(); ++i) {
                ResolvedParam& p = m.params[i];
                const ResolvedParam& bp = bm->params[i];
                if (!is_aggregate_param_type(p.type) || bp.kind != p.kind) continue;
                if (bp.type.is_type_param && !bp.type.nullable) {
                    const bool is_tuple = p.type.id.module.empty();  // the one aggregate without a module
                    p.passing = is_tuple ? p.type.passing() : ParamPassing::ByValue;
                } else if (substitute_type_params(bp.type, subst, classified_by(lookup)).id == p.type.id) {
                    p.passing = bp.passing;
                }
            }
        }
    };
    for (auto& [name, ci] : result.classes) visit(ci);
}

}  // namespace

// Leaves the default of a union parameter to the overloads of one arm (unions.md): the one of the default's own type,
// else the first that takes it, else (`None`) the first.
void give_union_defaults_an_arm(const ModuleOutline& outline, ResolvedInterface& result,
                                const std::map<std::string, ResolvedInterface>& imports) {
    const ClassLookup lookup = lookup_among(result.dotted_name, result.classes, imports);
    auto visit = [&](ResolvedFunction& fn) {
        if (!fn.is_union_expansion) return;
        for (size_t i = 0; i < fn.params.size(); ++i) {
            if (fn.params[i].default_expr == nullptr) continue;
            const std::optional<ResolvedType> type =
                infer_final_initializer_type(outline, result, imports, *fn.params[i].default_expr);
            const std::string& kind = fn.params[i].default_expr->kind();  // `[]` and `{}` have no type of their own
            const std::string display = kind == "List" ? "list" : kind == "Dict" ? "dict" : "";
            const TypeId* arm = nullptr;
            for (const ResolvedFunction& ov : fn.overloads) {
                const TypeId& id = ov.params[i].type.id;
                TypeId bare = id;
                bare.nullable = false;
                if (type.has_value() ? bare == type->id : bare.module == "builtins" && bare.name == display) {
                    arm = &id;
                    break;
                }
                if (type.has_value() && arm == nullptr && plan_conversion(type->id, id, lookup).has_value()) arm = &id;
            }
            const TypeId chosen = arm != nullptr ? *arm : fn.overloads[0].params[i].type.id;
            for (ResolvedFunction& ov : fn.overloads) {
                ResolvedParam& p = ov.params[i];
                if (p.type.id == chosen) {
                    fn.params[i].type = p.type;
                    continue;
                }
                p.has_default = p.should_hoist_default = false;
                p.default_expr = nullptr;
            }
        }
    };
    for (auto& [_, fn] : result.functions) visit(fn);
    for (auto& [_, ci] : result.classes) {
        for (ResolvedFunction& m : ci.methods) visit(m);
    }
}

ResolvedInterface resolve_interface(const ModuleOutline& outline,
                                     const std::map<std::string, ResolvedInterface>& already_resolved_imports,
                                     DiagnosticSink& diagnostics) {
    ResolvedInterface result;
    result.dotted_name = outline.dotted_name;
    result.cpp_includes = outline.cpp_includes;

    std::map<std::string, ExternalModuleView> external_views = build_external_views(already_resolved_imports);
    ModuleSymbolContext ctx = build_symbol_context(outline, std::move(external_views));
    TypeResolver resolver(ctx);

    for (const ClassDecl& cls : outline.classes) {
        ClassInterface ci = resolve_class(cls, outline.dotted_name, resolver, diagnostics);
        result.symbol_table[cls.name] = SymbolEntry{outline.dotted_name, cls.name};
        result.classes.emplace(cls.name, std::move(ci));
    }
    // A class that inherits from itself, directly or through its bases (only possible among this module's own
    // classes), is rejected here and loses its bases: every later pass walks the base chain and would not terminate.
    std::vector<std::string> cyclic_classes;
    for (const ClassDecl& cls : outline.classes) {
        std::set<std::string> seen;
        std::vector<std::string> pending{cls.name};
        while (!pending.empty()) {
            std::string current = std::move(pending.back());
            pending.pop_back();
            for (const ResolvedBase& b : result.classes.at(current).bases) {
                if (b.id.module != outline.dotted_name) continue;
                if (seen.insert(b.id.name).second) pending.push_back(b.id.name);
            }
        }
        if (seen.count(cls.name) != 0) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "class '" + cls.name + "' inherits from itself (directly or through its bases)",
                                     cls.span);
            cyclic_classes.push_back(cls.name);
        }
    }
    for (const std::string& name : cyclic_classes) result.classes.at(name).bases.clear();
    for (const ClassDecl& cls : outline.classes) {
        ClassInterface& ci = result.classes.at(cls.name);
        const ClassLookup lookup = lookup_among(outline.dotted_name, result.classes, already_resolved_imports);
        if (!class_mro(ci.id, lookup).empty() || std::any_of(ci.bases.begin(), ci.bases.end(), [&](const ResolvedBase& b) {
                return class_mro(b.id, lookup).empty();  // reported there
            })) {
            continue;
        }
        diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                 "the bases of class '" + cls.name + "' have no consistent method resolution order (CPython "
                                     "raises TypeError): name a class before the classes it derives from",
                                 cls.span);
        ci.bases.clear();
    }
    // A value type is stored where it is used, so one that holds itself -- in a field, a tuple, a base or a value type
    // it holds -- has no finite size. The field is rejected and given another type: later passes walk what a value holds.
    const ClassLookup any_class = lookup_among(outline.dotted_name, result.classes, already_resolved_imports);
    for (const ClassDecl& cls : outline.classes) {
        ClassInterface& ci = result.classes.at(cls.name);
        if (!ci.is_value_type) continue;
        std::set<std::string> seen;
        const std::function<bool(const TypeId&)> holds_ci = [&](const TypeId& id) {
            if (id.module.empty() && id.name == "tuple") return std::any_of(id.args.begin(), id.args.end(), holds_ci);
            const ClassInterface* held = any_class(id);
            if (held == nullptr || !held->is_value_type) return false;
            if (held == &ci) return true;
            if (!seen.insert(canonical_type_id(id)).second) return false;
            const auto of_instance = [&](const TypeId& t) { return substitute_type_params(t, held->type_params, id.args); };
            return std::any_of(held->bases.begin(), held->bases.end(),
                               [&](const ResolvedBase& b) { return holds_ci(of_instance(b.id)); }) ||
                   std::any_of(held->fields.begin(), held->fields.end(),
                               [&](const ResolvedField& f) { return holds_ci(of_instance(f.type.id)); });
        };
        for (ResolvedField& f : ci.fields) {
            if (!holds_ci(f.type.id)) continue;
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "field '" + f.name + "' makes the value type '" + cls.name +
                                         "' hold itself, which has no finite size -- make it a class, or hold it in a list",
                                     cls.span);
            f.type = ResolvedType{TypeId{"", "int", {}}, TypeCategory::Value};
        }
    }
    // Bare-`Final` class-body fields (resolve_class left their type empty): typed from their
    // initializer against the classes just resolved, then split off into the class constants
    // exactly like a `Final[T]` field (is_class_constant_field).
    for (const ClassDecl& cls : outline.classes) {
        ClassInterface& ci = result.classes.at(cls.name);
        for (const Field& f : cls.fields) {
            if (f.default_expr == nullptr ||
                natpy::frontend::final_annotation_kind(f.type) != natpy::frontend::FinalAnnotation::Bare) {
                continue;
            }
            auto it = std::find_if(ci.fields.begin(), ci.fields.end(),
                                   [&](const ResolvedField& rf) { return rf.name == f.name; });
            std::optional<ResolvedType> inferred =
                infer_final_initializer_type(outline, result, already_resolved_imports, *f.default_expr);
            if (!inferred.has_value()) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "cannot infer the type of bare 'Final' field '" + cls.name + "." + f.name +
                                             "' from its initializer -- annotate it 'Final[T]'",
                                         f.span);
                continue;
            }
            it->type = *inferred;
            if (is_class_constant_field(ci, *it, resolver)) {
                ci.class_constants.push_back(std::move(*it));
                ci.fields.erase(it);
            }
        }
    }
    // classes-inheritance.md §1a: instance state comes from at most one base, which is the class's primary base.
    {
        const ClassLookup lookup = lookup_among(outline.dotted_name, result.classes, already_resolved_imports);
        // `name = "a"` in the body of a class whose base declares `name`: another starting value for the base's field.
        std::function<std::optional<ResolvedType>(const ClassInterface&, const std::string&)> held =
            [&](const ClassInterface& ci, const std::string& name) -> std::optional<ResolvedType> {
            for (const ResolvedBase& b : ci.bases) {
                const ClassInterface* bci = lookup(b.id);
                if (bci == nullptr) continue;
                auto own = std::find_if(bci->fields.begin(), bci->fields.end(), [&](const ResolvedField& f) { return f.name == name; });
                const std::optional<ResolvedType> type = own != bci->fields.end() ? own->type : held(*bci, name);
                if (type.has_value()) return substitute_type_params(*type, bci->type_params, b.id.args, classified_by(lookup));
            }
            return std::nullopt;
        };
        for (const ClassDecl& cls : outline.classes) {
            ClassInterface& ci = result.classes.at(cls.name);
            // A dataclass's own fields are the annotated ones, so there it would change nothing an instance starts from.
            if (ci.enum_kind != EnumKind::None || ci.dataclass.present) continue;
            for (const ClassDecl::EnumMember& assigned : cls.enum_members) {
                const std::optional<ResolvedType> type = held(ci, assigned.name);
                if (!type.has_value()) continue;
                ResolvedField f;
                f.name = assigned.name;
                f.type = *type;
                f.span = assigned.span;
                f.has_default = true;
                f.default_expr = assigned.value;
                ci.fields.push_back(std::move(f));
            }
        }
        for (const ClassDecl& cls : outline.classes) {
            const ClassInterface& ci = result.classes.at(cls.name);
            if (ci.is_value_type || ci.is_protocol) continue;
            std::set<std::string> stateful;
            for (const ResolvedBase& b : ci.bases) {
                if (base_is_stateful(b, lookup)) {
                    stateful.insert(b.id.module.empty() || b.id.module == outline.dotted_name
                                        ? b.id.name
                                        : b.id.module + "." + b.id.name);
                }
            }
            if (stateful.size() > 1) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "class '" + cls.name + "' inherits instance state from more than one base (" +
                                             quoted_class_list(stateful) +
                                             "); at most one base may declare fields, the others must be field-less",
                                         cls.span);
            }
        }
    }
    // Turns a class's own structural `__iter__` into a real nominal `_Iterable[T]` base (see
    // this pass's own header comment) before anything below relies on nominal relationships.
    synthesize_structural_iterable_bases(outline.dotted_name, result.classes, already_resolved_imports, diagnostics);
    derive_from_runtime_checkable_protocols(outline, result.classes, already_resolved_imports);
    for (auto& [_, ci] : result.classes) {
        for (ResolvedFunction& m : ci.methods) set_element_type(m, any_class);
    }
    finalize_growing_methods(result.classes, any_class);
    // generic-variance.md: every class's method/field list is fully resolved
    // at this point, which is what the usage-based variance inference needs.
    infer_module_type_param_variance(outline.dotted_name, result.classes, already_resolved_imports);
    resolve_generic_dispatch(outline.dotted_name, result.classes, any_class, diagnostics);
    // Must run right after variance inference above (reads the just-inferred
    // per-class Variance table) and before this function returns (S6a's
    // header emission reads this module's ResolvedInterface directly,
    // without waiting on S5 -- see this pass's own header comment).
    resolve_override_covariant_returns(outline.dotted_name, result.classes, already_resolved_imports, diagnostics);
    check_override_params(outline.dotted_name, result.classes, already_resolved_imports, diagnostics);
    check_methods_of_two_bases(outline.dotted_name, result.classes, already_resolved_imports, diagnostics);
    check_type_value_cycles(outline.dotted_name, result.classes, diagnostics);

    // Validate user-defined decorator templates (function-decorators.md §3)
    // and publish the valid ones for S5/S6. A template that fails validation
    // is dropped with a diagnostic; an application referencing a dropped or
    // unknown name is rejected in the function loop below.
    //
    // Referenced candidates use the real diagnostic sink. Unreferenced
    // candidates are probed against a private sink so a normal function is not
    // rejected merely for not matching the decorator contract; a valid
    // contract is still published because another module may import it.
    std::set<std::string> referenced_decorator_names;
    for (const FunctionSig& fn : outline.functions) {
        for (const natpy::frontend::DecoratorApplication& app : fn.decorator_apps) {
            referenced_decorator_names.insert(app.name);
        }
    }
    for (const ClassDecl& cls : outline.classes) {
        for (const FunctionSig& m : cls.methods) {
            for (const natpy::frontend::DecoratorApplication& app : m.decorator_apps) {
                referenced_decorator_names.insert(app.name);
            }
        }
    }
    for (const natpy::frontend::DecoratorTemplate& tpl : outline.decorators) {
        DiagnosticSink probe;
        DiagnosticSink& target = referenced_decorator_names.count(tpl.name) != 0 ? diagnostics : probe;
        std::optional<DecoratorSchema> schema = validate_decorator_definition(*tpl.def, target);
        if (!schema.has_value()) continue;
        schema->defining_module = outline.dotted_name;
        schema->origin_name = schema->name;
        result.decorators.emplace(schema->name, *schema);
    }

    // Imported decorator definitions are contracts, not ordinary imported
    // functions. The wrapper template remains in the defining module's
    // generated header; this copy only gives S4/S6 the application contract.
    auto import_decorator = [&](const std::string& local_name, const std::string& module_name,
                                const std::string& origin_name) {
        const std::map<std::string, DecoratorSchema>& exported = already_resolved_imports.at(module_name).decorators;
        auto schema_it = exported.find(origin_name);
        if (schema_it == exported.end()) return;
        DecoratorSchema imported = schema_it->second;
        imported.name = local_name;
        imported.def = nullptr;
        imported.innermost_wrapper = nullptr;
        result.decorators.emplace(local_name, std::move(imported));
    };
    for (const auto& imp : outline.imports) {
        if (imp.kind == natpy::frontend::ImportKind::Import) {
            for (const auto& [name, schema] : already_resolved_imports.at(imp.module).decorators) {
                (void)schema;
                import_decorator(imp.module + "::" + name, imp.module, name);
            }
            continue;
        }
        for (const auto& sym : imp.symbols) {
            import_decorator(sym.alias.value_or(sym.name), imp.module, sym.name);
        }
    }

    // function-decorators.md §3: a decorator application whose callee is
    // neither a compiler-recognized decorator nor a same-module template is a
    // compile-time error, never silently ignored. (The template-validation
    // loop above only sees *referenced* templates, and outline.cpp only
    // records applications whose callee is a known module-level function, so
    // a truly unknown name needs this walk to be diagnosed.)
    std::set<std::string> module_fn_names;
    for (const FunctionSig& fn : outline.functions) module_fn_names.insert(fn.name);
    for (const auto& imp : outline.imports) {
        if (imp.kind != natpy::frontend::ImportKind::FromImport) continue;
        for (const auto& sym : imp.symbols) module_fn_names.insert(sym.alias.value_or(sym.name));
    }
    check_unknown_decorator_applications(outline, module_fn_names, diagnostics);

    for (const FunctionSig& fn : outline.functions) {
        // A decorator template (referenced by some application) is not an
        // ordinary runtime function -- it is erased and replaced by its
        // synthesized wrapper template (below), which shares none of the
        // template's own (unresolvable `Callable[P, R]`) signature. This
        // skips referenced-but-invalid templates too: their definition error
        // is already reported, and they must not be emitted as a normal
        // function.
        if (result.decorators.count(fn.name) != 0) continue;

        ResolvedFunction rf = resolve_function(fn, /*is_method=*/false, resolver, diagnostics);
        if (fn.overloads.empty()) expand_union_param_overloads(fn, rf, /*is_method=*/false, diagnostics);
        set_element_type(rf, any_class);
        result.symbol_table[fn.name] = SymbolEntry{outline.dotted_name, fn.name};
        result.functions.emplace(fn.name, std::move(rf));

        // A decorated function keeps its public signature unchanged (the
        // decorator cannot change it, function-decorators.md §8); its body is
        // emitted under a hidden impl name. Validate the applications now.
        if (!fn.decorator_apps.empty()) {
            bool apps_ok = true;
            for (const natpy::frontend::DecoratorApplication& app : fn.decorator_apps) {
                std::string decorator_key = app.module.has_value() ? *app.module + "::" + app.name : app.name;
                auto schema_it = result.decorators.find(decorator_key);
                if (schema_it == result.decorators.end()) {
                    diagnostics.emplace_back(
                        Severity::Error, Stage::Resolve,
                        "decorator '@" + app.name + "' is not a valid user-defined decorator definition "
                        "(function-decorators.md §3)",
                        app.span);
                    apps_ok = false;
                    continue;
                }
                if (!validate_decorator_application(schema_it->second, app.args, app.span, diagnostics)) {
                    apps_ok = false;
                }
                const ResolvedFunction& wrapped = result.functions.at(fn.name);
                if (schema_it->second.bare_return && !wrapped.returns_none) {
                    diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                             "the wrapper of decorator '@" + app.name + "' has a 'return' without a value, and '" +
                                                 fn.name + "' returns '" + type_id_display(wrapped.return_type.id, true) + "'",
                                             app.span);
                    apps_ok = false;
                }
            }
            if (!result.functions.at(fn.name).type_params.empty()) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "generic function '" + fn.name + "' cannot take a user-defined decorator: the "
                                         "adapter calls one instantiation (function-decorators.md §1)",
                                         fn.span);
                apps_ok = false;
            }
            if (apps_ok) {
                // The hidden impl carries the same signature as the public
                // function, so the original body can be emitted under a
                // deterministic synthetic name (function-decorators.md §9).
                ResolvedFunction impl = result.functions.at(fn.name);
                impl.name = fn.name + "__natpy_impl_0";
                result.functions.emplace(impl.name, std::move(impl));
                // What the wrapper returns is the coroutine: the public function is an ordinary one that gives it.
                ResolvedFunction& decorated = result.functions.at(fn.name);
                decorated.is_async = false;
                decorated.is_async_generator = false;
            }
        }
    }

    for (const auto& [name, schema] : result.decorators) {
        if (schema.def == nullptr) continue;  // imported: its own module has the template
        ResolvedFunction wrapper = synthesize_wrapper_template(schema, resolver, diagnostics);
        result.functions.emplace(wrapper.name, wrapper);
    }

    // A bare-`Final` variable's type is its initializer's (modules.md §8), inferred once the rest
    // of this interface is in place (below).
    std::vector<const ModuleVar*> bare_final_vars;
    for (const ModuleVar& var : outline.variables) {
        if (var.literal_final_value.has_value()) result.literal_final_values[var.name] = *var.literal_final_value;
        if (var.value != nullptr &&
            natpy::frontend::final_annotation_kind(var.type) == natpy::frontend::FinalAnnotation::Bare) {
            result.symbol_table[var.name] = SymbolEntry{outline.dotted_name, var.name};
            result.variables.emplace(var.name, ResolvedType{});
            bare_final_vars.push_back(&var);
            continue;
        }
        std::optional<ResolvedType> resolved = resolver.resolve(var.type, diagnostics);
        if (resolved.has_value()) {
            if (std::optional<std::string> misuse = enum_base_marker_misuse(*resolved, "variable annotation")) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve, *misuse, var.span);
            }
        }
        result.symbol_table[var.name] = SymbolEntry{outline.dotted_name, var.name};
        result.variables.emplace(var.name, resolved.value_or(ResolvedType{}));
    }

    // This module's own top-level `type X = ...` aliases (type-aliases.md),
    // eagerly resolved through the same chain-following / self-reference
    // cycle-guard logic the same-module lookup already used -- populates
    // ResolvedInterface::type_aliases so an importing module can resolve
    // `from <this module> import SomeAlias` (types.cpp's resolve_type_alias
    // cross-module fallback, and type_mapping.cpp's mirrored codegen-side
    // lookup).
    for (const auto& [alias_name, span] : resolver.own_type_alias_declarations()) {
        // Check if this is a generic alias (has type params) -- skip eager
        // resolution and store in generic_type_aliases instead.
        const frontend::TypeAliasInfo* alias_info = resolver.find_own_type_alias(alias_name);
        if (!alias_info->type_params.empty()) {
            GenericAliasInfo gai;
            gai.type_param_names.reserve(alias_info->type_params.size());
            for (const auto& tp : alias_info->type_params) gai.type_param_names.push_back(tp.name);
            gai.value = alias_info->value;
            resolver.set_active_type_params(gai.type_param_names);
            DiagnosticSink unreported;  // reported where the alias is used
            gai.resolved = resolver.resolve(gai.value, unreported);
            if (!unreported.empty()) gai.resolved.reset();
            resolver.clear_active_type_params();
            result.generic_type_aliases.emplace(alias_name, std::move(gai));
            // Also add to symbol_table so resolve_name's fallback alais lookup
            // finds it (resolve_type_alias checks type_aliases first, which
            // won't have it; resolve_name would then fall through to an error).
            result.symbol_table[alias_name] = SymbolEntry{outline.dotted_name, alias_name};
            continue;
        }
        std::optional<ResolvedType> resolved = resolver.resolve_own_type_alias(alias_name, diagnostics, span);
        if (resolved.has_value()) result.type_aliases.emplace(alias_name, *resolved);
    }

    // `from a.b.c import S [as T]` aliases -- the other half of the symbol
    // table (modules.md §1). `import a.b.c [as x]` bindings are not
    // themselves symbols (they name a module, not a value/type), so they
    // are not added here; ModuleSymbolContext's module_bindings (used only
    // by the type resolver) already captures them.
    //
    // Every name bound here also becomes part of *this* module's own
    // re-exportable surface (modules.md §1a, Python's implicit re-export): a
    // third module doing `from this-module import S` must resolve S straight
    // to its canonical origin. `symbol_table` carries that origin (chased
    // one hop through the source module's own symbol_table, which is already
    // fully chased), and `reexports` records it explicitly for codegen and
    // the interface fingerprint. The implicit S2.5 `from builtins import ...`
    // edge is skipped -- those names are in scope everywhere already.
    for (const auto& imp : outline.imports) {
        if (imp.kind != natpy::frontend::ImportKind::FromImport) continue;
        const ResolvedInterface& src = already_resolved_imports.at(imp.module);

        for (const auto& sym : imp.symbols) {
            std::string local = sym.alias.value_or(sym.name);

            using Kind = ReexportOrigin::Kind;

            // Canonical origin + kind. If `imp.module` itself only
            // re-exported `sym.name`, its ReexportOrigin already carries the
            // fully-chased origin and kind -- reuse it. Otherwise `sym.name`
            // is a real declaration of `imp.module`.
            std::optional<ReexportOrigin> ro;
            auto src_rx = src.reexports.find(sym.name);
            if (src_rx != src.reexports.end()) {
                ro = src_rx->second;
            } else if (src.classes.count(sym.name) != 0) {
                ro = ReexportOrigin{imp.module, sym.name, Kind::Class};
            } else if (src.functions.count(sym.name) != 0) {
                ro = ReexportOrigin{imp.module, sym.name, Kind::Function};
            } else if (src.variables.count(sym.name) != 0) {
                ro = ReexportOrigin{imp.module, sym.name, Kind::Variable};
            } else if (src.type_aliases.count(sym.name) != 0) {
                ro = ReexportOrigin{imp.module, sym.name, Kind::TypeAlias};
            } else if (src.generic_type_aliases.count(sym.name) != 0) {
                ro = ReexportOrigin{imp.module, sym.name, Kind::GenericTypeAlias};
            } else if (src.decorators.count(sym.name) != 0) {
                const DecoratorSchema& schema = src.decorators.at(sym.name);
                ro = ReexportOrigin{schema.defining_module, schema.origin_name, Kind::Decorator};
            }
            if (!ro.has_value()) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                         "cannot import name '" + sym.name + "' from '" + imp.module + "'" +
                                             unsupported_tuple_class_hint(sym.name),
                                         sym.span);
            }

            // A local declaration of the same name always wins (type-
            // aliases.md §4's shadowing rule, generalized): leave this
            // module's own self-mapped symbol_table entry untouched and
            // re-export nothing.
            bool shadowed_by_own_decl = result.classes.count(local) != 0 ||
                                        result.functions.count(local) != 0 ||
                                         result.variables.count(local) != 0 ||
                                         result.type_aliases.count(local) != 0 ||
                                         result.generic_type_aliases.count(local) != 0 ||
                                         result.decorators.count(local) != 0;
            if (shadowed_by_own_decl) continue;

            result.symbol_table[local] =
                ro.has_value() ? SymbolEntry{ro->module, ro->name} : SymbolEntry{imp.module, sym.name};

            if (imp.implicit || !ro.has_value()) continue;

            result.reexports[local] = *ro;
        }
    }

    // `copy` and `dataclasses` have no outline import, so their intrinsic functions reach the re-export surface
    // from the raw AST: `from facade import deepcopy` then resolves to `copy.deepcopy` by identity.
    for (const AstNode& stmt : outline.ast.nodes("body")) {
        if (stmt.kind() != "ImportFrom") continue;
        std::string module = stmt.string_field("module").value_or("");
        if (!is_external_intrinsic_module(module)) continue;
        for (const AstNode& a : stmt.nodes("names")) {
            std::string name = a.string_field("name").value_or("");
            std::string local = a.string_field("asname").value_or(name);
            if (!is_stdlib_intrinsic_symbol(module, name) || result.classes.count(local) != 0 ||
                result.functions.count(local) != 0 || result.variables.count(local) != 0) {
                continue;
            }
            result.symbol_table[local] = SymbolEntry{module, name};
            result.reexports[local] = ReexportOrigin{module, name, ReexportOrigin::Kind::Function};
        }
    }

    validate_module(outline, resolver, diagnostics);
    validate_dataclasses(outline, result, already_resolved_imports, diagnostics);
    check_final_inheritance(outline, result, already_resolved_imports, diagnostics);
    check_inline_members(outline, result, diagnostics);
    check_type_arguments(result, already_resolved_imports, diagnostics);

    // Bare-`Final` module variables, in declaration order (a later initializer may read an earlier
    // one), typed against everything resolved above.
    for (const ModuleVar* var : bare_final_vars) {
        std::optional<ResolvedType> inferred =
            infer_final_initializer_type(outline, result, already_resolved_imports, *var->value);
        if (!inferred.has_value()) {
            diagnostics.emplace_back(Severity::Error, Stage::Resolve,
                                     "cannot infer the type of bare 'Final' variable '" + var->name +
                                         "' from its initializer -- annotate it 'Final[T]'",
                                     var->span);
            continue;
        }
        inferred->is_final = true;
        result.variables[var->name] = *inferred;
    }

    give_union_defaults_an_arm(outline, result, already_resolved_imports);
    assign_default_cells(result, already_resolved_imports, diagnostics);
    assign_aggregate_param_passing(result, already_resolved_imports);
    {
        const ClassLookup lookup = lookup_among(result.dotted_name, result.classes, already_resolved_imports);
        for (const ClassDecl& cls : outline.classes) {
            const ClassInterface& ci = result.classes.at(cls.name);
            if (ci.bases.size() < 2) continue;
            if (std::optional<std::string> why = super_call_mro_divergence(ci, lookup)) {
                diagnostics.emplace_back(Severity::Error, Stage::Resolve, *why, cls.span);
            }
        }
    }

    result.fp_iface = fnv1a_hash_local(canonical_interface_string(result, outline, already_resolved_imports));
    return result;
}

void recompute_fp_iface(ResolvedInterface& iface, const natpy::frontend::ModuleOutline& outline,
                        const std::map<std::string, ResolvedInterface>& already_resolved_imports) {
    iface.fp_iface = fnv1a_hash_local(canonical_interface_string(iface, outline, already_resolved_imports));
}

std::string overload_body_key(const std::string& qname, size_t index) {
    return qname + "#" + std::to_string(index);
}

bool is_private_method(const ResolvedFunction& m) {
    if (m.is_coroutine_body) {  // as private as the function it is the body of
        ResolvedFunction declared;
        declared.name = m.name.substr(std::string("__natpy_coro_").size());
        declared.is_abstract = m.is_abstract;
        return is_private_method(declared);
    }
    return m.name.rfind("__", 0) == 0 && m.name.rfind("__natpy_", 0) != 0 && !m.name.ends_with("__") && !m.is_abstract;
}

bool method_is_overridable(const ClassInterface& ci, const ResolvedFunction& m) {
    return !is_private_method(m) && !ci.is_final && !ci.is_value_type && !m.is_final && !m.is_static &&
           !m.is_classmethod && m.name != "__init__";
}

namespace {

// Whether `m` has the vtable slot by which a call reaches it. Nobody asks about a value type's method, an `__init__`
// or a getter (which follows its root, noexcept-inference.md §4).
bool is_virtual_slot_method(const ResolvedFunction& m) {
    return !m.is_static && !m.is_classmethod && m.type_params.empty() && !is_private_method(m);
}

void collect_noexcept_slot_owners(const ClassInterface& ci, const std::string& name, std::optional<size_t> arity,
                                  const ClassLookup& lookup, std::set<std::string>& visited,
                                  std::set<std::string>& owners) {
    for (const ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = lookup(b.id);
        if (bci == nullptr || !visited.insert(bci->id.module + "." + bci->name).second) continue;
        auto it = std::find_if(bci->methods.begin(), bci->methods.end(),
                               [&](const ResolvedFunction& m) { return m.name == name; });
        if (it == bci->methods.end()) {
            collect_noexcept_slot_owners(*bci, name, arity, lookup, visited, owners);
        } else if (is_virtual_slot_method(*it) && (!arity.has_value() || it->params.size() == *arity) &&
                   is_noexcept_slot(*bci, *it, lookup)) {
            owners.insert(bci->name);
        }
    }
}

}  // namespace

bool is_noexcept_slot(const ClassInterface& ci, const ResolvedFunction& m, const ClassLookup& lookup) {
    if (emits_noexcept(m)) return true;
    return m.noexcept_spec == frontend::NoexceptSpec::Default && !m.is_abstract && is_virtual_slot_method(m) &&
           !noexcept_slot_owners(ci, m.name, m.params.size(), lookup).empty();
}

std::set<std::string> noexcept_slot_owners(const ClassInterface& ci, const std::string& name,
                                           std::optional<size_t> arity, const ClassLookup& lookup) {
    std::set<std::string> visited;
    std::set<std::string> owners;
    collect_noexcept_slot_owners(ci, name, arity, lookup, visited, owners);
    return owners;
}

namespace {
bool is_object_id(const TypeId& id) { return (id.module.empty() || id.module == "builtins") && id.name == "object"; }
}  // namespace

bool base_is_stateful(const ResolvedBase& b, const ClassLookup& lookup) {
    if (b.category == TypeCategory::Value) return false;
    if (is_object_id(b.id)) return false;
    const ClassInterface* bci = lookup(b.id);
    if (bci == nullptr) return true;
    return class_is_stateful(*bci, lookup);
}

bool class_is_stateful(const ClassInterface& ci, const ClassLookup& lookup) {
    // Class-body `__emit_cpp__` (cpp-glue.md) declares raw C++ storage (`list`'s vector, `Lock`'s mutex).
    if (!ci.fields.empty() || !ci.emit_cpp.empty()) return true;
    for (const ResolvedBase& b : ci.bases) {
        if (base_is_stateful(b, lookup)) return true;
    }
    return false;
}

std::optional<size_t> primary_base_index(const ClassInterface& ci, const ClassLookup& lookup) {
    for (size_t i = 0; i < ci.bases.size(); ++i) {
        if (base_is_stateful(ci.bases[i], lookup)) return i;
    }
    return std::nullopt;
}

bool class_descriptor_is_erased(const ClassInterface& ci, const ClassLookup& lookup) {
    if (ci.is_value_type || !ci.properties.empty()) return false;
    if (ci.type_params.empty() && !ci.is_interface) return false;
    for (const ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = lookup(b.id);
        if (bci == nullptr) continue;  // `object` or a runtime class: no descriptor derives from its
        if (!class_descriptor_is_erased(*bci, lookup)) return false;
    }
    return true;
}

namespace {
// Whether `ci` itself (not an ancestor) has `name`: a method, a property, or a dataclass's synthesized `__init__`.
bool class_defines_member(const ClassInterface& ci, const std::string& name) {
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == name) return true;
    }
    for (const PropertyInfo& p : ci.properties) {
        if (p.name == name) return true;
    }
    return name == "__init__" && ci.dataclass.present && ci.dataclass.init;
}

std::string class_key(const TypeId& id) { return id.module + "." + id.name; }
}  // namespace

// CPython's C3 linearization of `id`'s class, `object` excluded. A base without an interface here (a hand-written
// runtime class) is a leaf. Empty when the bases admit no consistent order.
std::vector<TypeId> class_mro(const TypeId& id, const ClassLookup& lookup) {
    std::vector<TypeId> out{id};
    const ClassInterface* ci = lookup(id);
    if (ci == nullptr) return out;
    std::vector<std::vector<TypeId>> seqs;
    std::vector<TypeId> direct;
    for (const ResolvedBase& b : ci->bases) {
        if (b.category == TypeCategory::Value || is_object_id(b.id)) continue;
        std::vector<TypeId> m = class_mro(b.id, lookup);
        if (m.empty()) return {};
        seqs.push_back(std::move(m));
        direct.push_back(b.id);
    }
    seqs.push_back(direct);
    for (;;) {
        bool any = false;
        for (const std::vector<TypeId>& q : seqs) any = any || !q.empty();
        if (!any) return out;
        std::optional<TypeId> pick;
        for (const std::vector<TypeId>& q : seqs) {
            if (q.empty()) continue;
            const std::string head = class_key(q.front());
            bool in_tail = false;
            for (const std::vector<TypeId>& r : seqs) {
                for (size_t i = 1; i < r.size() && !in_tail; ++i) in_tail = class_key(r[i]) == head;
            }
            if (!in_tail) {
                pick = q.front();
                break;
            }
        }
        if (!pick.has_value()) return {};
        out.push_back(*pick);
        const std::string key = class_key(*pick);
        for (std::vector<TypeId>& q : seqs) {
            if (!q.empty() && class_key(q.front()) == key) q.erase(q.begin());
        }
    }
}

std::set<std::string> classes_named_as_type(const ClassInterface& ci, const std::string& module) {
    std::set<std::string> out;
    std::function<void(const TypeId&)> visit = [&](const TypeId& id) {
        if (id.name == "type" && (id.module.empty() || id.module == "builtins")) {
            for (const TypeId& a : id.args) {
                if (a.module == module) out.insert(a.name);
            }
        }
        for (const TypeId& a : id.args) visit(a);
    };
    std::function<void(const ResolvedFunction&)> signature = [&](const ResolvedFunction& f) {
        for (const ResolvedParam& p : f.params) visit(p.variadic_element_type.value_or(p.type).id);
        if (!f.returns_none) visit(f.return_type.id);
        for (const ResolvedFunction& overload : f.overloads) signature(overload);
    };
    for (const ResolvedField& f : ci.fields) visit(f.type.id);
    for (const ResolvedFunction& m : ci.methods) signature(m);
    return out;
}

std::vector<InheritedChoice> inherited_choices(const ClassInterface& ci, const ClassLookup& lookup) {
    std::vector<InheritedChoice> out;
    if (ci.bases.size() < 2) return out;
    auto mro_of = [&](const TypeId& id) {
        std::vector<const ClassInterface*> classes;
        for (const TypeId& t : class_mro(id, lookup)) {
            if (const ClassInterface* c = lookup(t)) classes.push_back(c);
        }
        return classes;
    };
    auto derives = [&](const ClassInterface* c, const ClassInterface* from) {
        const std::vector<const ClassInterface*> mro = mro_of(c->id);
        return std::find(mro.begin(), mro.end(), from) != mro.end();
    };
    std::vector<std::string> order;
    std::map<std::string, std::vector<const ClassInterface*>> declared;
    for (const ClassInterface* c : mro_of(ci.id)) {
        for (const ResolvedFunction& m : c->methods) {
            if (is_private_method(m)) continue;
            std::vector<const ClassInterface*>& by = declared[m.name];
            if (by.empty()) order.push_back(m.name);
            by.push_back(c);
        }
    }
    for (const std::string& name : order) {
        const std::vector<const ClassInterface*>& by = declared.at(name);
        if (by.size() < 2 || by.front()->id == ci.id) continue;
        InheritedChoice choice{name, by.front(), {}};
        for (size_t i = 1; i < by.size(); ++i) {
            const bool overridden = std::any_of(by.begin(), by.begin() + static_cast<std::ptrdiff_t>(i),
                                                [&](const ClassInterface* c) { return derives(c, by[i]); });
            if (!overridden) choice.others.push_back(by[i]);
        }
        if (choice.others.empty()) continue;
        const bool chosen_below = std::any_of(ci.bases.begin(), ci.bases.end(), [&](const ResolvedBase& b) {
            const ClassInterface* base = lookup(b.id);
            return base != nullptr && derives(base, choice.owner) &&
                   std::all_of(choice.others.begin(), choice.others.end(),
                               [&](const ClassInterface* o) { return derives(base, o); });
        });
        if (!chosen_below) out.push_back(std::move(choice));
    }
    return out;
}

std::optional<std::string> super_call_mro_divergence(const ClassInterface& ci, const ClassLookup& lookup) {
    // CPython's `super().<name>` in a method of X reaches the first class after X in the MRO of the *instance's*
    // class; NatPy's is fixed at compile time from X's own MRO. They differ only for an X whose subclass's MRO
    // puts another class between X and X's own super target -- the cooperative diamond.
    std::vector<TypeId> mro = class_mro(ci.id, lookup);
    auto next_with = [&](const std::vector<TypeId>& order, size_t after, const std::string& name) -> std::string {
        for (size_t k = after + 1; k < order.size(); ++k) {
            const ClassInterface* owner = lookup(order[k]);
            if (owner == nullptr || class_defines_member(*owner, name)) return class_key(order[k]);
        }
        return std::string();
    };
    for (size_t x = 1; x < mro.size(); ++x) {
        const ClassInterface* xci = lookup(mro[x]);
        if (xci == nullptr) continue;
        std::vector<TypeId> own_mro = class_mro(mro[x], lookup);
        for (const std::string& name : xci->super_call_names) {
            std::string cpython = next_with(mro, x, name);  // never empty where `natpy` is not: `mro` has all of `own_mro`
            std::string natpy = next_with(own_mro, 0, name);
            if (cpython == natpy) continue;
            auto short_name = [](const std::string& key) {
                return key.substr(key.rfind('.') + 1);
            };
            return "class '" + ci.name + "' puts '" + short_name(cpython) +
                   "' after '" + xci->name + "' in its method resolution order, so CPython's 'super()." + name +
                   "' in '" + xci->name + "' would reach it for a '" + ci.name + "' instance; NatPy resolves "
                   "super() statically from '" + xci->name + "' alone and reaches '" +
                   (natpy.empty() ? std::string("object") : short_name(natpy)) +
                   "' -- this cooperative-inheritance diamond is not supported: reorder the bases or call the "
                   "intended class's method explicitly ('" + short_name(cpython) + "." +
                   name + "(self, ...)')";
        }
    }
    return std::nullopt;
}

size_t super_base_index(const ClassInterface& ci, const std::string& name, const ClassLookup& lookup) {
    // The class `super().<name>` reaches is the first one after `ci` in its MRO that has `name`; the call is spelled
    // through the first direct base whose own MRO contains it.
    std::vector<TypeId> mro = class_mro(ci.id, lookup);
    for (size_t k = 1; k < mro.size(); ++k) {
        const ClassInterface* owner = lookup(mro[k]);
        if (owner != nullptr && !class_defines_member(*owner, name)) continue;
        const std::string key = class_key(mro[k]);
        return static_cast<size_t>(std::find_if(ci.bases.begin(), ci.bases.end(), [&](const ResolvedBase& b) {
            const std::vector<TypeId> below = class_mro(b.id, lookup);
            return std::any_of(below.begin(), below.end(), [&](const TypeId& t) { return class_key(t) == key; });
        }) - ci.bases.begin());
    }
    return 0;
}

std::string quoted_class_list(const std::set<std::string>& names) {
    std::string out;
    for (const std::string& n : names) out += (out.empty() ? "'" : ", '") + n + "'";
    return out;
}

}  // namespace natpy::sema
