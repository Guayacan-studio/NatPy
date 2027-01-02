#include "emit_header.h"
#include "header_deps.h"

#include <algorithm>
#include <functional>
#include <ostream>
#include <set>
#include <sstream>
#include <tuple>

#include "coroutine_bodies.h"
#include "emit_source.h"
#include "type_mapping.h"
#include "../analysis/interface_lookup.h"
#include "../sema/generic_dispatch.h"
#include "../sema/override_binding.h"
#include "../sema/redefinitions.h"
#include "../sema/variance.h"

namespace natpy::codegen {

using natpy::analysis::is_core_type;
using natpy::analysis::is_kind;
using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::frontend::ImportKind;
using natpy::frontend::ModuleOutline;
using natpy::ir::TypedModule;
using natpy::sema::ClassInterface;
using natpy::sema::ClassLookup;
using natpy::sema::EnumKind;
using natpy::sema::PropertyInfo;
using natpy::sema::ResolvedBase;
using natpy::sema::ResolvedField;
using natpy::sema::ResolvedFunction;
using natpy::sema::ResolvedInterface;
using natpy::sema::ResolvedParam;
using natpy::sema::ResolvedType;
using natpy::sema::ResolvedTypeParam;
using natpy::sema::TypeCategory;
using natpy::sema::TypeId;

namespace {

// Bound -> C++20 constraint mapping (generics.md's "Resolved" section on
// bounded type parameters). A type parameter's bound is resolved exactly
// like any other annotation in this codebase (sema/interface.cpp's
// resolve_type_params, via the same TypeResolver every other outline type
// expression goes through). When that resolution finds a real, known NatPy
// class/interface (`ResolvedTypeParam::bound` populated, and
// `find_class_interface` can look it up against this module's own
// AnnotationContext), the constraint is a genuine, enforceable one requiring
// the concrete instantiation type to actually inherit from the bound class
// -- real C++, checked by the C++ compiler at every instantiation, no
// NatPy-side guessing involved. When the bound name does not resolve to a
// real class/interface anywhere in the program (an abstract protocol-style
// name with no backing NatPy type), no constraint is emitted at all -- the
// type parameter stays unbounded at the C++ level, same as an ordinary bare
// `T`. There is no name-based special-casing anywhere in this mapping: any
// bound naming a real class gets the same treatment, and any bound that
// doesn't resolve gets the same (documented) unconstrained fallback.
//
// The exact shape of the constraint depends on the bound's own TypeCategory,
// mirroring how a concrete class type argument is ALWAYS substituted for `T`
// at instantiation (§3/§4 of generics.md: `T` is rendered bare, the caller's
// own concrete substitution already carries whatever wrapping it needs):
//   - A Value-category bound (a `@value_type` class/struct) substitutes `T`
//     itself bare (no wrapper) at instantiation, so `std::derived_from<T,
//     Bound>` directly expresses "T actually inherits from Bound".
//   - A Reference-category bound (the common case -- an ordinary class or
//     ABC-based interface) substitutes `T` as `NatPy::rt::Ref<Concrete>` at
//     instantiation (see e.g. tests/cases/generics_ref_typearg.py), never
//     the bare class itself -- `NatPy::rt::Ref<T>` is a handle/smart-pointer wrapper,
//     not a subclass of its pointee, so `derived_from<T, Bound>` would
//     always be false here. `std::convertible_to<T, NatPy::rt::Ref<Bound>>` is the
//     correct equivalent: `NatPy::rt::Ref<T>`'s own converting constructor is
//     enable_if'd on `is_convertible_v<Derived*, Base*>` (object.h), so this
//     convertibility holds exactly when the concrete class backing `T`
//     really does inherit from `Bound`.
// True when `name` is one of `params`' `type[T]` slots. Such a parameter is
// rendered as a bare `T` that the call site deduces as the argument class's
// nested *descriptor* type (`Derived::type_npy7`, type_mapping.cpp) -- never
// as `NatPy::rt::Ref<Derived>` -- so the ordinary Reference-category bound
// constraint below (`convertible_to<T, Ref<Bound>>`) can never hold for it,
// no matter how the bound relates to the argument. The bound is dropped for
// those (the C++ side has no descriptor-to-class mapping to constrain
// through); checker.cpp still enforces it at the call site.
// The operand type a Protocol's binary dunder is tested with: the parameter `param` itself where the dunder takes any
// object or the Protocol, else the type it declares, in terms of the bound's own type arguments.
std::string protocol_operand_type(const ClassInterface& proto, const ResolvedType& bound, const ResolvedType& declared,
                                  const std::string& param, const AnnotationContext& ctx, const std::string& current_module) {
    const bool own = (declared.id.module.empty() && declared.id.name == "object") ||
                     (declared.id.module == proto.id.module && declared.id.name == proto.id.name);
    if (own) return param;
    return cpp_storage_type(substitute_type_params(declared, proto.type_params, bound.id.args, ctx), current_module, &ctx);
}

// The C++ requires-expression a Protocol bound lowers to: one line per member
// that has an operator spelling (`__lt__` -> `a < b`). Members with no
// operator form are left out -- see the call site -- and so is a comparison
// with another type, which a class has as a member only.
std::string protocol_requires_expression(const ClassInterface& proto, const ResolvedType& bound, const std::string& param,
                                         const AnnotationContext& ctx, const std::string& current_module) {
    static const std::map<std::string, std::string> kBinaryOps = {
        {"__lt__", "<"},  {"__le__", "<="}, {"__gt__", ">"},  {"__ge__", ">="},
        {"__eq__", "=="}, {"__ne__", "!="}, {"__add__", "+"}, {"__sub__", "-"},
        {"__mul__", "*"}, {"__and__", "&"}, {"__or__", "|"},  {"__xor__", "^"},
    };
    std::string checks;
    bool two_of_param = false;
    for (const ResolvedFunction& m : proto.methods) {
        auto it = kBinaryOps.find(m.name);
        // An overloaded or generic one has no single operand type.
        if (it == kBinaryOps.end() || m.params.size() != 1 || !m.overloads.empty() || !m.type_params.empty()) continue;
        const std::string operand = protocol_operand_type(proto, bound, m.params[0].type, param, ctx, current_module);
        const bool compares = it->second.find_first_of("<>=") != std::string::npos;
        if (compares && operand != param) continue;
        two_of_param |= operand == param;
        checks += "{ a " + it->second + " " + (operand == param ? "b" : "std::declval<const " + operand + "&>()") + " }; ";
    }
    if (checks.empty()) return "";
    return "requires(const " + param + "& a" + (two_of_param ? ", const " + param + "& b" : "") + ") { " + checks + "}";
}

std::string render_requires_clause(const std::vector<natpy::sema::ResolvedTypeParam>& type_params,
                                    const AnnotationContext& ctx, const std::string& current_module,
                                    const std::vector<natpy::sema::ResolvedParam>* params = nullptr) {
    std::vector<std::string> parts;
    for (const auto& tp : type_params) {
        if (type_param_used_as_type_descriptor(tp.name, params)) continue;
        if (!tp.constraints.empty()) {
            // A constrained parameter (generics.md §6) admits exactly its
            // members, each spelled as the storage type a concrete type
            // argument substitutes (`double`, a bare value struct, `Ref<C>`)
            // so `same_as` compares against what the instantiation site
            // actually passes (render_generic_args).
            std::string alternatives;
            for (const auto& c : tp.constraints) {
                if (!alternatives.empty()) alternatives += " || ";
                alternatives += "std::same_as<" + tp.name + ", " + cpp_storage_type(c, current_module, &ctx) + ">";
            }
            parts.push_back("(" + alternatives + ")");
            continue;
        }
        if (!tp.bound.has_value()) continue;
        if (std::optional<EnumKind> ek = natpy::sema::enum_bound_of(tp)) {
            // An enum-kind bound (value-vs-reference.md §7) names no class at
            // all, so there is nothing for find_class_interface below to find;
            // the constraint is a concept over the enum struct's own compile-
            // time tag. NatPy's own conformance check at each call site is the
            // primary diagnostic -- this is the backstop, as for Protocol
            // bounds above. An IntEnum/StrEnum argument is erased to a plain
            // int64_t/Ref<str>, which carries no tag to test.
            if (*ek == EnumKind::Plain) parts.push_back("NatPy::rt::IsAnyEnum<" + tp.name + ">");
            continue;
        }
        const ClassInterface* bound_ci = find_class_interface(tp.bound->id, ctx);
        if (bound_ci == nullptr) continue;
        // The members of one are plain ints or strings too.
        if (bound_ci->enum_kind == EnumKind::IntEnum || bound_ci->enum_kind == EnumKind::StrEnum) continue;
        if (bound_ci->is_protocol) {
            // A structural bound (generics.md §3) admits anything *having*
            // the members, so there is no base to convert to -- the clause is
            // a requires-expression over the operators those members spell.
            // NatPy's own conformance check at each instantiation site is the
            // primary, and better, diagnostic; this is a backstop, so a
            // protocol whose members have no operator form simply emits
            // nothing rather than an approximation.
            std::string expr = protocol_requires_expression(*bound_ci, *tp.bound, tp.name, ctx, current_module);
            if (!expr.empty()) parts.push_back(expr);
            continue;
        }
        std::string bound_cpp = bare_reference_inner_type(*tp.bound, current_module, &ctx);
        if (tp.bound->category == TypeCategory::Value) {
            parts.push_back("std::derived_from<" + tp.name + ", " + bound_cpp + ">");
        } else {
            parts.push_back("std::convertible_to<" + tp.name + ", NatPy::rt::Ref<" + bound_cpp + ">>");
        }
    }
    if (parts.empty()) return "";
    std::string out = "requires ";
    for (size_t i = 0; i < parts.size(); ++i) {
        if (i != 0) out += " && ";
        out += parts[i];
    }
    return out;
}

// `template <typename T0, ...>` line for a generic class/function
// (generics.md §2/§4) -- "" for a non-generic one (empty type_params).
// `include_defaults` renders a PEP 696 default template argument
// (`typename T = int64_t`, generics.md's "Resolved" section) -- C++ only
// allows a default template argument to be specified once across every
// (re)declaration of a template, so callers pass true only at the FIRST
// declaration a generic class/function gets (its forward declaration, for a
// reference class or free function; its one-and-only definition, for a
// @value_type struct or a free function with no separate forward decl loop
// entry) and false at any later re-declaration/definition of the same
// template, while the `requires` clause (constant across every
// (re)declaration) is always rendered when present.
std::string render_template_params(const std::vector<natpy::sema::ResolvedTypeParam>& type_params,
                                    const AnnotationContext& ctx, const std::string& current_module,
                                    bool include_defaults,
                                    const std::vector<natpy::sema::ResolvedParam>* params = nullptr) {
    if (type_params.empty()) return "";
    std::string out = "template <";
    for (size_t i = 0; i < type_params.size(); ++i) {
        if (i != 0) out += ", ";
        if (type_param_used_as_type_descriptor(type_params[i].name, params)) {
            // `T` of a `type[T]` slot: the slot deduces the descriptor handle (`T__desc`), and `T` itself is the
            // instance storage type recovered from it (natpy_rt/object.h's type_instance).
            out += "typename " + type_params[i].name + "__desc, typename " + type_params[i].name;
            if (include_defaults) out += " = NatPy::rt::type_instance_t<" + type_params[i].name + "__desc>";
            continue;
        }
        out += "typename " + type_params[i].name;
        if (include_defaults && type_params[i].default_value.has_value()) {
            out += " = " + cpp_storage_type(*type_params[i].default_value, current_module, &ctx);
        }
    }
    out += ">";
    std::string req = render_requires_clause(type_params, ctx, current_module, params);
    if (!req.empty()) out += " " + req;
    out += "\n";
    return out;
}

// A class template's own header. It constrains a type parameter by its constraint set only, never by its bound: a field
// or signature names `Store<Ref<Body>>` where `Body` may still be incomplete (in its own definition, for one), and C++
// would find the bound unsatisfied there. The checker holds every named instantiation to its bounds.
std::string render_class_template_params(const ClassInterface& ci, const AnnotationContext& ctx,
                                         const std::string& current_module, bool include_defaults) {
    std::vector<natpy::sema::ResolvedTypeParam> type_params = ci.type_params;
    for (natpy::sema::ResolvedTypeParam& tp : type_params) tp.bound.reset();
    return render_template_params(type_params, ctx, current_module, include_defaults);
}

// The C++ spelling of a base class reference (`class Derived : public
// <this>`, or the exception-copy-ctor's `, <this>(other)` init) -- plain
// `qualified_class_name(b.id, ...)` is only correct for a NON-generic base;
// a base that is one specific instantiation of a generic class
// (`class IntBox(Container[int]):`, generics.md §5's own worked example)
// needs its template arguments too (`Container<int64_t>`, not bare
// `Container`, which doesn't even name a complete type on its own).
// bare_reference_inner_type already does exactly this TypeId -> C++-name
// walk (including the generic-args suffix) for every other reference-typed
// use site; `category`/`nullable` are irrelevant to a base-class name so
// left at their defaults, only `id` (and is_type_param, always false for a
// base -- a class can't inherit a bare unresolved type parameter) matters.
// `ctx` must be threaded through (not nullptr) so the generic-args suffix's
// own nested-arg rendering (type_mapping.cpp's guess_category_of) can look
// up whether a subscripted generic argument is itself a `@value_type`
// (`Box[Vec2]`) -- without it, that argument defaults
// to Reference and wrongly renders `Ref<Vec2>`, instantiating a
// different (wrong) template specialization than the rest of the class's
// own body, which resolves the same argument correctly via the AST-based path.
std::string base_class_cpp_name(const ResolvedBase& b, const std::string& current_module,
                                const AnnotationContext& ctx) {
    return bare_reference_inner_type(ResolvedType{b.id}, current_module, &ctx);
}
}  // namespace

// Renders the `fget, fset, fdel` argument list for a `_Property<I, V, S>`
// construction, given the class's own bare C++ name (e.g. `Box<T>`). Passed
// as bare pointer-to-member-function expressions (`&Class::__natpy_get_
// <name>`) rather than forwarding lambdas -- `_Property<I, V, S>`'s fields stay
// `std::function<V(I)>`-typed (natpy_stdlib/builtins.py is unchanged), and a
// pmf converts into that implicitly: std::invoke's "pointer-like" dispatch
// rule (the first argument's type isn't derived from the member's class and
// isn't a reference_wrapper) evaluates `(*arg).*pmf`, and `NatPy::rt::Ref<T>::
// operator*()` gives exactly the `T&` that needs. This still dispatches
// virtually (a pmf call always does, when the target is `virtual`) --
// unchanged behavior, just without the wrapper lambda's boilerplate.
// `__natpy_set_<name>`/`__natpy_del_<name>` only exist when the property
// actually has a setter/deleter, so those two slots fall back to a generic
// no-op lambda (`[](auto&&...) {}`, satisfying whatever arity the target
// `std::function` needs via SFINAE) when absent. Used by emit_type_descriptor
// below (the nested `type` class's own property data-member initializer,
// targeting its own local `__tp<...>` alias); every property-descriptor read
// lowers to a plain member access.
// A `-> None` getter returns C++ `void` where `fget` returns `V`, so its slot is a lambda yielding None.
std::string render_property_ctor_args(const std::string& class_cpp_name, const PropertyInfo& p,
                                      const std::string& getter_name, const std::string& setter_name) {
    std::ostringstream out;
    if (p.value_type.is_none_marker) {
        out << "[](const auto& __i) { __i->" << getter_name << "(); return NatPy::rt::NullableRef<NatPy::rt::object>(); }, ";
    } else {
        out << "&" << class_cpp_name << "::" << getter_name << ", ";
    }
    if (p.setter.has_value()) {
        out << "&" << class_cpp_name << "::" << setter_name;
    } else {
        out << "[](auto&&...) {}";
    }
    out << ", ";
    if (p.deleter.has_value()) {
        out << "&" << class_cpp_name << "::__natpy_del_" << p.name;
    } else {
        out << "[](auto&&...) {}";
    }
    return out.str();
}

// `__tp<V, S>`: the nested `type_npy7`'s own spelling of property `p`'s
// `_Property<I, V, S>` descriptor (V the getter's value type, S the setter's).
std::string property_descriptor_alias(const PropertyInfo& p, const std::string& current_module,
                                      const AnnotationContext& ctx) {
    return "__tp<" + cpp_storage_type(p.value_type, current_module, &ctx) + ", " +
           cpp_storage_type(p.setter_value_type, current_module, &ctx) + ">";
}

// ---------------------------------------------------------------------- //
// Shared helpers declared in emit_header.h.
// ---------------------------------------------------------------------- //

std::string render_return_type(const ResolvedFunction& fn, const std::string& current_module,
                               const AnnotationContext* ctx) {
    if (fn.is_generator) {
        // `NatPy::rt::GeneratorImpl<T>` (generator.h): the raw coroutine handle, never
        // natpy_stdlib/builtins.py's Python-visible `Generator[T]` wrapper
        // class -- a `co_yield`-containing function's C++ return type must
        // itself carry the promise_type machinery, so it can never be a
        // `NatPy::rt::Ref<...>`-boxed interface type directly. See generator.h's own
        // doc comment and generator_hides_base_method's for the full split.
        ResolvedType elem = fn.element_type.value_or(ResolvedType{TypeId{"", "object", {}}, TypeCategory::Reference});
        return "NatPy::rt::GeneratorImpl<" + cpp_storage_type(elem, current_module, ctx) + ">";
    }
    if (fn.is_coroutine_body) {
        return std::string(fn.is_async_generator ? "NatPy::rt::AsyncGeneratorImpl<" : "NatPy::rt::CoroutineImpl<") +
               cpp_storage_type(*fn.element_type, current_module, ctx) + ">";
    }
    if (fn.returns_none) return "void";
    return cpp_storage_type(fn.return_type, current_module, ctx);
}

// `ci` as C++ declares it: every `@overload`-declared method's
// implementation entry replaced by its overloads (functions-and-calls.md
// §11), each an ordinary method of the same name. The first overload takes
// the implementation's slot and the rest are appended, so every other
// method keeps its index (PropertyInfo refers to methods by index).
ClassInterface with_overloads_expanded(const ClassInterface& ci) {
    ClassInterface out = ci;
    for (size_t i = 0; i < ci.methods.size(); ++i) {
        const ResolvedFunction& m = ci.methods[i];
        if (m.overloads.empty()) continue;
        out.methods[i] = m.overloads.front();
        for (size_t k = 1; k < m.overloads.size(); ++k) out.methods.push_back(m.overloads[k]);
    }
    return out;
}

// The TypedModule::functions key of method `m` of `ci` (an overload's body
// is keyed by overload_body_key).
std::string method_body_key(const ClassInterface& ci, const ResolvedFunction& m) {
    std::string qname = ci.name + "." + m.name;
    return m.is_overload ? natpy::sema::overload_body_key(qname, m.overload_index) : qname;
}

// An overloaded function (explicit `@overload` or union parameters) is one definition per signature: each entry of
// its `overloads` answers for itself, and the set's own entry defines nothing.
bool function_defined_in_header(const ResolvedFunction& fn) {
    return fn.is_inline && fn.type_params.empty() && fn.overloads.empty() && !fn.is_abstract;
}

bool member_defined_in_header(const ClassInterface& ci, const ResolvedFunction& m) {
    return function_defined_in_header(m) && ci.type_params.empty();
}

bool has_own_method(const ClassInterface& ci, const std::string& name) {
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == name) return true;
    }
    return false;
}

bool constructs_through_init(const ClassInterface& ci, const AnnotationContext& ctx) {
    return find_method_recursive(ci, "__init__", ctx) != nullptr || dataclass_init_is_method(ci, ctx);
}

std::string erased_enum_helper(const ClassInterface& eci, const char* what, const std::string& current_module) {
    const std::string name = cpp_safe_identifier(eci.name) + "__natpy_" + what;
    return eci.id.module == current_module ? name : module_namespace(eci.id.module) + "::" + name;
}

namespace {
const ResolvedFunction* find_method_recursive_impl(const ClassInterface& ci, const std::string& name,
                                                     const AnnotationContext& ctx, std::set<std::string>& visited) {
    std::string key = ci.id.module + ":" + ci.id.name;
    if (visited.count(key) != 0) return nullptr;
    visited.insert(key);
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == name) return &m;
    }
    for (const ResolvedBase& b : ci.bases) {
        if (const ClassInterface* bci = find_class_interface(b.id, ctx)) {
            if (const ResolvedFunction* m = find_method_recursive_impl(*bci, name, ctx, visited)) return m;
        }
    }
    return nullptr;
}
}  // namespace

const ResolvedFunction* find_method_recursive(const ClassInterface& ci, const std::string& name,
                                               const AnnotationContext& ctx) {
    std::set<std::string> visited;
    return find_method_recursive_impl(ci, name, ctx, visited);
}

bool generator_hides_base_method(const ClassInterface& ci, const ResolvedFunction& m, const AnnotationContext& ctx) {
    if (!m.is_generator || m.is_static || m.is_classmethod || natpy::sema::is_private_method(m)) return false;
    // A generator over generators overrides a slot of its own C++ type; any other declaration up the chain gives
    // the slot an interface type.
    std::vector<const ClassInterface*> pending{&ci};
    std::set<const ClassInterface*> seen;
    while (!pending.empty()) {
        const ClassInterface* cur = pending.back();
        pending.pop_back();
        if (!seen.insert(cur).second) continue;
        for (const ResolvedFunction& c : cur->methods) {
            if (cur != &ci && c.name == m.name && !c.is_generator) return true;
        }
        for (const ResolvedBase& b : cur->bases) {
            if (const ClassInterface* bci = find_class_interface(b.id, ctx)) pending.push_back(bci);
        }
    }
    return false;
}

namespace {
// What the vtable slot of `m`, declared by `owner`, returns: the iterator its adapter gives for a generator over a
// method that is none, the coroutine or the declared type for any other.
std::string slot_return_type(const ClassInterface& owner, const ResolvedFunction& m, const std::string& current_module,
                             const AnnotationContext& ctx) {
    if (!generator_hides_base_method(owner, m, ctx)) return render_return_type(m, current_module, &ctx);
    return cpp_storage_type(m.return_type, current_module, &ctx);
}
}  // namespace

std::string generator_override_cpp_name(const std::string& cpp_name) { return cpp_name + "_generator_impl"; }

std::string dispatched_body_cpp_name(const ClassInterface& ci, const ResolvedFunction& m, const std::string& cpp_name,
                                     const AnnotationContext& ctx) {
    const natpy::sema::ClassLookup lookup = [&](const TypeId& id) { return find_class_interface(id, ctx); };
    return natpy::sema::is_dispatched_generic(ci, m, lookup) ? cpp_name + "__natpy_impl" : cpp_name;
}

namespace {
namespace {  // where both are defined below
const ResolvedFunction* find_base_method_substituted(const ClassInterface& ci, const std::string& name,
                                                     const AnnotationContext& ctx, std::vector<ResolvedTypeParam>& out_tps,
                                                     std::vector<TypeId>& out_args,
                                                     const ClassInterface** out_owner = nullptr);
// The C++ type of parameter `p` in the slot its class opens, `substituted` being it as a subclass instantiates the class.
std::string slot_param_type(const ResolvedParam& p, const ResolvedParam& substituted, const AnnotationContext& ctx,
                            const std::string& current_module);
// The C++ type of the keyword-only bundle of `m`, declared by `owner` instantiated with `args`.
std::string slot_bundle_type(const ClassInterface& owner, const std::vector<TypeId>& args, const ResolvedFunction& m,
                             const AnnotationContext& ctx, const std::string& current_module);
}  // namespace
}  // namespace

namespace {
// The class that declares `name` (the nearest one walking `ci`'s bases depth-first) and the method itself.
const ResolvedFunction* find_declaring_class(const ClassInterface& ci, const std::string& name,
                                              const AnnotationContext& ctx, const ClassInterface*& owner) {
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == name) {
            owner = &ci;
            return &m;
        }
    }
    for (const ResolvedBase& b : ci.bases) {
        if (const ClassInterface* bci = find_class_interface(b.id, ctx)) {
            if (const ResolvedFunction* m = find_declaring_class(*bci, name, ctx, owner)) return m;
        }
    }
    return nullptr;
}

}  // namespace

namespace {
// Whether `m` is reached through a C++ virtual slot of one fixed signature (an overload set or a member template is
// matched elsewhere).
bool has_single_slot(const ClassInterface& owner, const ResolvedFunction& m) {
    return !natpy::sema::is_private_method(m) && !owner.is_value_type && !m.is_static && !m.is_classmethod && m.type_params.empty() && m.overloads.empty() &&
           !m.is_overload && m.name != "__init__" && m.name != "__post_init__" && m.name != "__del__";
}

// A dunder keeps its C++ name, by which the runtime and the operators call it. Nothing but a call of the method reaches
// those of `with`, `async with` and `async for`.
bool keeps_cpp_name(const ResolvedFunction& m) {
    static const std::set<std::string> kCalledAsMethods = {"__enter__", "__aenter__", "__aexit__", "__aiter__", "__anext__"};
    if (kCalledAsMethods.count(m.name) != 0) return false;
    return m.name.rfind("__", 0) == 0 && m.name.rfind("__natpy_", 0) != 0;
}

std::string slot_params(const ClassInterface& owner, const std::vector<TypeId>& owner_args, const ResolvedFunction& m,
                        const ResolvedFunction& substituted, const AnnotationContext& ctx,
                        const std::string& current_module) {
    std::string out;
    for (size_t i = 0; i < m.params.size(); ++i) {
        if (m.params[i].kind == natpy::frontend::ParamKind::KeywordOnly) continue;
        out += slot_param_type(m.params[i], substituted.params[i], ctx, current_module) + ";";
    }
    if (has_keyword_only_params(m.params)) out += slot_bundle_type(owner, owner_args, m, ctx, current_module);
    return out;
}

// The slot `m`, declared by `ci`, opens or fills, as a class that instantiates `ci` with `args` sees it.
InheritedSlot slot_of(const ClassInterface& ci, const ResolvedFunction& m, const std::vector<TypeId>& args,
                      const AnnotationContext& ctx, const std::string& current_module) {
    InheritedSlot slot;
    slot.owner = &ci;
    slot.method = m;
    slot.declared_params = m.params;
    map_types(slot.method, [&](const ResolvedType& t) { return substitute_type_params(t, ci.type_params, args, ctx); });
    slot.params = slot_params(ci, args, m, slot.method, ctx, current_module);
    slot.return_type = generator_hides_base_method(ci, m, ctx)
                           ? cpp_storage_type(slot.method.return_type, current_module, &ctx)
                           : render_return_type(slot.method, current_module, &ctx);
    if (has_keyword_only_params(m.params)) slot.bundle = slot_bundle_type(ci, args, m, ctx, current_module);
    return slot;
}

// The slots of `name` that `ci`'s bases open or fill, nearest first: the nearest declaration on each base path, or every
// one with `all`.
void collect_inherited_slots(const ClassInterface& ci, const std::string& name, const std::vector<ResolvedTypeParam>& tps,
                             const std::vector<TypeId>& args, bool all, const AnnotationContext& ctx,
                             const std::string& current_module, std::vector<InheritedSlot>& out) {
    for (const ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = find_class_interface(b.id, ctx);
        if (bci == nullptr) continue;
        std::vector<TypeId> base_args;
        for (const TypeId& a : b.id.args) base_args.push_back(natpy::sema::substitute_type_params(a, tps, args));
        bool declared = false;
        for (const ResolvedFunction& m : bci->methods) {
            if (m.name != name) continue;
            declared = true;
            if (!has_single_slot(*bci, m)) continue;
            InheritedSlot slot = slot_of(*bci, m, base_args, ctx, current_module);
            slot.depth = covariant_slot(*bci, m, ctx, current_module).depth;
            slot.cpp_name = covariant_cpp_name(cpp_method_name(m.name, /*is_value_type=*/false), slot.depth);
            const bool known = std::any_of(out.begin(), out.end(), [&](const InheritedSlot& s) {
                return s.depth == slot.depth && s.params == slot.params;  // and so the same return type (§1b)
            });
            if (!known) out.push_back(std::move(slot));
        }
        if (!declared || all) {
            collect_inherited_slots(*bci, name, bci->type_params, base_args, all, ctx, current_module, out);
        }
    }
}

// The slots of static and class methods named `name` among `ci`'s ancestors (ResolvedFunction::has_static_slot).
void collect_static_slots(const ClassInterface& ci, const std::string& name, const std::vector<ResolvedTypeParam>& tps,
                          const std::vector<TypeId>& args, const AnnotationContext& ctx, const std::string& current_module,
                          std::vector<InheritedSlot>& out) {
    for (const ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = find_class_interface(b.id, ctx);
        if (bci == nullptr) continue;
        std::vector<TypeId> base_args;
        for (const TypeId& a : b.id.args) base_args.push_back(natpy::sema::substitute_type_params(a, tps, args));
        for (const ResolvedFunction& m : bci->methods) {
            if (m.name != name || !m.has_static_slot) continue;
            const bool known = std::any_of(out.begin(), out.end(), [&](const InheritedSlot& s) { return s.owner == bci; });
            if (known) continue;
            out.push_back(slot_of(*bci, static_slot_signature(m), base_args, ctx, current_module));
            out.back().cpp_name = static_slot_cpp_name(*bci, m);
        }
        collect_static_slots(*bci, name, bci->type_params, base_args, ctx, current_module, out);
    }
}

size_t bases_with_method(const ClassInterface& ci, const std::string& name, const AnnotationContext& ctx) {
    size_t n = 0;
    for (const ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = find_class_interface(b.id, ctx);
        if (bci != nullptr && find_method_recursive(*bci, name, ctx) != nullptr) ++n;
    }
    return n;
}
}  // namespace

CovariantSlot covariant_slot(const ClassInterface& owner, const ResolvedFunction& m, const AnnotationContext& ctx,
                              const std::string& current_module) {
    CovariantSlot out;
    if (!has_single_slot(owner, m)) return out;
    const size_t paths = bases_with_method(owner, m.name, ctx);
    if (paths == 0) return out;
    std::vector<InheritedSlot> slots;
    collect_inherited_slots(owner, m.name, {}, {}, /*all=*/false, ctx, current_module, slots);
    std::vector<TypeId> own_args;
    for (const ResolvedTypeParam& tp : owner.type_params) own_args.push_back(TypeId{"", tp.name, {}, true});
    const std::string params = slot_params(owner, own_args, m, m, ctx, current_module);
    const std::string return_type = slot_return_type(owner, m, current_module, ctx);
    const bool same_name = keeps_cpp_name(m);
    int deepest = 0;
    size_t filled = 0;
    for (const InheritedSlot& s : slots) {
        deepest = std::max(deepest, s.depth);
        if (s.params != params || !(same_name || s.return_type == return_type)) continue;
        ++filled;
        if (!out.overrides) out.depth = s.depth;
        out.overrides = true;
    }
    if (slots.empty() || (paths == 1 && filled == slots.size())) return out;
    // Every slot up the chain is filled here, not only the nearest: a call would else pass through each class's
    // forwarder, turning an `int` into the `float` of one before it reaches the `object` of the next. And where two bases
    // have the method, each of their slots needs its final overrider in this class.
    collect_inherited_slots(owner, m.name, {}, {}, /*all=*/true, ctx, current_module, slots);
    for (const InheritedSlot& s : slots) deepest = std::max(deepest, s.depth);
    if (!same_name) {
        // A slot of other parameters under the same C++ name would make a call that omits a default ambiguous.
        for (const InheritedSlot& s : slots) out.overrides = out.overrides && (s.depth != out.depth || s.params == params);
        if (!out.overrides) out.depth = deepest + 1;
    }
    for (size_t i = 0; i < slots.size(); ++i) {
        InheritedSlot& s = slots[i];
        if (s.params == params && (same_name || (s.return_type == return_type && s.depth == out.depth))) continue;
        out.forwards.push_back(std::move(s));
    }
    return out;
}

std::string operator_entry_cpp_name(const std::string& op) { return op + "__natpy_op"; }

std::string static_slot_cpp_name(const ClassInterface& declaring, const ResolvedFunction& m) {
    return cpp_method_name(m.name, /*is_value_type=*/false) + "__natpy_dyn_" + declaring.name;
}

ResolvedFunction static_slot_signature(const ResolvedFunction& m) {
    ResolvedFunction out = m;
    out.noexcept_spec = natpy::frontend::NoexceptSpec::Default;
    out.noexcept_inferred = false;
    for (ResolvedParam& p : out.params) p.ownership = ResolvedParam{}.ownership;
    return out;
}

size_t first_unshared_default(const CovariantSlot& slot, const ResolvedFunction& m) {
    if (slot.forwards.empty() || !keeps_cpp_name(m)) return 0;
    size_t given = 0;
    for (const InheritedSlot& s : slot.forwards) {
        given = std::max(given, s.method.params.size() - collect_keyword_only_params(s.method.params).size());
    }
    return given + 1;
}

std::string covariant_cpp_name(const std::string& cpp_name, int depth) {
    return depth == 0 ? cpp_name : cpp_name + "_covariant" + std::to_string(depth);
}

std::string covariant_call_name(const ClassInterface& recv, const std::string& attr, const std::string& cpp_name,
                                 const AnnotationContext& ctx, const std::string& current_module) {
    const ClassInterface* owner = nullptr;
    const ResolvedFunction* m = find_declaring_class(recv, attr, ctx, owner);
    if (m == nullptr) return cpp_name;
    return covariant_cpp_name(cpp_name, covariant_slot(*owner, *m, ctx, current_module).depth);
}

std::string cpp_method_name(const std::string& python_name, bool is_value_type) {
    // Reference types only: __getitem__/__setitem__ and the whole arithmetic/
    // bitwise family (forward + reflected) are pure indirection targets --
    // never reached via real C++ operator syntax on Ref<T> itself (no
    // non-member operator[] exists in C++; the arithmetic/bitwise operators
    // are resolved by emit_glue_pair's free glue functions, which call
    // whichever name this map returns). With no operator token to be
    // faithful to, they stay unrenamed -- their literal dunder name is also
    // the emitted C++ member name, exactly like __hash__/__repr__/__str__/
    // __len__/__contains__/__bool__/__abs__/etc. below the map: easier to
    // grep/trace 1:1 against the Python source, and there's no reflected-
    // pair collision risk to rename away from (that only applies to the
    // *shared* operator-token entries below, e.g. two members both wanting
    // to be named `operator+`; __add__/__radd__ are already distinct
    // strings). So none of them get an entry here -- they fall through to
    // the `return python_name;` at the bottom of this function.
    static const std::map<std::string, std::string> ref_map = {
        {"__eq__", "operator=="},        {"__ne__", "operator!="},
        {"__lt__", "operator<"},         {"__gt__", "operator>"},
        {"__le__", "operator<="},        {"__ge__", "operator>="},
        {"__neg__", "operator-"},        {"__invert__", "operator~"},
        {"__pos__", "operator+"},
        {"__call__", "operator()"},
    };
    static const std::map<std::string, std::string> value_map = {
        {"__getitem__", "operator[]"}, {"__add__", "operator+"},
        {"__sub__", "operator-"},      {"__mul__", "operator*"},      {"__eq__", "operator=="},
        {"__ne__", "operator!="},      {"__lt__", "operator<"},       {"__gt__", "operator>"},
        {"__le__", "operator<="},      {"__ge__", "operator>="},      {"__neg__", "operator-"},
        {"__invert__", "operator~"},   {"__call__", "operator()"},    {"__pos__", "operator+"},
        {"__and__", "operator&"},      {"__or__", "operator|"},       {"__xor__", "operator^"},
        {"__lshift__", "operator<<"},  {"__rshift__", "operator>>"},
        // The reflected forms (__radd__/__rsub__/__rmul__ and the 5
        // reflected bitwise dunders) are pure indirection targets too --
        // only ever called from the `friend` wrapper emit_value_friend_
        // operator generates, never via `+`/`&`/etc. syntax directly (that
        // would collide with the forward member's own operator+ anyway, one
        // class can't declare two members named the same operator token).
        // No operator token to be faithful to, so -- like ref_map above --
        // they're left out of this map entirely and fall through to their
        // own literal dunder name.
    };
    const std::map<std::string, std::string>& table = is_value_type ? value_map : ref_map;
    auto it = table.find(python_name);
    if (it != table.end()) return it->second;
    // Any non-operator method name (dunder or plain) that collides with a
    // reserved C++ keyword / object-like C macro goes through the single
    // shared mangler -- `_npy7`, the same scheme every other emitted
    // identifier uses.
    return cpp_safe_identifier(python_name);
}

bool is_glue_dunder(const std::string& python_name) {
    static const std::set<std::string> known = {
        "__getitem__", "__setitem__", "__add__", "__radd__", "__sub__", "__rsub__", "__mul__", "__rmul__",
        "__and__", "__rand__", "__or__", "__ror__", "__xor__", "__rxor__",
        "__lshift__", "__rlshift__", "__rshift__", "__rrshift__",
    };
    return known.count(python_name) != 0;
}

// ---------------------------------------------------------------------- //
// Header rendering.
// ---------------------------------------------------------------------- //

namespace {

// Renders a bare literal (is_bare_literal_default) or a bytes literal from its syntax alone.
std::string render_default_literal(const AstNode& expr) {
    if (expr.kind() == "UnaryOp") return "-" + render_default_literal(expr.node("operand"));
    const AstValue& v = *expr.get("value");
    if (v.is_null()) return "NatPy::rt::natpy_none";
    if (v.is_bool()) return v.as_bool() ? "true" : "false";
    if (v.is_int()) return std::to_string(v.as_int());
    if (v.is_double()) return render_double_literal(v.as_double());
    if (v.is_string()) return render_string_literal(v.as_string());
    return render_bytes_literal_expr(v.as_bytes(), "NatPy::builtins::bytes");
}

// The literal of a constant or of a negated one, which render_default_literal writes from its syntax; nullptr for anything
// else, which goes through the typed tree.
const AstValue* bare_literal(const AstNode& d) {
    const AstNode& leaf = d.kind() == "UnaryOp" && d.node("op").kind() == "USub" ? d.node("operand") : d;
    return leaf.kind() == "Constant" ? leaf.get("value") : nullptr;
}

// A bytes literal goes through the typed tree too.
bool is_bare_literal_default(const AstNode& d) {
    const AstValue* v = bare_literal(d);
    return v != nullptr && !v->is_bytes();
}

// One class-body `Final[T]` constant, as a real C++ `static inline const`
// class member (`static inline const NatPy::color::Color gray =
// NatPy::color::Color(0.5, 0.5, 0.5, 1.0);`) -- the class-scope counterpart
// of `77d72aa`'s module-level `Final` constexpr lowering. `inline` is what
// makes a header-declared static data member ODR-correct across every
// translation unit that includes this header (C++17); `const` is what makes
// the write-once `Final` contract real at the C++ level rather than only in
// NatPy's own checker (unlike an ordinary `Final` *field*, whose `const` is
// deliberately omitted -- see frontend::Field::is_final -- because a
// hand-written `__init__` assigns it in the body).
//
std::string render_class_constant_decl(const ResolvedField& f, const std::string& current_module,
                                       const AnnotationContext& ctx) {
    const std::string type_text = cpp_storage_type(f.type, current_module, &ctx);
    const AstNode& value = *f.default_expr;
    const std::string init =
        is_bare_literal_default(value)
            ? render_default_literal(value)
            : *render_typed_default_value(*ctx.typed, ctx.own_interface, ctx.outline, ctx.all_interfaces, value, f.type,
                                          ctx.active_type_params, ctx.active_type_param_enum_bounds);
    // A per-image copy is harmless: a class constant is an immutable value (is_class_constant_field), with no
    // identity Python can observe.
    return "    static inline const " + type_text + " " + cpp_safe_identifier(f.name) + " = " + init + ";\n";
}

}  // namespace

std::string render_dataclass_default_call(const natpy::sema::TypeId& owner, const std::string& field_name,
                                          const std::string& current_module, const AnnotationContext* ctx) {
    return qualified_class_name(owner, current_module, ctx) + render_generic_args(owner, current_module, ctx) +
           "::" + dataclass_default_helper_name(field_name) + "()";
}

std::string dataclass_default_helper_name(const std::string& field_name) { return "__natpy_default_" + field_name; }

const ClassInterface* inherited_dataclass_ctor_owner(const ClassInterface& ci, const AnnotationContext& ctx) {
    const natpy::sema::Constructor constructor =
        natpy::sema::constructor_of(ci, [&](const TypeId& id) { return find_class_interface(id, ctx); });
    const bool inherited = constructor.kind == natpy::sema::Constructor::Kind::Dataclass && constructor.owner != &ci;
    return inherited ? constructor.owner : nullptr;
}

std::vector<const ResolvedParam*> own_default_cells(const ResolvedFunction& fn, const std::string& current_module, bool templates) {
    std::vector<const ResolvedParam*> cells;
    std::set<std::string> seen;
    auto visit = [&](const ResolvedFunction& f) {
        for (const ResolvedParam& p : f.params) {
            if (p.default_cell.empty() || p.default_module != current_module) continue;
            if (p.default_type_args.empty() == templates) continue;
            if (seen.insert(p.default_cell).second) cells.push_back(&p);
        }
    };
    if (fn.overloads.empty()) visit(fn);  // else none calls it, only its overloads
    for (const ResolvedFunction& ov : fn.overloads) visit(ov);
    return cells;
}

// `after_class`: those whose type is the class's own `type[C]`, a nested class of it. No body in the class reads them: a
// class-body value cannot name the class it stands in.
void emit_class_attr_cell_decls(std::ostream& out, const ClassInterface& ci, const AnnotationContext& ctx, bool after_class) {
    const std::string& current_module = ctx.own_interface.dotted_name;
    for (const std::vector<ResolvedField>* list : {&ci.fields, &ci.class_vars}) {
        for (const ResolvedField& f : *list) {
            if (f.default_cell.empty()) continue;
            ClassInterface field_only;
            field_only.fields = {f};
            if ((natpy::sema::classes_named_as_type(field_only, current_module).count(ci.name) != 0) != after_class) continue;
            out << ctx.export_api << cpp_storage_type(f.type, current_module, &ctx) << "& " << f.default_cell << "();\n";
        }
    }
}

std::string render_field_initial_value(const ResolvedField& f, const AnnotationContext& ctx) {
    const std::string& current_module = ctx.own_interface.dotted_name;
    if (f.default_shared) {
        return module_namespace(f.default_cell_module) + "::" + f.default_cell + "()";
    }
    ResolvedParam p;
    p.name = f.name;
    p.type = f.type;
    p.passing = f.type.passing();
    p.has_default = true;
    p.default_expr = f.default_expr;
    return render_default_value_expr(p, current_module, &ctx);
}

namespace {

std::string default_template_signature(const ResolvedParam& p, const AnnotationContext& ctx) {
    std::string params;
    for (const ResolvedType& arg : p.default_type_args) params += (params.empty() ? "typename " : ", typename ") + arg.id.name;
    return "template <" + params + ">\n" + cpp_storage_type(p.type, ctx.own_interface.dotted_name, &ctx) + " " + p.default_cell + "()";
}

void emit_default_templates(std::ostream& out, const ResolvedFunction& fn, const std::vector<ResolvedTypeParam>& class_type_params,
                            const AnnotationContext& ctx) {
    std::set<std::string> scope;
    std::map<std::string, natpy::sema::EnumKind> enum_bounds;
    for (const std::vector<ResolvedTypeParam>* list : {&class_type_params, &fn.type_params}) {
        for (const ResolvedTypeParam& tp : *list) {
            scope.insert(tp.name);
            if (const std::optional<natpy::sema::EnumKind> kind = natpy::sema::enum_bound_of(tp)) enum_bounds[tp.name] = *kind;
        }
    }
    for (const ResolvedParam* p : own_default_cells(fn, ctx.own_interface.dotted_name, /*templates=*/true)) {
        out << default_template_signature(*p, ctx) << " {\n    return "
            << *render_typed_default_value(*ctx.typed, ctx.own_interface, ctx.outline, ctx.all_interfaces, *p->default_expr, p->type,
                                           scope, enum_bounds)
            << ";\n}\n";
    }
}

}  // namespace

void emit_default_cell_decls(std::ostream& out, const ResolvedFunction& fn, const AnnotationContext& ctx) {
    const std::string& current_module = ctx.own_interface.dotted_name;
    for (const ResolvedParam* p : own_default_cells(fn, current_module)) {
        out << ctx.export_api << cpp_storage_type(p->type, current_module, &ctx) << "& " << p->default_cell << "();\n";
    }
    for (const ResolvedParam* p : own_default_cells(fn, current_module, /*templates=*/true)) {
        out << default_template_signature(*p, ctx) << ";\n";
    }
}

std::string render_default_value_expr(const ResolvedParam& p, const std::string& current_module,
                                      const AnnotationContext* ctx) {
    using natpy::sema::ParamPassing;
    if (p.dataclass_default_owner.has_value()) {
        return render_dataclass_default_call(*p.dataclass_default_owner, p.name, current_module, ctx);
    }
    // A default evaluated once, at def time, is read from its cell (functions-and-calls.md §6).
    if (!p.default_cell.empty()) {
        std::string args;
        for (const ResolvedType& arg : p.default_type_args) args += (args.empty() ? "<" : ", ") + cpp_storage_type(arg, current_module, ctx);
        return module_namespace(p.default_module) + "::" + p.default_cell + (args.empty() ? args : args + ">") + "()";
    }
    const AstNode* d = p.default_expr;
    // The declaration of a method whose default did not cross the interface: any value of the type will do, since no
    // call relies on it.
    if (d == nullptr) return cpp_param_type(p.type, current_module, ctx) + "{}";
    const bool handle = p.passing == ParamPassing::Ref || p.passing == ParamPassing::NullableRef;
    if (is_none_literal(*d)) return none_in_slot(p.type, current_module, ctx);
    // Every default that is not a bare literal is emitted from the typed IR the checker built for it against the
    // parameter's own type (checker.cpp's check_default_value), so its nested literals, ternaries and constructor
    // calls retarget exactly as at any other use site.
    if (!is_bare_literal_default(*d) && ctx->typed->default_values.count(d) != 0) {
        return *render_typed_default_value(*ctx->typed, ctx->own_interface, ctx->outline, ctx->all_interfaces, *d, p.type,
                                           ctx->active_type_params, ctx->active_type_param_enum_bounds);
    }
    // What is left is a bare literal, or another module's default that is neither hoisted nor in a cell
    // (interface.cpp's default_is_spelled_inline): it is written from its syntax.
    const std::string& kind = d->kind();
    const bool object_slot = is_core_type(p.type.id, "object");
    if (kind == "Name") {
        const std::string text = render_foreign_name(natpy::analysis::name_read(d), p.default_module, *ctx);
        return object_slot ? "NatPy::rt::natpy_to_object(" + text + ")" : text;
    }
    const ClassInterface* ci = find_class_interface(p.type.id, *ctx);
    // `()` for a `tuple[T, ...]` slot is the empty variable-length tuple, built from the empty fixed tuple the way a
    // typed default is; an interface slot (`items: Sequence[int] = ()`) takes the same tuple.
    if (kind == "Tuple") {
        if (object_slot) {
            return "NatPy::rt::natpy_to_object(NatPy::builtins::_VarTuple<NatPy::rt::Ref<NatPy::rt::object>>::"
                   "natpy_from_fixed(std::make_tuple()))";
        }
        if (!handle) return cpp_storage_type(p.type, current_module, ctx) + "{}";  // `tuple[()]`
        if (ci->is_interface) {
            const std::string tuple = "NatPy::rt::natpy_make_init<NatPy::builtins::_VarTuple" +
                                      render_generic_args(p.type.id, current_module, ctx) + ">()";
            // The upcast and the nullable handle are two conversions, which C++ does not chain.
            return p.type.nullable ? "NatPy::rt::Ref<" + bare_reference_inner_type(p.type, current_module, ctx) + ">(" + tuple + ")"
                                   : tuple;
        }
        return bare_reference_inner_type(p.type, current_module, ctx) + "::natpy_from_fixed(std::make_tuple())";
    }
    // A member of the parameter's enum; an erased IntEnum/StrEnum one is its literal (value-vs-reference.md §7).
    if (kind == "Attribute") {
        const std::string member = d->string_field("attr").value_or("");
        if (!natpy::sema::is_erased_enum_kind(ci->enum_kind)) {
            return render_enum_member(qualified_class_name(p.type.id, current_module, ctx), member);
        }
        const natpy::sema::ResolvedEnumMember& em =
            *std::find_if(ci->enum_members.begin(), ci->enum_members.end(),
                          [&](const natpy::sema::ResolvedEnumMember& e) { return e.name == member; });
        if (ci->enum_kind == natpy::sema::EnumKind::IntEnum) return render_int_literal(em.int_value.value_or(0));
        return render_shared_str_literal(em.str_value.value_or(""),
                                         qualified_class_name(TypeId{"builtins", "str", {}}, current_module, ctx));
    }
    if (handle) {
        const AstValue& v = *bare_literal(*d);
        if (v.is_string()) {
            const std::string text = render_shared_str_literal(v.as_string(), "NatPy::builtins::str");
            return object_slot ? "NatPy::rt::natpy_to_object(" + text + ")" : text;
        }
        if (object_slot && !v.is_bytes()) {
            const std::string type = v.is_bool() ? "bool" : v.is_int() ? "int64_t" : "double";
            return "NatPy::rt::natpy_box<" + type + ">(" + render_default_literal(*d) + ")";
        }
    }
    return render_default_literal(*d);
}

std::string render_kwonly_struct_decl(const std::vector<ResolvedParam>& params, const std::string& owner_name,
                                      const std::string& current_module, const std::string& indent,
                                      const AnnotationContext* ctx,
                                      const std::vector<natpy::sema::ResolvedTypeParam>& owner_type_params,
                                      bool nested_in_generic_class) {
    if (is_coroutine_body_name(owner_name)) return "";  // it takes the one of its function
    // No bundle at all when disqualified (type_mapping.h's kwonly_struct_
    // bundle_disqualified doc comment: an OPTIONAL keyword-only parameter's
    // type mentions one of this owner's own type parameters, or the struct
    // would need its own template parameters while double-nesting inside an
    // already-generic class) -- falls back to the pre-existing "keyword-
    // only params are just trailing default params" lowering for this one
    // function/method instead.
    if (!has_keyword_only_params(params) ||
        kwonly_struct_bundle_disqualified(owner_type_params, params, nested_in_generic_class)) {
        return "";
    }
    std::ostringstream out;
    // A *required* keyword-only parameter's type may still mention one of
    // this owner's own type parameters (e.g. `make_pair[T](first: T, *,
    // second: T)`) -- safe (kwonly_struct_has_unsound_optional_type_param's
    // own comment), but the struct itself then needs to be a template over
    // that subset (type_mapping.h's kwonly_struct_relevant_type_params) so
    // its field can actually be typed `T`.
    std::vector<natpy::sema::ResolvedTypeParam> relevant =
        kwonly_struct_relevant_type_params(owner_type_params, params);
    if (!relevant.empty()) {
        out << indent << render_template_params(relevant, *ctx, current_module, /*include_defaults=*/false);
    }
    out << indent << "struct " << kwonly_struct_name(owner_name) << " {\n";
    for (const ResolvedParam* p : collect_keyword_only_params(params)) {
        // A defaulted one is empty unless the call gives it: the callee, not the call, evaluates the default.
        const std::string type = cpp_storage_type(p->type, current_module, ctx);
        out << indent << "    " << (p->has_default ? "NatPy::rt::Keyword<" + type + ">" : type) << " "
            << cpp_safe_identifier(p->name) << ";\n";
    }
    out << indent << "};\n";
    return out.str();
}

bool is_borrowed_param(const ResolvedParam& p) {
    return p.ownership == natpy::sema::ParamOwnership::Borrowed;
}

std::string param_signature_cpp_type(const ResolvedParam& p, const std::string& current_module,
                                      const AnnotationContext* ctx) {
    // Refcount elision (S5.5 Phase 4): a borrowed reference parameter is a
    // non-owning `T*` -- the callee only reads it, so the caller passes
    // `handle.operator->()` / `&x` / `this` with no +1/-1.
    if (is_borrowed_param(p)) {
        return bare_reference_inner_type(p.type, current_module, ctx) + "*";
    }
    if (p.should_hoist_default) {
        return "NatPy::rt::NullableRef<" + bare_reference_inner_type(p.type, current_module, ctx) + ">";
    }
    if (p.variadic_element_type.has_value()) {
        // Variadic *args/**kwargs parameters whose element type is nullable
        // lose that nullability through the TypeId-args-only path (TypeId
        // has no nullable flag). Reconstruct the container type from the
        // variadic_element_type (which preserves nullability).
        std::string elem = cpp_storage_type(*p.variadic_element_type, current_module, ctx);
        std::string container = qualified_class_name(p.type.id, current_module, ctx);
        if (p.kind == natpy::frontend::ParamKind::VarArg) {
            return "NatPy::rt::Ref<" + container + "<" + elem + ">>";
        }
        const std::string str_type = qualified_class_name(TypeId{"builtins", "str", {}}, current_module, ctx);
        return "NatPy::rt::Ref<" + container + "<NatPy::rt::Ref<" + str_type + ">, " + elem + ">>";
    }
    // A fixed tuple or @value_type is spelled from the convention S4 decided (value-vs-reference.md §4a),
    // which its type's own passing() does not know.
    if (std::optional<std::string> agg = cpp_aggregate_param_type(p.type, p.passing, current_module, ctx)) return *agg;
    return cpp_param_type(p.type, current_module, ctx);
}

namespace {

bool is_variadic(const ResolvedParam& p) {
    return p.kind == natpy::frontend::ParamKind::VarArg || p.kind == natpy::frontend::ParamKind::KwArg;
}

// The empty collection of a `*args` / `**kwargs` parameter. A call natpy binds always passes one of its own; this is the
// C++ default argument of a parameter after a defaulted one, and of a base's constructor that C++ calls by itself.
std::string empty_variadic(const ResolvedParam& p, const std::string& current_module, const AnnotationContext* ctx) {
    const std::string type = param_signature_cpp_type(p, current_module, ctx);
    static const std::string kRef = "NatPy::rt::Ref<";
    return "NatPy::rt::natpy_make_init<" + type.substr(kRef.size(), type.size() - kRef.size() - 1) + ">()";
}

// `ctx`, when non-null, upgrades nested generic-argument category
// classification (guess_category_of, type_mapping.cpp) from a name-based
// guess to a real ClassInterface lookup -- needed so a nested @value_type
// dataclass argument (e.g. `Box[Point2D]`) renders bare here exactly like it
// does in the matching .cpp definition (emit_source.cpp always passes its
// own ctx_), not wrongly `Ref<...>`-wrapped, which would otherwise mismatch
// the out-of-line definition's own parameter types and fail to link. Header
// emission's own `ctx` has a null `import_aliases`, so passing it here never
// introduces an alias into the header (AnnotationContext's own doc comment).
// `kwonly_struct_type`: when non-empty, every ParamKind::KeywordOnly entry in
// `params` is omitted from its own individual position and replaced by one
// trailing parameter of this (already-fully-formed) struct type name --
// the keyword-only bundle (type_mapping.h's "Keyword-only parameter
// struct/bitfield lowering"). Empty (the default) keeps the pre-existing
// behavior of rendering every parameter individually, kind notwithstanding
// -- used for the handful of contexts that don't (yet) support the bundle
// (generic functions/methods/classes -- a bundle struct would itself need to
// be a template, not implemented; see functions-and-calls.md's own note).
std::string render_params(const std::vector<ResolvedParam>& params, const std::string& current_module,
                          bool with_defaults, const AnnotationContext* ctx, const std::string& kwonly_struct_type = "",
                          size_t first_default = 0) {
    // C++ requires every parameter after the first defaulted one to have a default too, so the trailing `__kw` bundle needs
    // one: the empty bundle, when every keyword-only parameter has a default. A required one leaves the bundle without a
    // default, and then no earlier parameter may keep its own; a call always spells them all there (render_bound_args).
    const bool any_required_kwonly =
        !kwonly_struct_type.empty() && std::any_of(params.begin(), params.end(), [](const ResolvedParam& p) {
            return p.kind == natpy::frontend::ParamKind::KeywordOnly && !p.has_default;
        });
    // Unbundled, keyword-only parameters are ordinary trailing C++ parameters (type_mapping.h's
    // first_cpp_default_param_index).
    const size_t default_from =
        std::max(first_default, kwonly_struct_type.empty() ? first_cpp_default_param_index(params) : 0);
    std::ostringstream out;
    bool first = true;
    for (size_t i = 0; i < params.size(); ++i) {
        if (!kwonly_struct_type.empty() && params[i].kind == natpy::frontend::ParamKind::KeywordOnly) continue;
        if (!first) out << ", ";
        first = false;
        out << param_signature_cpp_type(params[i], current_module, ctx) << " "
            << cpp_safe_identifier(params[i].name);
        if (with_defaults && !any_required_kwonly && i >= default_from) {
            if (params[i].has_default) {
                out << " = " << (params[i].should_hoist_default
                                      ? std::string("nullptr")
                                      : render_default_value_expr(params[i], current_module, ctx));
            } else if (is_variadic(params[i])) {
                out << " = " << empty_variadic(params[i], current_module, ctx);
            }
        }
    }
    if (!kwonly_struct_type.empty()) {
        if (!first) out << ", ";
        out << kwonly_struct_type << " " << kwonly_arg_name();
        if (with_defaults && !any_required_kwonly) {
            out << " = " << kwonly_struct_type << "{}";
        }
    }
    return out.str();
}

namespace {
using natpy::sema::ResolvedTypeParam;

// The inherited method `name` resolves to, plus the substitution mapping its
// *declaring* class's type parameters to the arguments `ci` reaches it with
// (composed across every level of the base chain).
const ResolvedFunction* find_base_method_substituted(const ClassInterface& ci, const std::string& name,
                                                      const AnnotationContext& ctx,
                                                      std::vector<ResolvedTypeParam>& out_tps,
                                                      std::vector<TypeId>& out_args,
                                                      const ClassInterface** out_owner) {
    for (const ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = find_class_interface(b.id, ctx);
        if (bci == nullptr) continue;
        for (const ResolvedFunction& bm : bci->methods) {
            if (bm.name != name) continue;
            out_tps = bci->type_params;
            out_args = b.id.args;
            if (out_owner != nullptr) *out_owner = bci;
            return &bm;
        }
        std::vector<ResolvedTypeParam> tps;
        std::vector<TypeId> args;
        if (const ResolvedFunction* m = find_base_method_substituted(*bci, name, ctx, tps, args, out_owner)) {
            out_tps = tps;
            out_args.clear();
            for (const TypeId& a : args) out_args.push_back(natpy::sema::substitute_type_params(a, bci->type_params, b.id.args));
            return m;
        }
    }
    return nullptr;
}

// The compiled (non-interface) bases of `ci` that define or inherit a `__del__`: their hierarchy already carries the
// once-only `natpy_finalize` guard (dunder-methods.md §1).
std::vector<TypeId> finalized_bases(const ClassInterface& ci, const AnnotationContext& ctx) {
    std::vector<TypeId> out;
    for (const ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = find_class_interface(b.id, ctx);
        if (bci == nullptr || bci->is_interface) continue;
        const bool own = std::any_of(bci->methods.begin(), bci->methods.end(), [](const ResolvedFunction& m) { return m.name == "__del__"; });
        if (own || !finalized_bases(*bci, ctx).empty()) out.push_back(b.id);
    }
    return out;
}

// True when `m` genuinely overrides a same-named base method: the base
// declares one AND -- once that base's own type parameters are substituted
// with what this class instantiates it with -- their C++ parameter types and
// return type agree. Same name alone is not enough: a derived method whose
// parameters differ (e.g. `frozenset[T].__and__(other: frozenset[T])` against
// the inherited `set[T].__and__(other: set[T])`) *hides* the base method, and
// C++ rejects `override` on it outright. The substitution is what keeps an
// ordinary concrete implementation of a generic interface (`str`'s
// `__getitem__` against `Sequence[T]`'s) recognized as the real override it
// is. Parameter *names* and default arguments are deliberately not compared:
// neither participates in C++ override matching.
bool overrides_base_method(const ClassInterface& ci, const ResolvedFunction& m, const AnnotationContext& ctx,
                            const std::string& current_module) {
    if (natpy::sema::is_private_method(m)) return false;
    std::vector<ResolvedTypeParam> tps;
    std::vector<TypeId> args;
    const ResolvedFunction* bm = find_base_method_substituted(ci, m.name, ctx, tps, args);
    if (bm == nullptr) return false;
    // `bm` (found by plain name) is the base's implementation-slot entry --
    // for an `@overload`-declared method its own `params` carry the
    // union-typed signature's first arm only (interface.cpp's
    // param-union-context resolve), never any one real overload's own
    // signature. `m` (one arm of `ci`'s own overload set, from
    // with_overloads_expanded) must instead be checked against the base's
    // *matching* overload arm -- the identically-ordered one at the same
    // index (functions-and-calls.md §11: an overload set may only override
    // an identical ordered signature set) -- or every arm past the first
    // spuriously fails this comparison and loses its `override` marker.
    if (m.is_overload) bm = &bm->overloads.at(m.overload_index);
    if (bm->params.size() != m.params.size()) return false;
    for (size_t i = 0; i < bm->params.size(); ++i) {
        ResolvedType base_param = substitute_type_params(bm->params[i].type, tps, args, ctx);
        if (cpp_param_type(base_param, current_module, &ctx) != cpp_param_type(m.params[i].type, current_module, &ctx)) {
            return false;
        }
    }
    ResolvedFunction base_subst = *bm;
    base_subst.return_type = substitute_type_params(base_subst.return_type, tps, args, ctx);
    return render_return_type(base_subst, current_module, &ctx) == render_return_type(m, current_module, &ctx);
}

// The `noexcept` of the base vtable slot `m` overrides, which a synthesized override of that slot (generator
// adapter, widening forwarder) must repeat.
bool base_slot_emits_noexcept(const ClassInterface& ci, const ResolvedFunction& m, const AnnotationContext& ctx) {
    std::vector<ResolvedTypeParam> tps;
    std::vector<TypeId> args;
    return emits_noexcept(*find_base_method_substituted(ci, m.name, ctx, tps, args));
}

// The keyword-only bundle of an override is the overridden method's own struct (functions-and-calls.md §8): both
// are declared with it as their trailing parameter type, so a distinct struct per class would make the override's
// signature differ from the virtual slot's. kwonly_struct_source finds that method, its class and its class's type
// arguments; null when `m` declares a struct of its own: no base declares a non-static, non-generic same-named method
// with a bundle, or the keyword-only parameters differ in name, order, C++ type or having a default (then `m` fills a
// slot of its own, covariant_slot). inherited_kwonly_struct_alias spells the
// `using <name>__KwOnly = Base<...>::<name>__KwOnly;` that replaces `m`'s own struct, or "".
const ResolvedFunction* kwonly_struct_source(const ClassInterface& ci, const ResolvedFunction& m,
                                             const std::string& current_module, const AnnotationContext& ctx,
                                             const ClassInterface*& owner, std::vector<TypeId>& args) {
    if (m.is_static || m.is_classmethod || !m.type_params.empty() || natpy::sema::is_private_method(m) ||
        !has_keyword_only_params(m.params)) {
        return nullptr;
    }
    std::vector<ResolvedTypeParam> tps;
    const ResolvedFunction* bm = find_base_method_substituted(ci, m.name, ctx, tps, args, &owner);
    if (bm == nullptr) return nullptr;
    std::vector<const ResolvedParam*> own = collect_keyword_only_params(m.params);
    std::vector<const ResolvedParam*> base = collect_keyword_only_params(bm->params);
    if (own.size() != base.size()) return nullptr;
    for (size_t i = 0; i < own.size(); ++i) {
        if (own[i]->name != base[i]->name || own[i]->has_default != base[i]->has_default) return nullptr;
        ResolvedType base_type = substitute_type_params(base[i]->type, tps, args, ctx);
        if (cpp_storage_type(base_type, current_module, &ctx) != cpp_storage_type(own[i]->type, current_module, &ctx)) {
            return nullptr;
        }
    }
    return bm;
}

std::string slot_param_type(const ResolvedParam& p, const ResolvedParam& substituted, const AnnotationContext& ctx,
                            const std::string& current_module) {
    if (p.type.id == substituted.type.id || p.variadic_element_type.has_value() || p.should_hoist_default) {
        return param_signature_cpp_type(substituted, current_module, &ctx);
    }
    // A template declares a bare `T` parameter by value.
    if (p.type.is_type_param) return cpp_storage_type(substituted.type, current_module, &ctx);
    return cpp_param_type_by_rule(substituted.type, current_module, ctx);
}

std::string slot_bundle_type(const ClassInterface& owner, const std::vector<TypeId>& args, const ResolvedFunction& m,
                             const AnnotationContext& ctx, const std::string& current_module) {
    const ClassInterface* home = &owner;
    std::vector<TypeId> home_args = args;
    const ResolvedFunction* declared = &m;
    while (true) {
        const ClassInterface* next = nullptr;
        std::vector<TypeId> next_args;
        const ResolvedFunction* source = kwonly_struct_source(*home, *declared, current_module, ctx, next, next_args);
        if (source == nullptr) break;
        for (TypeId& a : next_args) a = natpy::sema::substitute_type_params(a, home->type_params, home_args);
        home = next;
        home_args = next_args;
        declared = source;
    }
    const TypeId id{home->id.module, home->id.name, home_args};
    return (natpy::sema::mentions_type_param(id) ? "typename " : "") +
           bare_reference_inner_type(ResolvedType{id}, current_module, &ctx) + "::" + kwonly_struct_name(m.name);
}

std::string inherited_kwonly_struct_alias(const ClassInterface& ci, const ResolvedFunction& m,
                                          const std::string& current_module, const AnnotationContext& ctx) {
    const ClassInterface* owner = nullptr;
    std::vector<TypeId> args;
    if (m.is_coroutine_body || kwonly_struct_source(ci, m, current_module, ctx, owner, args) == nullptr) return "";
    TypeId owner_id{owner->id.module, owner->id.name, args};
    std::string qualifier = bare_reference_inner_type(ResolvedType{owner_id}, current_module, &ctx);
    if (natpy::sema::mentions_type_param(owner_id)) qualifier = "typename " + qualifier;
    const std::string name = kwonly_struct_name(m.name);
    return "    using " + name + " = " + qualifier + "::" + name + ";\n";
}
}  // namespace

// The virtual method a generator is reached through when the method it overrides is none: a fully inline one that wraps
// the coroutine just declared in natpy_stdlib/builtins.py's `Generator[T]` and returns it as what `m` declares, an
// `Iterator[T]` or an `Iterable[T]`. It fills the base's slot, or the hidden one of a narrowed return (covariant_slot).
void emit_generator_adapter(std::ostream& out, const ClassInterface& ci, const ResolvedFunction& m,
                             const std::string& original_cpp_name, const std::string& generator_cpp_name,
                             const std::string& current_module, const AnnotationContext& ctx, bool fills_base_slot = true) {
    ResolvedType elem = m.element_type.value_or(ResolvedType{TypeId{"", "object", {}}, TypeCategory::Reference});
    std::string elem_cpp_type = cpp_storage_type(elem, current_module, &ctx);
    std::string generator_type = qualified_generic_class_name("_Generator", ctx) + "<" + elem_cpp_type + ">";
    const std::string bundle =
        has_keyword_only_params(m.params)
            ? kwonly_struct_usage_name(m.name, m.type_params, m.params, !ci.type_params.empty())
            : "";
    std::string call_args;
    for (const ResolvedParam& p : m.params) {
        if (!bundle.empty() && p.kind == natpy::frontend::ParamKind::KeywordOnly) continue;
        call_args += (call_args.empty() ? "" : ", ") + cpp_safe_identifier(p.name);
    }
    if (!bundle.empty()) call_args += (call_args.empty() ? "" : ", ") + kwonly_arg_name();
    out << "    virtual " << cpp_storage_type(m.return_type, current_module, &ctx) << " " << original_cpp_name << "("
        << render_params(m.params, current_module, true, &ctx, bundle) << ")"
        << (base_slot_emits_noexcept(ci, m, ctx) ? " noexcept" : "") << (fills_base_slot ? " override" : "") << " {\n"
        << "        return NatPy::rt::natpy_make_ref<" << generator_type << ">(" << generator_cpp_name << "(" << call_args
        << "));\n"
        << "    }\n";
}

}  // namespace

std::optional<TypeId> base_instantiation(const ClassInterface& ci, const ClassInterface& base,
                                         const AnnotationContext& ctx) {
    for (const ResolvedBase& b : ci.bases) {
        const ClassInterface* bci = find_class_interface(b.id, ctx);
        if (bci == nullptr) continue;  // an exception class of the runtime library
        if (bci->id == base.id) return b.id;
        if (std::optional<TypeId> found = base_instantiation(*bci, base, ctx)) {
            for (TypeId& a : found->args) a = natpy::sema::substitute_type_params(a, bci->type_params, b.id.args);
            return found;
        }
    }
    return std::nullopt;
}

namespace {

// Whether a call of the static method `slot` can run `m` in its place.
bool static_method_fits(const ResolvedFunction& slot, const ResolvedFunction& m, const natpy::sema::OverrideBinding& binding,
                        const natpy::sema::ClassLookup& lookup) {
    using Source = natpy::sema::OverrideBinding::Source;
    if (!binding.problem.empty() || slot.is_generator != m.is_generator) return false;
    auto converts = [&](const ResolvedParam& from, const ResolvedParam& to) {
        return natpy::sema::plan_conversion(from.variadic_element_type.value_or(from.type),
                                            to.variadic_element_type.value_or(to.type), lookup)
            .has_value();
    };
    for (size_t i = 0; i < m.params.size(); ++i) {
        if (binding.params[i].source == Source::Argument && !converts(slot.params[binding.params[i].base_index], m.params[i])) {
            return false;
        }
        if (binding.params[i].source != Source::Collect) continue;
        for (size_t c : binding.collected) {
            if (!converts(slot.params[c], m.params[i])) return false;
        }
        if (binding.base_vararg.has_value() && !converts(slot.params[*binding.base_vararg], m.params[i])) return false;
    }
    if (slot.is_generator) return slot.element_type->id == m.element_type->id;
    if (slot.returns_none || m.returns_none) return slot.returns_none == m.returns_none;
    return natpy::sema::plan_conversion(m.return_type, slot.return_type, lookup).has_value();
}

// `natpy_redefined_below` (natpy_rt/type_id.h) of `ci`: what of its truth value and comparisons a subclass may redefine.
std::string redefined_below_mask(const ClassInterface& ci, const natpy::sema::ClassLookup& lookup) {
    static const std::pair<const char*, const char*> kComparisons[] = {
        {"__eq__", "EQ"}, {"__ne__", "NE"}, {"__lt__", "LT"}, {"__le__", "LE"}, {"__gt__", "GT"}, {"__ge__", "GE"}};
    const bool truth = natpy::sema::truth_is_dynamic(ci, lookup);
    if (truth && ci.open_below) return "NatPy::rt::NATPY_BELOW_ANY";
    std::string out = truth ? "NatPy::rt::NATPY_BELOW_TRUTH" : "";
    for (const auto& [dunder, bit] : kComparisons) {
        if (natpy::sema::may_be_redefined_below(ci, dunder)) {
            out += (out.empty() ? "" : " | ") + std::string("NatPy::rt::NATPY_BELOW_") + bit;
        }
    }
    return out.empty() ? "0" : out;
}

// The virtual method that fills the inherited slot `slot` for `m`, whose own C++ name is `own_name` and signature another
// one (classes-inheritance.md §5c, §5d): it binds the slot's arguments to `m`'s parameters (sema/override_binding.h),
// calls `m` and gives the result as the slot declares it.
// `cpp_out` receives the definition, unless the class is a template: the class a return type narrows to may be declared
// after this one in the header, and converting `Ref<Sub>` to `Ref<Base>` needs both complete.
void emit_slot_forwarder(std::ostream& out, const ClassInterface& ci, const ResolvedFunction& m, const InheritedSlot& slot,
                         const std::string& own_name, const std::string& own_return, const std::string& current_module,
                         const AnnotationContext& ctx, std::ostream* cpp_out, bool opens = false,
                         std::optional<size_t> defaults_from = std::nullopt) {
    using Source = natpy::sema::OverrideBinding::Source;
    using natpy::frontend::ParamKind;
    const std::vector<ResolvedParam>& base = slot.method.params;
    const natpy::sema::OverrideBinding binding = natpy::sema::bind_override(base, m.params);
    auto convert = [](const std::string& value, const std::string& from, const std::string& to) {
        return from == to ? value : "NatPy::rt::natpy_variance_convert<" + to + ">(" + value + ")";
    };
    auto storage_of_element = [&](const ResolvedFunction& f) { return cpp_storage_type(*f.element_type, current_module, &ctx); };
    // Named like the override's own parameters, whose defaults a dunder's forwarder repeats.
    std::vector<std::string> names(base.size());
    std::vector<const ResolvedParam*> bound(base.size(), nullptr);
    for (size_t i = 0; i < base.size(); ++i) names[i] = cpp_safe_identifier(base[i].name);
    for (size_t j = 0; j < m.params.size(); ++j) {
        if (binding.params[j].source == Source::Argument) bound[binding.params[j].base_index] = &m.params[j];
    }
    auto storage = [&](const ResolvedParam& p) { return cpp_storage_type(p.type, current_module, &ctx); };
    auto item_type = [&](const ResolvedParam& p) {
        return cpp_storage_type(p.variadic_element_type.value_or(p.type), current_module, &ctx);
    };
    auto default_of = [&](const ResolvedParam& p) {
        return p.should_hoist_default ? std::string("nullptr") : render_default_value_expr(p, current_module, &ctx);
    };
    // The base's keyword-only argument `b` as its bundle holds it, for a parameter `p`.
    auto keyword_field = [&](size_t b) { return kwonly_arg_name() + "." + names[b]; };

    std::vector<std::string> args;
    std::string fields;
    const std::string own_bundle =
        has_keyword_only_params(m.params)
            ? [&] {
                  std::vector<TypeId> own_args;
                  for (const ResolvedTypeParam& tp : ci.type_params) own_args.push_back(TypeId{"", tp.name, {}, true});
                  return slot_bundle_type(ci, own_args, m, ctx, current_module);
              }()
            : "";
    for (size_t j = 0; j < m.params.size(); ++j) {
        const ResolvedParam& p = m.params[j];
        const natpy::sema::OverrideBinding::Param& from = binding.params[j];
        if (p.kind == ParamKind::KeywordOnly) {
            const std::string keyword = "NatPy::rt::Keyword<" + storage(p) + ">";
            std::string field = "{}";
            if (from.source == Source::Argument) {
                const ResolvedParam& b = base[from.base_index];
                const std::string given = keyword_field(from.base_index);
                if (!b.has_default) {
                    field = convert(given, storage(b), storage(p));
                } else {
                    field = storage(b) == storage(p)
                                ? given
                                : given + " ? " + keyword + "(" + convert("*" + given, storage(b), storage(p)) + ") : " +
                                      keyword + "()";
                }
            }
            fields += (fields.empty() ? "" : ", ") + field;
            continue;
        }
        switch (from.source) {
            case Source::Default:
                args.push_back(default_of(p));
                break;
            case Source::Empty:
                args.push_back("NatPy::rt::natpy_make_init<NatPy::builtins::dict<NatPy::rt::Ref<NatPy::builtins::str>, " +
                               item_type(p) + ">>()");
                break;
            case Source::Collect: {
                const std::string item = item_type(p);
                const std::string list = qualified_class_name(p.type.id, current_module, &ctx) + "<" + item + ">";
                std::string items;
                for (size_t c : binding.collected) {
                    items += (items.empty() ? "" : ", ") + convert(names[c], storage(base[c]), item);
                }
                const std::string display =
                    items.empty() ? "NatPy::rt::natpy_make_init<" + list + ">()" : "NatPy::rt::natpy_display<" + list + ">({" + items + "})";
                if (!binding.base_vararg.has_value()) {
                    args.push_back(display);
                    break;
                }
                const ResolvedParam& rest = base[*binding.base_vararg];
                const std::string& rest_name = names[*binding.base_vararg];
                if (items.empty() && item_type(rest) == item) {
                    args.push_back(rest_name);
                    break;
                }
                args.push_back("[&] { auto __v = " + display + "; for (auto&& __e : *" + rest_name + ") { __v->append(" +
                               convert("__e", item_type(rest), item) + "); } return __v; }()");
                break;
            }
            case Source::Argument: {
                const ResolvedParam& b = base[from.base_index];
                if (b.kind == ParamKind::KeywordOnly) {
                    const std::string given = keyword_field(from.base_index);
                    if (!b.has_default) {
                        args.push_back(convert(given, storage(b), storage(p)));
                    } else {
                        const std::string type = p.should_hoist_default ? param_signature_cpp_type(p, current_module, &ctx) : storage(p);
                        args.push_back("(" + given + " ? " + type + "(" + convert("*" + given, storage(b), storage(p)) + ") : " + type + "(" +
                                       default_of(p) + "))");
                    }
                    break;
                }
                const bool same = b.kind == ParamKind::KwArg || storage(b) == storage(p);
                args.push_back(same ? names[from.base_index] : convert(names[from.base_index], storage(b), storage(p)));
                break;
            }
        }
    }
    if (!own_bundle.empty()) args.push_back(own_bundle == slot.bundle ? kwonly_arg_name() : own_bundle + "{" + fields + "}");
    for (size_t j = 0, k = 0; j < m.params.size(); ++j) {
        if (m.params[j].kind == ParamKind::KeywordOnly) continue;
        // A static method may borrow an argument that its slot owns.
        if (is_borrowed_param(m.params[j])) args[k] += ".get()";
        ++k;
    }
    // An `async def` that gives another type than the one it overrides (async.md §3): a coroutine that awaits its own.
    const bool gives_another = m.is_async && !m.is_async_generator && own_return != slot.return_type;
    if (gives_another && m.is_coroutine_body) args[0] = "NatPy::rt::CoroStart::NowBorrowed";
    std::string call = own_name + "(";
    for (size_t i = 0; i < args.size(); ++i) call += (i != 0 ? ", " : "") + args[i];
    call += ")";

    static const std::string kNullableRef = "NatPy::rt::NullableRef<";
    std::string body;
    if (gives_another) {
        if (m.is_coroutine_body) {
            body = "co_return " + convert("co_await " + call, storage_of_element(m), storage_of_element(slot.method)) + ";";
        } else {
            const std::string coroutine = covariant_cpp_name(cpp_method_name(kCoroPrefix + m.name, /*is_value_type=*/false), slot.depth);
            body = "return " + slot.return_type.substr(0, slot.return_type.find("Ref<")) + "natpy_make_ref<" +
                   bare_reference_inner_type(slot.method.return_type, current_module, &ctx) + ">(" +
                   bare_reference_inner_type(ResolvedType{ci.id}, current_module, &ctx) + "::" + coroutine +
                   "(NatPy::rt::CoroStart::Later";
            for (size_t i = 0; i < base.size(); ++i) {
                if (base[i].kind != ParamKind::KeywordOnly) body += ", std::move(" + names[i] + ")";
            }
            body += (slot.bundle.empty() ? "" : ", std::move(" + kwonly_arg_name() + ")") + std::string("));");
        }
    } else if (own_return == slot.return_type) {
        body = m.returns_none ? call + ";" : "return " + call + ";";
    } else if (m.returns_none) {
        body = call + "; return " + slot.return_type + "();";  // a `-> None` override returns None through the base's slot
    } else {
        if (natpy::analysis::is_class(m.return_type, "builtins", "range")) {
            const ResolvedType view{TypeId{"builtins", "_RangeSequence", {}}, TypeCategory::Reference};
            call = "NatPy::rt::natpy_make_init<" + bare_reference_inner_type(view, current_module, &ctx) + ">(" + call + ")";
        }
        if (!m.return_type.nullable && !m.return_type.is_type_param &&
            (m.return_type.category == TypeCategory::Reference || m.return_type.category == TypeCategory::Interface) &&
            slot.return_type.rfind(kNullableRef, 0) == 0) {
            // `Ref<Sub>` reaches `NullableRef<Base>` through `Ref<Base>`: C++ chains only one conversion.
            body = "return NatPy::rt::Ref<" + slot.return_type.substr(kNullableRef.size()) + "(" + call + ");";
        } else if (m.return_type.category == TypeCategory::Value ||
                   (m.return_type.id.module.empty() &&
                    (m.return_type.id.name == "Callable" || m.return_type.id.name == "tuple"))) {
            // A value or callable is boxed or adapted, as at any other slot of the base's type.
            body = "return NatPy::rt::natpy_variance_convert<" + slot.return_type + ">(" + call + ");";
        } else {
            body = "return " + call + ";";
        }
    }

    // A static method need not take what its base's does; only a call through an instance of the base then fails.
    const natpy::sema::ClassLookup lookup = [&](const TypeId& id) { return find_class_interface(id, ctx); };
    if ((m.is_static || m.is_classmethod) && !static_method_fits(slot.method, m, binding, lookup)) {
        body = "NatPy::rt::natpy_raise(NatPy::rt::natpy_make_ref<NatPy::rt::TypeError>(\"" + ci.name + "." + m.name +
               "() does not take the arguments or return the type of " + slot.owner->name + "." + m.name + "()\"));";
    }

    auto signature = [&](bool with_defaults) {
        std::string params;
        for (size_t i = 0; i < base.size(); ++i) {
            if (base[i].kind == ParamKind::KeywordOnly) continue;
            params += (params.empty() ? "" : ", ") + slot_param_type(slot.declared_params[i], base[i], ctx, current_module) + " " + names[i];
            if (!with_defaults || i < defaults_from.value_or(0)) continue;
            if (base[i].has_default) params += " = " + default_of(*bound[i]);
            if (is_variadic(base[i])) params += " = " + empty_variadic(base[i], current_module, &ctx);
        }
        if (!slot.bundle.empty()) {
            params += (params.empty() ? "" : ", ") + slot.bundle + " " + kwonly_arg_name();
            const bool omittable = std::all_of(base.begin(), base.end(), [](const ResolvedParam& p) {
                return p.kind != ParamKind::KeywordOnly || p.has_default;
            });
            if (with_defaults && omittable) params += " = {}";
        }
        return params;
    };
    const std::string& name = slot.cpp_name;
    const std::string suffix = emits_noexcept(slot.method) ? " noexcept" : "";
    const bool out_of_line = ci.type_params.empty();
    out << "    " << (out_of_line ? ctx.export_api : "") << "virtual " << slot.return_type << " " << name << "(" << signature(opens || defaults_from.has_value() || keeps_cpp_name(m)) << ")" << suffix << (opens ? "" : " override");
    if (out_of_line) {
        out << ";\n";
        *cpp_out << slot.return_type << " " << ci.name << "::" << name << "(" << signature(false) << ")" << suffix << " { "
                 << body << " }\n";
    } else {
        out << " { " << body << " }\n";
    }
}

// Each method `ci` inherits from two unrelated bases (sema's inherited_choices): C++ needs the first one's again in this
// class, which also fills the slots of the others.
void emit_inherited_choices(std::ostream& out, const ClassInterface& ci, const std::string& current_module,
                            const AnnotationContext& ctx, std::ostream* cpp_out) {
    const natpy::sema::ClassLookup lookup = [&](const TypeId& id) { return find_class_interface(id, ctx); };
    // A builtin exception has an `__init__` too, which no interface tells of.
    const std::vector<TypeId> mro = natpy::sema::class_mro(ci.id, lookup);
    if (ci.bases.size() > 1 && !has_own_method(ci, "__init__") && std::any_of(mro.begin(), mro.end(), natpy::sema::is_builtin_exception_id)) {
        for (const TypeId& id : mro) {
            const ClassInterface* c = lookup(id);
            if (c != nullptr && !has_own_method(*c, "__init__")) continue;
            const TypeId owner = c == nullptr ? id : *base_instantiation(ci, *c, ctx);
            out << "    using " << bare_reference_inner_type(ResolvedType{owner}, current_module, &ctx) << "::__init__;\n";
            break;
        }
    }
    for (const natpy::sema::InheritedChoice& choice : natpy::sema::inherited_choices(ci, lookup)) {
        const std::optional<TypeId> owner = base_instantiation(ci, *choice.owner, ctx);
        std::string qualified = bare_reference_inner_type(ResolvedType{*owner}, current_module, &ctx);
        const std::string cpp_name = cpp_method_name(choice.name, /*is_value_type=*/false);
        if (choice.name == "__del__") {
            out << "    void __del__() override { " << qualified << "::__del__(); }\n";
            continue;
        }
        const ResolvedFunction* m = nullptr;
        for (const ResolvedFunction& f : choice.owner->methods) {
            if (f.name == choice.name) m = &f;
        }
        // The method as this class inherits it.
        const InheritedSlot own = slot_of(*choice.owner, *m, owner->args, ctx, current_module);
        if (m->is_static || m->is_classmethod || !has_single_slot(*choice.owner, *m)) {
            out << "    using " << qualified << "::" << cpp_name << ";\n";
            if (!m->is_static && !m->is_classmethod) continue;
            std::vector<InheritedSlot> slots;
            collect_static_slots(ci, choice.name, {}, {}, ctx, current_module, slots);
            for (const InheritedSlot& slot : slots) {
                if (slot.owner == choice.owner) continue;
                emit_slot_forwarder(out, ci, own.method, slot, qualified + "::" + cpp_name, own.return_type, current_module, ctx,
                                    cpp_out);
            }
            continue;
        }
        const std::string own_slot = covariant_cpp_name(cpp_name, covariant_slot(*choice.owner, *m, ctx, current_module).depth);
        if (has_keyword_only_params(m->params) && !m->is_coroutine_body) {
            out << "    using " << kwonly_struct_name(m->name) << " = " << own.bundle << ";\n";
        }
        std::vector<InheritedSlot> slots;
        collect_inherited_slots(ci, choice.name, {}, {}, /*all=*/true, ctx, current_module, slots);
        // A call that omits a default takes the overload without that parameter, when another base has one.
        size_t defaults_from = 0;
        for (const InheritedSlot& slot : slots) {
            if (slot.cpp_name == own_slot && slot.params != own.params) {
                defaults_from = std::max(defaults_from, slot.method.params.size() -
                                                            collect_keyword_only_params(slot.method.params).size() + 1);
            }
        }
        const size_t positional = own.method.params.size() - collect_keyword_only_params(own.method.params).size();
        if (defaults_from > positional) defaults_from = 0;
        for (const InheritedSlot& slot : slots) {
            const bool same = slot.cpp_name == own_slot && slot.params == own.params;
            if (same && m->is_abstract) {
                out << "    virtual " << slot.return_type << " " << slot.cpp_name << "("
                    << render_params(own.method.params, current_module, true, &ctx, own.bundle) << ") override = 0;\n";
                continue;
            }
            // The other slots reach the first one's, which a subclass of this class may override.
            emit_slot_forwarder(out, ci, own.method, slot, same ? qualified + "::" + own_slot : own_slot, own.return_type,
                                current_module, ctx, cpp_out, /*opens=*/false, same ? std::optional<size_t>(defaults_from) : std::nullopt);
        }
    }
}

// Where Python asks the right operand first (classes-inheritance.md §5e). The class `L` that declares a forward dunder with
// has_reflected_slot opens two virtual functions: which class declares the reflected one for an object, 0 if none that
// takes an `L`, and that dunder called with a left operand of class `L`. Each class below that declares the reflected one
// overrides both. Its operator entry, non-virtual, asks the right operand when its class derives from the left one's and
// declares another reflected dunder, else runs the forward one.
void emit_reflected_slots(std::ostream& out, const ClassInterface& ci, const ResolvedFunction& m, const std::string& current_module,
                          const AnnotationContext& ctx, std::ostream* cpp_out) {
    const natpy::sema::ClassLookup lookup = [&](const TypeId& id) { return find_class_interface(id, ctx); };
    auto decl_name = [](const std::string& rop, const ClassInterface& l) { return rop + "__natpy_decl_" + l.name; };
    // The slot in which `l`, instantiated as `id`, takes the reflected dunder of its `forward`.
    auto slot_for = [&](const ClassInterface& l, const TypeId& id, const ResolvedFunction& forward) {
        ResolvedFunction shape = forward;
        shape.name = natpy::sema::reflected_dunder(forward.name);
        shape.noexcept_inferred = false;
        shape.noexcept_spec = natpy::frontend::NoexceptSpec::Default;
        ResolvedParam lhs;
        lhs.name = "lhs";
        lhs.type = ResolvedType{l.id, TypeCategory::Reference};
        lhs.type.id.args.clear();
        for (const ResolvedTypeParam& tp : l.type_params) lhs.type.id.args.push_back(TypeId{"", tp.name, {}, true});
        lhs.passing = lhs.type.passing();
        shape.params = {lhs};
        InheritedSlot slot = slot_of(l, shape, id.args, ctx, current_module);
        slot.cpp_name = shape.name + "__natpy_from_" + l.name;
        return slot;
    };
    // Which signature of the reflected dunder `rop`, declared by `c` and seen through its arguments `args`, a call from
    // `slot` runs; nullopt if none takes its operand.
    auto fitting = [&](const InheritedSlot& slot, const ClassInterface& c, const std::vector<TypeId>& args,
                       const ResolvedFunction& rop) -> std::optional<ResolvedFunction> {
        const std::vector<ResolvedFunction> only{rop};
        for (ResolvedFunction f : rop.overloads.empty() ? only : rop.overloads) {
            map_types(f, [&](const ResolvedType& t) { return substitute_type_params(t, c.type_params, args, ctx); });
            if (static_method_fits(slot.method, f, natpy::sema::bind_override(slot.method.params, f.params), lookup)) return f;
        }
        return std::nullopt;
    };
    auto find_method_in = [](const ClassInterface& c, const std::string& name) -> const ResolvedFunction* {
        for (const ResolvedFunction& f : c.methods) {
            if (f.name == name) return &f;
        }
        return nullptr;
    };
    auto decl_id = [](const ClassInterface& c) {
        return "NatPy::rt::natpy_type_hash(" + render_string_literal(c.id.module + "." + c.name) + ")";
    };
    TypeId own_id = ci.id;
    own_id.args.clear();
    for (const ResolvedTypeParam& tp : ci.type_params) own_id.args.push_back(TypeId{"", tp.name, {}, true});
    const std::string own_return = render_return_type(m, current_module, &ctx);

    if (m.has_reflected_slot) {
        const std::string rop = natpy::sema::reflected_dunder(m.name);
        const InheritedSlot slot = slot_for(ci, own_id, m);
        // The nearest reflected dunder up the chain that takes an instance of this class.
        const ClassInterface* declaring = nullptr;
        std::optional<ResolvedFunction> reflected;
        for (const TypeId& id : natpy::sema::class_mro(ci.id, lookup)) {
            const ClassInterface* c = lookup(id);
            const ResolvedFunction* f = c != nullptr ? find_method_in(*c, rop) : nullptr;
            if (f == nullptr) continue;
            declaring = c;
            reflected = fitting(slot, *c, c->id == ci.id ? own_id.args : base_instantiation(ci, *c, ctx)->args, *f);
            break;
        }
        out << "    virtual uint64_t " << decl_name(rop, ci) << "() const noexcept { return "
            << (reflected.has_value() ? decl_id(*declaring) : std::string("0")) << "; }\n";
        if (reflected.has_value()) {
            emit_slot_forwarder(out, ci, *reflected, slot, rop, render_return_type(*reflected, current_module, &ctx), current_module,
                                ctx, cpp_out, /*opens=*/true);
        } else {
            out << "    virtual " << slot.return_type << " " << slot.cpp_name << "(" << slot.params.substr(0, slot.params.find(';'))
                << ") { NatPy::rt::natpy_throw_type_error(\"no " << rop << "\"); }\n";
        }
        const std::string param = param_signature_cpp_type(m.params[0], current_module, &ctx);
        const std::string self = cpp_storage_type(slot.method.params[0].type, current_module, &ctx);
        const std::string bare = bare_reference_inner_type(slot.method.params[0].type, current_module, &ctx);
        const bool takes_refs = m.params[0].type.category == TypeCategory::Reference || m.params[0].type.category == TypeCategory::Interface;
        out << "    " << own_return << " " << operator_entry_cpp_name(m.name) << "(" << param << " rhs) {\n";
        if (takes_refs) {
            out << "        auto* const right = NatPy::rt::natpy_try_cast<" << bare << ">(rhs.get());\n"
                << "        if (right != nullptr && NatPy::rt::natpy_right_class_derives(this, right) &&\n"
                << "            right->" << decl_name(rop, ci) << "() != 0 && right->" << decl_name(rop, ci) << "() != this->"
                << decl_name(rop, ci) << "()) {\n"
                << "            return right->" << slot.cpp_name << "(" << self << "(NatPy::rt::natpy_self_ref(this)));\n"
                << "        }\n";
        }
        out << "        return this->" << m.name << "(std::move(rhs));\n    }\n";
    }

    if (m.name.rfind("__r", 0) != 0) return;
    const ResolvedFunction& own = *find_method_in(*lookup(ci.id), m.name);  // `m`, or the overload set it is one of
    std::set<std::string> filled;
    std::function<void(const ClassInterface&, const TypeId&)> visit = [&](const ClassInterface& c, const TypeId& id) {
        for (const ResolvedBase& b : c.bases) {
            const ClassInterface* bci = lookup(b.id);
            if (bci == nullptr) continue;
            TypeId base_id = b.id;
            for (TypeId& a : base_id.args) a = natpy::sema::substitute_type_params(a, c.type_params, id.args);
            for (const ResolvedFunction& forward : bci->methods) {
                if (!forward.has_reflected_slot || natpy::sema::reflected_dunder(forward.name) != m.name) continue;
                if (!filled.insert(bci->id.module + "." + bci->name).second) continue;
                const InheritedSlot slot = slot_for(*bci, base_id, forward);
                const std::optional<ResolvedFunction> taken = fitting(slot, ci, own_id.args, own);
                if (!taken.has_value() || taken->overload_index != m.overload_index) continue;
                out << "    virtual uint64_t " << decl_name(m.name, *bci) << "() const noexcept override { return " << decl_id(ci)
                    << "; }\n";
                emit_slot_forwarder(out, ci, m, slot, m.name, own_return, current_module, ctx, cpp_out);
            }
            visit(*bci, base_id);
        }
    };
    visit(ci, own_id);
}

// The body of a synthesized `__init__` that runs on the built object: what each field starts as -- its parameter, or
// an `init=False` field's default; one without a default is `__post_init__`'s to assign -- then `__post_init__`.
// The constructor parameter of field `f`, read once: a handle passed by value is given to the field.
std::string ctor_param_read(const ResolvedField& f) {
    const std::string name = cpp_safe_identifier(f.name);
    const natpy::sema::ParamPassing passing = f.type.passing();
    const bool handle = !f.type.is_type_param && (passing == natpy::sema::ParamPassing::Ref || passing == natpy::sema::ParamPassing::NullableRef);
    return handle ? "std::move(" + name + ")" : name;
}

// The same for the argument a base's constructor takes; a field `ci` declares again is read once more for itself.
std::string base_ctor_arg(const ResolvedField& f, const ClassInterface& ci) {
    const bool again = std::any_of(ci.fields.begin(), ci.fields.end(), [&](const ResolvedField& own) { return own.name == f.name; });
    return again ? cpp_safe_identifier(f.name) : ctor_param_read(f);
}

void emit_dataclass_init_stores(std::ostringstream& out, const std::vector<ResolvedField>& fields,
                                const ClassInterface& ci, const AnnotationContext& ctx) {
    for (const ResolvedField& f : fields) {
        if (!f.init && !f.has_default) continue;
        const std::string name = cpp_safe_identifier(f.name);
        out << "        this->" << name << " = "
            << (f.init ? ctor_param_read(f) : ci.name + "::" + dataclass_default_helper_name(f.name) + "()") << ";\n";
    }
    if (natpy::sema::dataclass_post_init(ci, [&](const TypeId& id) { return find_class_interface(id, ctx); }) != nullptr) {
        out << "        this->__post_init__();\n";
    }
}

bool is_literal_default(const AstNode* d) {
    if (d->kind() == "Constant" || d->kind() == "Attribute") return true;
    const AstNode* operand = d->kind() == "UnaryOp" ? d->child("operand") : nullptr;
    return is_kind(operand, "Constant");
}

// One `static __natpy_default_<field>()` per defaulted own field of a dataclass (see
// render_dataclass_default_call). A literal default is returned as is; any other `default` is
// evaluated once and shared by every construction, as CPython evaluates a field's default once,
// at class creation; a `default_factory` runs on every construction that omits the field.
// Defined in the module's `.cpp` (`cpp_out`) unless the class is a template,
// where every module-level function a default may call is already declared.
void emit_dataclass_default_helpers(std::ostringstream& out, const ClassInterface& ci, const AnnotationContext& ctx,
                                    std::ostringstream* cpp_out) {
    if (!ci.dataclass.present) return;
    const std::string& current_module = ctx.own_interface.dotted_name;
    const bool out_of_line = ci.type_params.empty();
    for (const ResolvedField& f : ci.fields) {
        if (!f.has_default) continue;
        std::string type = cpp_storage_type(f.type, current_module, &ctx);
        std::string name = dataclass_default_helper_name(f.name);
        std::string body;
        ResolvedParam p;
        p.name = f.name;
        p.type = f.type;
        p.passing = f.type.passing();
        p.has_default = true;
        p.default_expr = f.default_factory != nullptr ? f.default_factory->child("body") : f.default_expr;
        std::string value = render_default_value_expr(p, current_module, &ctx);
        if (f.default_factory != nullptr) {
            body = "return " + value + ";";
        } else {
            // Evaluated once, when the class body ran (ResolvedField::default_cell).
            if (f.default_shared) {
                value = module_namespace(f.default_cell_module) + "::" + f.default_cell + "()";
            }
            if (is_literal_default(f.default_expr) || f.default_shared) {
                body = "return " + value + ";";
            } else if (out_of_line) {
                body = "static const " + type + " value = " + value + "; return value;";
            } else {
                // Defined in the header, so in every image that uses it: one shared value per process through the
                // registry, keyed by a tag local to this getter (shared-libraries.md I2).
                std::string key = "NatPy::rt::natpy_type_mix(NatPy::rt::natpy_type_hash(" +
                                  render_string_literal(current_module + "." + ci.name + ":" + name) + ")";
                for (const natpy::sema::ResolvedTypeParam& tp : ci.type_params) {
                    key += ", NatPy::rt::natpy_type_id_v<" + tp.name + ">";
                }
                key += ")";
                body = "struct __natpy_tag { static constexpr uint64_t natpy_registry_key() { return " + key +
                       "; } }; return NatPy::rt::natpy_process_static<__natpy_tag, " + type + ">([] { return " +
                       value + "; });";
            }
        }
        if (out_of_line) {
            out << "    " << ctx.export_api << "static " << type << " " << name << "();\n";
            *cpp_out << type << " " << ci.name << "::" << name << "() { " << body << " }\n";
        } else {
            std::string self = ci.name + "<";
            for (size_t i = 0; i < ci.type_params.size(); ++i) self += (i != 0 ? ", " : "") + ci.type_params[i].name;
            *ctx.deferred_header_definitions
                << render_class_template_params(ci, ctx, current_module, /*include_defaults=*/false) << type
                << " " << self << ">::" << name << "() { " << body << " }\n";
            out << "    static " << type << " " << name << "();\n";
        }
    }
}

namespace {

// The body of a header-defined `s__class__()`: the process-wide descriptor of type `descriptor`.
std::string process_static_descriptor(const std::string& descriptor) {
    return "return NatPy::rt::natpy_process_static<" + descriptor + ", NatPy::rt::Ref<" + descriptor +
           ">>([] { return NatPy::rt::natpy_make_ref<" + descriptor + ">(); });";
}

// The per-class `type` descriptor surface, emitted into every NatPy-compiled
// class body (value types and reference classes alike; the builtin `type`
// class itself is special-cased to its self-referential singleton). Generates
// a nested `MyClass::type` subclass of the builtin `type` carrying the class's
// `__name__`/`__module__`, plus:
//   - `static Ref<builtins::type> s__class__()` -- the lazily-initialized
//     per-class singleton (the value `MyClass` used as an expression / a
//     value type's `type(v)` lower to), and
//   - `object::__class__()` -- the per-instance query (`x.__class__` /
//     `type(x)` lower to) -- reaches the most-derived class's singleton
//     through its NatpyDynOps (type_info.h). Value types (standard-layout
//     structs, no object base) have no `__class__()`; codegen resolves their
//     type through `s__class__()` instead.
//
// All members are defined inline so generic (PEP 695) classes -- whose member
// bodies must be in the header -- get them too without a separate .cpp
// emission path (classes-inheritance.md §7).
// `rt_base` is the runtime-library base the nested `type` falls back to when
// the outer class has no compiled, non-interface base of its own. It is
// `NatPy::rt::type` for every ordinary class; an enum passes the
// `NatPy::rt::EnumType` marker instead (value-vs-reference.md §7). `extra_body` is spliced verbatim just before the nested
// class's closing brace -- an enum's bare `const <Class> <MEMBER>;` /
// `const Ref<dict<...>> __members__;` field declarations (§7). `extra_ctor_init`
// is spliced into the constructor's own member-initializer-list, before its
// `{}` body -- what actually constructs those same fields: enum
// members/`__members__` are ordinary non-static fields on this singleton,
// reached through `s__class__()` like a `__prop_x()` descriptor is, just
// without the _Property<I, V, S> wrapper since they're plain constants, not
// computed getters).
// `out_of_line`, when non-null, switches this function into split
// declaration/definition mode: `out` (still inside the enclosing class body)
// gets only a forward declaration (`class type;`) plus `s__class__()`'s own
// declaration, and the *full* nested-class definition (plus `s__class__()`'s
// out-of-line body) is written to `*out_of_line` instead, meant to be spliced
// in at namespace scope right after the enclosing class's own closing `};`.
// This is what an enum needs (emit_enum_struct): its nested `type` singleton
// holds non-static fields of the *enclosing* class's own type (`const Color
// RED;`), which requires `Color` complete at the point of declaration --
// impossible while `type` is still nested inside Color's own (necessarily
// still-incomplete) body. Every other caller leaves this null and gets
// today's fully-inline behavior unchanged (a value field of the enclosing
// class's own type never arises there: a `__prop_x()` accessor only returns a
// `Ref<_Property<...>>`, which never needs the enclosing class complete).
// NTI (docs/01-type-system/runtime-type-info.md §2): a class's compile-time type id, from its dotted name and, for a
// generic one, its C++ template arguments' ids.
// A class's `natpy_type_id` member. A dependent id (one that reads a type argument's id) is a function: MSVC
// evaluates a class template's static constexpr data member initializers when the class is instantiated, and a
// generic base's argument may be the still-incomplete derived class (`str : _Sequence[str]`, runtime-type-info.md §2).
std::string nti_id_decl(const std::string& indent, const std::string& id_expr) {
    if (id_expr.find("natpy_type_id_v<") == std::string::npos) {
        return indent + "static constexpr uint64_t natpy_type_id = " + id_expr + ";\n";
    }
    return indent + "static constexpr uint64_t natpy_type_id() noexcept { return " + id_expr + "; }\n";
}

std::string nti_type_id_expr(const ClassInterface& ci, const std::string& current_module,
                             const std::string& suffix = "") {
    std::string origin =
        "NatPy::rt::natpy_type_hash(" + render_string_literal(current_module + "." + ci.name + suffix) + ")";
    if (ci.type_params.empty()) return origin;
    std::string out = "NatPy::rt::natpy_type_mix(" + origin;
    for (const natpy::sema::ResolvedTypeParam& tp : ci.type_params) out += ", NatPy::rt::natpy_type_id_v<" + tp.name + ">";
    return out + ")";
}

// The NTI members of a class body (type_info.h): identity, primary-chain membership, direct bases and, for a
// generic class, the structural signature the id-collision check compares.
std::string nti_members(const std::string& indent, const std::string& self, const std::string& id_expr, bool primary,
                        const std::vector<std::string>& bases, const std::string& qualname, bool instantiable,
                        const ClassInterface* generic, const std::string& current_module,
                        const std::string& extra = "", const std::string& ti_export = "",
                        std::ostringstream* ti_cpp = nullptr, const std::string& ti_qualified = "") {
    std::string out;
    if (instantiable && ti_cpp != nullptr) {
        // A non-template class: the accessor is defined once, in the module's `.cpp` (NATPY_RT_TYPE_INFO_OWNED).
        out += indent + "NATPY_RT_TYPE_INFO_OWNED(" + self + ")\n";
        out += indent + ti_export +
               "const NatPy::rt::TypeInfo* __natpy_ti__(unsigned op = NatPy::rt::NATPY_TI_OP_NONE, "
               "NatPy::rt::NatpyDynTarget* dyn = nullptr) const noexcept override;\n";
        *ti_cpp << "NATPY_RT_TYPE_INFO_DEFINE(" << ti_qualified << ")\n";
    } else {
        out += indent + (instantiable ? "NATPY_RT_TYPE_INFO(" : "NATPY_RT_TYPE_SELF(") + self + ")\n";
    }
    out += nti_id_decl(indent, id_expr);
    out += indent + "static constexpr bool natpy_primary = " + (primary ? "true" : "false") + ";\n";
    if (!bases.empty()) {
        out += indent + "using natpy_bases = NatPy::rt::natpy_type_list<";
        for (size_t i = 0; i < bases.size(); ++i) out += (i == 0 ? "" : ", ") + bases[i];
        out += ">;\n";
    }
    out += indent + "static constexpr const char* natpy_qualname = " + render_string_literal(qualname) + ";\n";
    if (generic != nullptr && !generic->type_params.empty()) {
        out += indent + "static constexpr uint64_t natpy_type_origin = NatPy::rt::natpy_type_hash(" +
               render_string_literal(current_module + "." + generic->name) + ");\n";
        out += indent + "using natpy_type_args = NatPy::rt::natpy_type_list<";
        for (size_t i = 0; i < generic->type_params.size(); ++i) out += (i == 0 ? "" : ", ") + generic->type_params[i].name;
        out += ">;\n";
    }
    out += extra;
    return out;
}

// A class declaring an abstract method is abstract in C++ too, so it is never an object's most-derived class: the
// virtual overrides only a most-derived class supplies (__class__, the natpy_dynamic_* family, NTI's) would be dead,
// and for a generic class they would be instantiated, with their descriptor, in every TU using the class.
// Abstract when some abstract method of the class or an ancestor has no concrete implementation in the class or an
// ancestor. Over-approximating would be caught at compile time: natpy_make_ref asserts the instantiated class
// declares NTI's overrides (object_refcount.h, object_gc.h).
bool is_abstract_class(const ClassInterface& ci, const AnnotationContext& ctx) {
    std::set<std::string> abstract;
    std::set<std::string> concrete;
    std::set<std::string> seen;
    std::vector<const ClassInterface*> pending{&ci};
    while (!pending.empty()) {
        const ClassInterface* c = pending.back();
        pending.pop_back();
        if (!seen.insert(c->id.module + "." + c->name).second) continue;
        for (const ResolvedFunction& m : c->methods) (m.is_abstract ? abstract : concrete).insert(m.name);
        for (const ResolvedBase& b : c->bases) {
            if (const ClassInterface* base = find_class_interface(b.id, ctx)) pending.push_back(base);
        }
    }
    return std::any_of(abstract.begin(), abstract.end(), [&](const std::string& n) { return concrete.count(n) == 0; });
}

// Whether `ci` must declare the overrides only a most-derived class needs (__class__, natpy_dynamic_*, NTI's): it can
// be instantiated, or two of its bases may each declare them, which C++ resolves only through an override here (one
// final overrider).
// The key function (`__natpy_key_function__`) anchors a non-generic class's vtable, and its descriptor's, in its own
// module's .cpp. A class template has no single image to anchor to, so a generic class overrides it only when two of
// its bases each do -- C++ then needs one final overrider here; otherwise every TU using the class would compile the
// override, and a thunk per vtable holding the slot, for nothing.
bool provides_key_function_override(const ClassInterface& ci, const AnnotationContext& ctx);
bool provides_most_derived_overrides(const ClassInterface& ci, const AnnotationContext& ctx);

// How many of the reference class `ci`'s bases declare or inherit the override `provides` asks about. A base no class
// interface describes is a hand-written runtime class (an exception), which declares every one of `object`'s overrides
// itself; `object` declares them without overriding.
template <typename Provides>
int providing_bases(const ClassInterface& ci, const AnnotationContext& ctx, const Provides& provides) {
    return static_cast<int>(std::count_if(ci.bases.begin(), ci.bases.end(), [&](const ResolvedBase& b) {
        const ClassInterface* base = find_class_interface(b.id, ctx);
        return base != nullptr ? provides(*base, ctx) : b.id.name != "object";
    }));
}

// Of a generic class.
bool needs_key_function_override(const ClassInterface& ci, const AnnotationContext& ctx) {
    return providing_bases(ci, ctx, provides_key_function_override) >= 2;
}

bool provides_key_function_override(const ClassInterface& ci, const AnnotationContext& ctx) {
    return ci.type_params.empty() || providing_bases(ci, ctx, provides_key_function_override) != 0;
}

bool needs_most_derived_overrides(const ClassInterface& ci, const AnnotationContext& ctx) {
    return !is_abstract_class(ci, ctx) || providing_bases(ci, ctx, provides_most_derived_overrides) >= 2;
}

// Whether `ci` or one of its ancestors declares the most-derived overrides (NATPY_RT_TYPE_INFO's `__natpy_ti__`).
bool provides_most_derived_overrides(const ClassInterface& ci, const AnnotationContext& ctx) {
    return !is_abstract_class(ci, ctx) || providing_bases(ci, ctx, provides_most_derived_overrides) != 0;
}

void emit_class_object_overrides(std::ostringstream& out, const ClassInterface& ci, const AnnotationContext& ctx,
                                 std::ostringstream* cpp_out);

// Whether `ci`'s descriptor declares a key function override or inherits one other than `type`'s: `generic_type`'s
// for an erased descriptor, an out-of-line one for a non-generic class's.
bool descriptor_provides_key_function(const ClassInterface& ci, const AnnotationContext& ctx) {
    if (ci.type_params.empty() || (!ci.is_value_type && descriptor_is_erased(ci, ctx))) return true;
    return std::any_of(ci.bases.begin(), ci.bases.end(), [&](const ResolvedBase& b) {
        const ClassInterface* base = find_class_interface(b.id, ctx);
        return base != nullptr && descriptor_provides_key_function(*base, ctx);
    });
}

// A generic class's header-defined descriptor needs its own override when two of its bases provide one (the
// descriptor counterpart of needs_key_function_override); every erased base shares `generic_type`'s.
bool descriptor_needs_key_function_override(const ClassInterface& ci, const AnnotationContext& ctx) {
    int providing_bases = 0;
    bool erased_base = false;
    for (const ResolvedBase& b : ci.bases) {
        const ClassInterface* base = find_class_interface(b.id, ctx);
        if (base == nullptr) continue;
        if (!base->is_value_type && descriptor_is_erased(*base, ctx)) {
            if (!erased_base) ++providing_bases;
            erased_base = true;
        } else if (descriptor_provides_key_function(*base, ctx)) {
            ++providing_bases;
        }
    }
    return providing_bases >= 2;
}

void emit_type_descriptor(std::ostringstream& out, const ClassInterface& ci, const AnnotationContext& ctx,
                          const std::string& current_module, bool is_value_type,
                          const std::string& rt_base = "NatPy::rt::type",
                          const std::string& extra_body = "", const std::string& extra_ctor_init = "",
                          std::ostringstream* out_of_line = nullptr, std::ostringstream* cpp_out = nullptr) {
    // `type` itself is provided by the runtime library (`NatPy::rt::type`,
    // object.h), not compiled from natpy_stdlib/builtins.py, so `ci` here
    // never names it -- no special case needed.
    // `tuple[T, ...]`'s class is Python-visible as `tuple` (tuple.md §6).
    // The sequence views a `tuple`/`range` becomes as an object report the class they stand for.
    const std::pair<std::string, std::string> public_name = class_public_name(current_module, ci.name);
    std::string name_str = render_string_literal(public_name.first);
    std::string module_str = render_string_literal(public_name.second);

    // The nested `type`'s own base(s) mirror the outer class's compiled
    // bases, interfaces included (runtime-type-info.md §5a), so
    // inherited-but-not-overridden property members (below) are exposed on
    // the derived `type` automatically via ordinary C++ member inheritance,
    // without duplicating the base's own Property singleton, and a
    // `type[Derived]` converts to `type[Base]`. A hand-written RT base (e.g.
    // `Exception`) is excluded; a class with no compiled base falls back to
    // `NatPy::rt::type` directly.
    //
    // Every base here is inherited `virtual`, and *every* level's own
    // constructor (below) always directly initializes the ultimate root
    // `NatPy::rt::type(name_str, module_str)` with its OWN identity --
    // never by delegating through an immediate parent's constructor call.
    // This is required, not just a style choice: `NatPy::rt::type`'s
    // `__name__`/`__module__` fields live on a single shared subobject reachable
    // through every level of the chain, and C++ only allows the *concrete,
    // most-derived* class being constructed to initialize a virtual base
    // (an intermediate level's own attempt to do so is simply ignored) --
    // with a plain, non-virtual chain, only the immediate parent's hardcoded
    // literal name would ever reach that shared subobject, permanently
    // stuck at the base class's own identity for every subclass. Virtual
    // inheritance at every level, plus every level unconditionally listing
    // the root directly, is what lets each concrete class's own `type()`
    // correctly own that field regardless of chain depth -- and, as a
    // welcome side effect, this also makes a multi-base diamond (e.g. two
    // compiled non-interface bases) work correctly for free.
    std::vector<const ResolvedBase*> compiled_bases;
    for (const ResolvedBase& b : ci.bases) {
        if (find_class_interface(b.id, ctx) == nullptr) continue;
        compiled_bases.push_back(&b);
    }

    // Generic-instance spelling for this class's own properties' `I` type
    // argument -- mirrors the free property-accessor declarations' own
    // `instance_ref` construction (this file's property-accessor loop) so a
    // generic class's `type` template and its free accessors agree.
    bool is_generic = !ci.type_params.empty();
    std::string generic_suffix;
    if (is_generic) {
        generic_suffix += "<";
        for (size_t i = 0; i < ci.type_params.size(); ++i) {
            if (i != 0) generic_suffix += ", ";
            generic_suffix += ci.type_params[i].name;
        }
        generic_suffix += ">";
    }
    std::string class_cpp_name = qualified_class_name(ci.id, current_module, &ctx) + generic_suffix;
    std::string instance_ref = "NatPy::rt::Ref<" + class_cpp_name + ">";

    if (!is_value_type && descriptor_is_erased(ci, ctx)) {
        // No descriptor class: the class object is the runtime's, made from this instantiation's TypeInfo.
        out << "    using type_npy7 = NatPy::rt::generic_type;\n";
        out << "    static NatPy::rt::Ref<NatPy::rt::generic_type> s__class__() { return "
               "NatPy::rt::natpy_generic_class_of(NatPy::rt::natpy_type_info<"
            << class_cpp_name << ">(), " << name_str << ", " << module_str << "); }\n";
        emit_class_object_overrides(out, ci, ctx, cpp_out);
        return;
    }

    // An erased base's descriptor is `generic_type`, spelled once however many erased bases there are.
    std::vector<std::string> descriptor_base_names;
    bool erased_base = false;
    for (const ResolvedBase* b : compiled_bases) {
        const ClassInterface* bci = find_class_interface(b->id, ctx);
        if (!bci->is_value_type && descriptor_is_erased(*bci, ctx)) {
            if (!erased_base) descriptor_base_names.push_back("NatPy::rt::generic_type");
            erased_base = true;
            continue;
        }
        descriptor_base_names.push_back(base_class_cpp_name(*b, current_module, ctx) + "::type_npy7");
    }

    // In split mode, `out` (still inside the enclosing class) gets only the
    // forward declaration + `s__class__()`'s own declaration; everything
    // else -- the full nested-class definition and `s__class__()`'s body --
    // goes to `def_out` (`*out_of_line`), qualified with `<Class>::` since it
    // now lives at namespace scope, not nested inside the enclosing class.
    std::ostringstream& def_out = (out_of_line != nullptr) ? *out_of_line : out;
    std::string qualifier = (out_of_line != nullptr) ? (ci.name + "::") : "";
    if (out_of_line != nullptr) {
        out << "    class type_npy7;\n";
        out << "    " << ctx.export_api << "static NatPy::rt::Ref<type_npy7> s__class__();\n";
    }

    def_out << "    class " << qualifier << "type_npy7 : ";
    if (descriptor_base_names.empty()) {
        def_out << "virtual public " << rt_base;
    } else {
        for (size_t i = 0; i < descriptor_base_names.size(); ++i) {
            if (i != 0) def_out << ", ";
            def_out << "virtual public " << descriptor_base_names[i];
        }
    }
    def_out << " {\n";
    def_out << "    public:\n";
    {
        // A descriptor is on the primary chain exactly when the class it describes is (runtime-type-info.md §1).
        natpy::sema::ClassLookup lookup = [&](const TypeId& id) { return find_class_interface(id, ctx); };
        bool primary = is_value_type || natpy::sema::class_is_stateful(ci, lookup);
        std::vector<std::string> descriptor_bases;
        if (descriptor_base_names.empty()) {
            descriptor_bases.push_back(rt_base);
        } else {
            for (const std::string& b : descriptor_base_names) {
                descriptor_bases.push_back(b.rfind("NatPy::rt::", 0) == 0 ? b : "typename " + b);
            }
        }
        def_out << nti_members("        ", "type_npy7",
                               "NatPy::rt::natpy_type_mix(NatPy::rt::natpy_type_hash(\"builtins.type\"), " +
                                   nti_type_id_expr(ci, current_module) + ")",
                               primary, descriptor_bases, "type", /*instantiable=*/true, nullptr, current_module, "",
                               ctx.export_api, cpp_out, ci.name + "::type_npy7");
    }
    // `__tp<TP, TS>` is a local shorthand for this class's own `_Property<I, TP, TS>`
    if (!ci.properties.empty()) def_out << "        template <typename __natpy_TP, typename __natpy_TS> using __tp = NatPy::builtins::_Property<"
            << instance_ref << ", __natpy_TP, __natpy_TS>;\n";
    // What a `type[T]` parameter's `T` stands for once deduced from this descriptor (natpy_rt/object.h's type_instance).
    def_out << "        using natpy_instance = " << (is_value_type ? class_cpp_name : instance_ref) << ";\n";
    // The mem-initializer list is built once and then either spliced inline
    // (generic classes, whose members must stay in the header) or written to
    // `cpp_out` as an out-of-line definition. Keeping it out of the header is
    // what stops every consumer TU from instantiating this class's
    // `natpy_make_ref<type>` / `natpy_make_ref<Property<...>>` chain -- and, through it,
    // the whole SGCL allocator template chain -- for a class it never uses.
    std::ostringstream ctor_init;
    // The described class's TypeInfo: a value type's instances are its boxes (runtime-type-info.md §5).
    std::string described = is_value_type ? "NatPy::rt::Boxed<" + class_cpp_name + ">" : class_cpp_name;
    ctor_init << "NatPy::rt::type(" << name_str << ", " << module_str << ", NatPy::rt::natpy_type_info<" << described
              << ">())";
    // Each of this class's own/overridden properties gets a descriptor accessor `__prop_<name>()` (an inherited one is
    // reached through C++ member inheritance from the base's descriptor; classes-inheritance.md's type[C] note covers
    // where that static resolution is observable). The `__prop_` prefix keeps a property named `__name__`/`__module__`
    // from shadowing `NatPy::rt::type`'s identity fields. The accessor is a member template whose body depends on its
    // parameter, and it builds the descriptor on first call: only a TU that reads `C.prop` instantiates
    // `_Property<I, V, S>` and its three `Callable`s, which otherwise dominated every class TU's object size. Being in
    // a header, the descriptor is one per process through the owner's registry (shared-libraries.md I2). A value type
    // gets none: `_Property` round-trips a `Ref<object-subclass>` instance.
    ctor_init << extra_ctor_init;
    if (cpp_out != nullptr) {
        def_out << "        " << ctx.export_api << "type_npy7();\n";
    } else {
        def_out << "        type_npy7() : " << ctor_init.str() << " {}\n";
    }
    if (!is_value_type) {
        for (const PropertyInfo& p : ci.properties) {
            const std::string tp = property_descriptor_alias(p, current_module, ctx);
            std::string key = "NatPy::rt::natpy_type_mix(NatPy::rt::natpy_type_hash(" +
                              render_string_literal(current_module + "." + ci.name + ".property:" + p.name) + ")";
            for (const natpy::sema::ResolvedTypeParam& t : ci.type_params) {
                key += ", NatPy::rt::natpy_type_id_v<" + t.name + ">";
            }
            key += ")";
            def_out << "        template <typename __natpy_D = void> NatPy::rt::Ref<" << tp << "> __prop_" << p.name
                    << "() {\n"
                    << "            using __natpy_P = std::conditional_t<std::is_void_v<__natpy_D>, " << tp << ", __natpy_D>;\n"
                    << "            struct __natpy_tag { static constexpr uint64_t natpy_registry_key() { return " << key
                    << "; } };\n"
                    << "            return NatPy::rt::natpy_process_static<__natpy_tag, NatPy::rt::Ref<__natpy_P>>([] {\n"
                    << "                return NatPy::rt::natpy_make_init<__natpy_P>(" << render_property_ctor_args(
                           class_cpp_name, p,
                           covariant_call_name(ci, "__natpy_get_" + p.name, "__natpy_get_" + p.name, ctx, current_module),
                           covariant_call_name(ci, "__natpy_set_" + p.name, "__natpy_set_" + p.name, ctx, current_module))
                    << ");\n            });\n        }\n";
        }
    }
    // The key function (shared-libraries.md I3): out of line, so the descriptor's vtable and typeinfo are strong in
    // this module's image rather than a weak copy in every image that uses it. A generic class's has no single image,
    // so it is declared only where two bases each declare one (needs_key_function_override).
    if (cpp_out != nullptr) {
        def_out << "        " << ctx.export_api << "void __natpy_key_function__() override;\n";
        *cpp_out << "void " << ci.name << "::type_npy7::__natpy_key_function__() {}\n";
    } else if (descriptor_needs_key_function_override(ci, ctx)) {
        def_out << "        void __natpy_key_function__() override {}\n";
    }
    def_out << extra_body;
    def_out << "    };\n";
    if (cpp_out != nullptr) {
        // Declaration only here; both bodies land in the module's `.cpp`,
        // qualified with the enclosing class since they sit at namespace
        // scope. `s__class__()` keeps its function-local static, so the
        // singleton stays lazily initialized.
        if (out_of_line == nullptr) out << "    " << ctx.export_api << "static NatPy::rt::Ref<type_npy7> s__class__();\n";
        *cpp_out << ci.name << "::type_npy7::type_npy7() : " << ctor_init.str() << " {}\n";
        *cpp_out << "NatPy::rt::Ref<" << ci.name << "::type_npy7> " << ci.name
                 << "::s__class__() { static auto i = NatPy::rt::natpy_make_ref<type_npy7>(); return i; }\n";
    } else {
        // A header-defined descriptor (a generic class's) would be one object per image; the process registry, keyed
        // by the descriptor type's own name, makes it one per process (shared-libraries.md I2).
        out << "    static NatPy::rt::Ref<type_npy7> s__class__() { " << process_static_descriptor("type_npy7") << " }\n";
    }
    if (!is_value_type) emit_class_object_overrides(out, ci, ctx, cpp_out);
}

// A reference class's own key function. Its `__class__()` and dynamic repr/str/format/==/hash come from its TypeInfo's
// NatpyDynOps (type_info.h), so nothing else is emitted here.
void emit_class_object_overrides(std::ostringstream& out, const ClassInterface& ci, const AnnotationContext& ctx,
                                 std::ostringstream* cpp_out) {
    if (cpp_out != nullptr) {
        // The class's own key function, for the descriptor's reasons.
        out << "    " << ctx.export_api << "void __natpy_key_function__() override;\n";
        *cpp_out << "void " << ci.name << "::__natpy_key_function__() {}\n";
    } else if (needs_key_function_override(ci, ctx)) {
        out << "    void __natpy_key_function__() override {}\n";
    }
}

// Emits a `friend` free operator inside a `@value_type` struct body for a
// reflected arithmetic dunder (`__radd__`/`__rsub__`/`__rmul__`,
// operators-dunders.md §3 "Value types"): the friend-function trick is what
// lets a primitive on the left-hand side (`2.0 * Scale(...)`) resolve --
// an ordinary (non-friend) member operator can only ever be found when the
// struct is the *left* operand. `m` is the reflected method itself (already
// declared, under its `cpp_method_name`-renamed name, by the caller's normal
// method loop); this only adds the friend wrapper that forwards to it.
// Parallel to, but distinct from, emit_glue_pair below (that one is for
// reference types, which need a null check and can't put a friend inside a
// polymorphic class the way a flat value struct can).
// Hashing a value of type `id` cannot throw: a number, a bool, a string, an enum, or a fixed tuple or @value_type
// whose own hash is synthesized from fields that hash without throwing. Anything else -- an unhashable non-frozen
// value type, a list, a user `__hash__` -- may raise TypeError, so a hash built from it is not `noexcept`.
bool struct_hash_nothrow(const std::vector<ResolvedField>& fields, const AnnotationContext& ctx);
bool value_hash_nothrow(const TypeId& id, const AnnotationContext& ctx) {
    if (is_builtins_module(id.module)) {
        if (natpy::analysis::is_builtin_named(id, {"int", "float", "bool", "str", "bytes", "_NoneType"})) return true;
        if (id.name == "tuple") {
            return std::all_of(id.args.begin(), id.args.end(), [&](const TypeId& a) { return value_hash_nothrow(a, ctx); });
        }
    }
    if (natpy::sema::is_native_cpp_module(id.module)) return true;
    const ClassInterface* ci = find_class_interface(id, ctx);
    if (ci == nullptr) return false;
    if (ci->enum_kind != natpy::sema::EnumKind::None) return true;
    if (!ci->is_value_type || natpy::sema::dataclass_hash_action(*ci) != natpy::sema::DataclassHashAction::Synthesize) {
        return false;
    }
    return struct_hash_nothrow(collect_value_type_fields(*ci, ctx), ctx);
}

bool struct_hash_nothrow(const std::vector<ResolvedField>& fields, const AnnotationContext& ctx) {
    return std::all_of(fields.begin(), fields.end(), [&](const ResolvedField& f) {
        return !natpy::sema::dataclass_field_hashed(f) || value_hash_nothrow(f.type.id, ctx);
    });
}

void emit_value_friend_operator(std::ostringstream& out, const ClassInterface& ci, const AnnotationContext& ctx,
                                 const ResolvedFunction& m, const char* op_symbol) {
    if (m.params.empty() || has_keyword_only_params(m.params)) return;  // no operand to be the right one of
    const std::string& current_module = ctx.own_interface.dotted_name;
    std::string ret = render_return_type(m, current_module, &ctx);
    const ResolvedType& operand = m.params[0].type;
    // Two values of one class never add through `__radd__`.
    if (operand.id.module == ci.id.module && operand.id.name == ci.id.name) return;
    const std::string other_t = cpp_param_type(operand, current_module, &ctx);
    out << "    friend " << ret << " operator" << op_symbol << "(" << other_t << " other, const " << ci.name
        << "& self)";
    if (emits_noexcept(m)) out << " noexcept";
    out << " { return self." << cpp_method_name(m.name, /*is_value_type=*/true) << "(other); }\n";
}

}  // namespace

// The body of a `@dataclass`'s synthesized `__repr__` over the `repr=True` fields, in field order.
std::string dataclass_repr_call(const std::vector<ResolvedField>& fields, const AnnotationContext& ctx) {
    std::string names;
    std::string values;
    for (const ResolvedField& f : fields) {
        if (!f.repr) continue;
        names += (names.empty() ? "\"" : ", \"") + f.name + "\"";
        const std::string value = "this->" + cpp_safe_identifier(f.name);
        const ClassInterface* eci = find_class_interface(f.type.id, ctx);
        if (eci != nullptr && natpy::sema::is_erased_enum_kind(eci->enum_kind)) {
            values += ", NatPy::rt::NatpyEnumMember(" + value + ", " +
                      erased_enum_helper(*eci, "repr", ctx.own_interface.dotted_name) + "_of)";
        } else {
            values += ", " + value;
        }
    }
    return "NatPy::rt::natpy_dataclass_repr(this, {" + names + "}" + values + ")";
}

// A member of a class template, or a member template, is declared in the class body and defined after every class of
// the module (ctx.deferred_header_definitions): the class order only accounts for bases, so a body inside the class
// could use a class of this module that is still incomplete there (generics.md §2).
static void defer_member_template(std::ostringstream& out, const TypedModule& typed, const ClassInterface& ci,
                                  const ResolvedFunction& m, const AnnotationContext& ctx, const std::string& prefix,
                                  bool add_override = false) {
    const std::string& current_module = ctx.own_interface.dotted_name;
    std::string key = method_body_key(ci, m);
    std::string decl = render_generic_definition(typed, ctx.own_interface, ctx.outline, ctx.all_interfaces, key,
                                                 add_override, ctx.emit_line_directives, GenericSplice::Declaration);
    std::string def =
        render_generic_definition(typed, ctx.own_interface, ctx.outline, ctx.all_interfaces, key,
                                  /*add_override=*/false, ctx.emit_line_directives, GenericSplice::OutOfClass);
    out << "    " << render_template_params(m.type_params, ctx, current_module, true, &m.params);
    out << "    " << prefix << decl;
    *ctx.deferred_header_definitions << render_class_template_params(ci, ctx, current_module, false)
                                     << render_template_params(m.type_params, ctx, current_module, false, &m.params)
                                     << def;
}

// The virtual side of a dispatched generic method (generics.md §4a). The root class declares `m` itself as a template that
// converts its arguments to the erased slot's types, calls the slot and converts the result back; each class with a body
// implements the slot by instantiating that body at the erased types.
void emit_generic_dispatch(std::ostringstream& out, const ClassInterface& ci, const ResolvedFunction& m,
                           const AnnotationContext& ctx, std::ostringstream* cpp_out) {
    const std::string& module = ctx.own_interface.dotted_name;
    const std::string cpp_name = cpp_method_name(m.name, /*is_value_type=*/false);
    const std::string slot = cpp_name + "__natpy_erased";
    const ResolvedFunction erased = natpy::sema::erased_signature(m);
    const std::string class_header = render_class_template_params(ci, ctx, module, false);
    std::string self = ci.name;
    if (!ci.type_params.empty()) {
        self += "<";
        for (size_t i = 0; i < ci.type_params.size(); ++i) self += (i != 0 ? ", " : "") + ci.type_params[i].name;
        self += ">";
    }
    const natpy::sema::ClassLookup lookup = [&](const TypeId& id) { return find_class_interface(id, ctx); };
    const ClassInterface& root = *natpy::sema::dispatch_root_class(ci, m.name, lookup);
    const ResolvedInterface& root_module = root.id.module == module ? ctx.own_interface : ctx.all_interfaces.at(root.id.module);
    const std::vector<const ClassInterface*> direct =
        natpy::sema::direct_dispatch_classes(root, m.name, root_module.classes, lookup);
    if (!direct.empty()) {
        size_t which = 0;
        for (size_t i = 0; i < direct.size(); ++i) {
            if (direct[i]->id == ci.id) which = i + 1;
        }
        out << "    " << (m.dispatches ? "virtual " : "") << "NatPy::rt::NatpyMethodBody " << cpp_name << "__natpy_body()"
            << (m.dispatches ? "" : " override") << " { return "
            << (which != 0 ? "{static_cast<" + self + "*>(this), " + std::to_string(which) + "}" : std::string("{}")) << "; }\n";
    }
    if (m.dispatches) {
        const std::string result = render_return_type(m, module, &ctx);
        out << "    " << render_template_params(m.type_params, ctx, module, true, &m.params) << "    " << result << " "
            << cpp_name << "(" << render_params(m.params, module, true, &ctx) << ");\n";
        std::string args;
        for (size_t i = 0; i < m.params.size(); ++i) {
            const std::string from = cpp_storage_type(m.params[i].type, module, &ctx);
            const std::string to = cpp_storage_type(erased.params[i].type, module, &ctx);
            const std::string name = cpp_safe_identifier(m.params[i].name);
            args += (i != 0 ? ", " : "") + (from == to ? name : "NatPy::rt::natpy_variance_convert<" + to + ">(" + name + ")");
        }
        const std::string call = "this->" + slot + "(" + args + ")";
        std::string bodies;
        if (!direct.empty()) {
            std::string type_args, names;
            for (const natpy::sema::ResolvedTypeParam& tp : m.type_params) type_args += (type_args.empty() ? "" : ", ") + tp.name;
            for (const ResolvedParam& p : m.params) names += (names.empty() ? "" : ", ") + cpp_safe_identifier(p.name);
            bodies = "    const NatPy::rt::NatpyMethodBody body__ = this->" + cpp_name + "__natpy_body();\n    switch (body__.which) {\n";
            for (size_t i = 0; i < direct.size(); ++i) {
                const std::string target = "static_cast<" + direct[i]->name + "*>(body__.self)->template " + cpp_name +
                                           "__natpy_impl<" + type_args + ">(" + names + ")";
                bodies += "        case " + std::to_string(i + 1) + ": " +
                          (m.returns_none ? target + "; return;" : "return " + target + ";") + "\n";
            }
            bodies += "        default: break;\n    }\n";
        }
        *ctx.deferred_header_definitions
            << class_header << render_template_params(m.type_params, ctx, module, false, &m.params) << result << " " << self
            << "::" << cpp_name << "(" << render_params(m.params, module, false, &ctx) << ") {\n" << bodies << "    "
            << (m.returns_none ? call : "return NatPy::rt::natpy_unerased<" + result + ">(" + call + ")") << ";\n}\n\n";
    }
    const std::string result = render_return_type(erased, module, &ctx);
    const std::string signature = slot + "(" + render_params(erased.params, module, false, &ctx) + ")";
    out << "    " << (ci.type_params.empty() ? ctx.export_api : "") << (m.dispatches ? "virtual " : "") << result << " "
        << signature << (m.dispatches ? "" : " override") << (m.is_abstract ? " = 0;\n" : ";\n");
    if (m.is_abstract) return;
    std::string type_args;
    for (const natpy::sema::ResolvedTypeParam& tp : m.type_params) {
        ResolvedType arg;
        arg.id = natpy::sema::erased_type_argument(tp);
        arg.set_nullable(arg.id.nullable);
        type_args += (type_args.empty() ? "" : ", ") + cpp_storage_type(arg, module, &ctx);
    }
    std::string args;
    for (const ResolvedParam& p : m.params) args += (args.empty() ? "" : ", ") + cpp_safe_identifier(p.name);
    const std::string def = result + " " + self + "::" + signature + " {\n    " + (m.returns_none ? "" : "return ") + "this->" +
                            (ci.type_params.empty() ? "" : "template ") + dispatched_body_cpp_name(ci, m, cpp_name, ctx) + "<" +
                            type_args + ">(" + args + ");\n}\n\n";
    if (ci.type_params.empty()) *cpp_out << def;
    else *ctx.deferred_header_definitions << class_header << def;
}

// Whether comparing two values of type `id` with `==` may run a user's `__eq__`. A class handle's always may: it can hold
// an instance of a subclass. `inside` names the structs being asked about: one holds a list of itself.
bool equality_may_run_code(const TypeId& id, const AnnotationContext& ctx, std::set<std::string> inside = {}) {
    if (id.is_type_param) return true;
    static constexpr std::initializer_list<std::string_view> kPure = {
        "int", "float", "bool", "None", "Callable", "str", "bytes", "bytearray", "range", "slice", "_NoneType"};
    static constexpr std::initializer_list<std::string_view> kContainers = {
        "tuple", "list", "dict", "set", "frozenset", "_VarTuple", "_OrderedDict"};
    if (natpy::analysis::is_builtin_named(id, kPure)) return false;
    if (natpy::analysis::is_builtin_named(id, kContainers)) {
        return std::any_of(id.args.begin(), id.args.end(),
                           [&](const TypeId& a) { return equality_may_run_code(a, ctx, inside); });
    }
    const ClassInterface* ci = find_class_interface(id, ctx);
    if (ci == nullptr) return id.name == "object";  // else a native C++ type
    if (ci->enum_kind != natpy::sema::EnumKind::None) return false;
    if (!ci->is_value_type) return true;
    if (ctx.all_interfaces.at(id.module).from_stdlib) return false;
    if (find_method_recursive(*ci, "__eq__", ctx) != nullptr) return true;
    if (!ci->dataclass.present || !ci->dataclass.eq) return false;
    if (!inside.insert(id.module + "::" + id.name).second) return false;  // its other fields decide
    const std::vector<ResolvedField> fields = collect_value_type_fields(*ci, ctx);
    return std::any_of(fields.begin(), fields.end(),
                       [&](const ResolvedField& f) { return equality_may_run_code(f.type.id, ctx, inside); });
}

// Whether a struct of `fields` holds a float beside something that is no plain memory: a copy of a NaN is unequal to it,
// and the bytes of the two cannot be compared. Not asked of a type parameter's fields, whose `==` may run any code.
bool hides_a_nan(const std::vector<ResolvedField>& fields, const AnnotationContext& ctx) {
    bool has_float = false;
    bool has_handle = false;
    const std::function<void(const TypeId&)> look = [&](const TypeId& id) {
        const ClassInterface* ci = find_class_interface(id, ctx);
        if (natpy::analysis::is_builtin_named(id, {"float"})) has_float = true;
        if ((ci != nullptr && !ci->is_value_type) || natpy::analysis::is_builtin_named(id, {"object", "Callable", "str"})) {
            has_handle = true;
        } else if (ci != nullptr) {
            for (const ResolvedField& f : collect_value_type_fields(*ci, ctx)) look(f.type.id);
        } else if (natpy::analysis::is_builtin_named(id, {"tuple"})) {
            for (const TypeId& a : id.args) look(a);
        }
    };
    for (const ResolvedField& f : fields) look(f.type.id);
    return has_float && has_handle;
}

// Whether `==` calls two structs of `fields` equal of which neither is a copy of the other: a field it leaves out, or an
// object it compares by content. A `str`, which nothing can change, is as good as its copy.
bool equal_without_being_a_copy(const std::vector<ResolvedField>& fields, const AnnotationContext& ctx) {
    const std::function<bool(const TypeId&)> compares_content = [&](const TypeId& id) {
        if (natpy::analysis::is_builtin_named(id, {"str"})) return false;
        if (natpy::analysis::is_builtin_named(id, {"tuple"})) return std::any_of(id.args.begin(), id.args.end(), compares_content);
        const ClassInterface* ci = find_class_interface(id, ctx);
        if (ci == nullptr || ci->enum_kind != natpy::sema::EnumKind::None) return false;
        return !ci->is_value_type || equal_without_being_a_copy(collect_value_type_fields(*ci, ctx), ctx);
    };
    return std::any_of(fields.begin(), fields.end(),
                       [&](const ResolvedField& f) { return !f.compare || compares_content(f.type.id); });
}

bool mentions_callable(const TypeId& id) {
    return natpy::analysis::is_builtin_named(id, {"Callable"}) ||
           std::any_of(id.args.begin(), id.args.end(), mentions_callable);
}

void emit_value_struct(std::ostringstream& out, const ClassInterface& ci, const AnnotationContext& ctx,
                        const TypedModule& typed, std::ostringstream* cpp_out) {    const ResolvedBase* value_base = nullptr;
    for (const ResolvedBase& b : ci.bases) {
        if (b.category == TypeCategory::Value) {
            value_base = &b;
            break;
        }
    }
    const std::string& current_module = ctx.own_interface.dotted_name;
    bool is_generic = !ci.type_params.empty();

    // A @value_type struct never gets a separate forward declaration (the
    // forward-declare loop below only covers reference/interface classes),
    // so this is its one and only declaration -- defaults belong here.
    out << render_class_template_params(ci, ctx, current_module, /*include_defaults=*/true);
    out << "struct " << ci.name;
    // Same generic-base-needs-template-args fix as base_class_cpp_name
    // above (a @value_type base can be a specific generic instantiation
    // too, e.g. `class IntPair(Pair[int]):`).
    if (value_base != nullptr) out << " : public " << base_class_cpp_name(*value_base, current_module, ctx);
    out << " {\n";
    // A value type has no TypeInfo of its own; its id names it as a type argument and as a boxed object's class.
    out << "    using natpy_type_self = " << ci.name << ";\n";
    out << nti_id_decl("    ", nti_type_id_expr(ci, current_module));
    // Class-body-level `__emit_cpp__(...)` (docs/04-compiler-internals/
    // cpp-glue.md): spliced verbatim, in source order, before any
    // NatPy-declared field -- see this file's emit_ref_class for the fuller
    // rationale (identical placement rule for both class shapes).
    for (const std::string& raw : ci.emit_cpp) out << marked_glue(raw) << "\n";
    for (const ResolvedField& f : ci.fields) {
        if (base_holds_field(ci, f.name, ctx)) continue;
        out << "    " << cpp_storage_type(f.type, current_module, &ctx) << " " << cpp_safe_identifier(f.name) << ";\n";
    }
    for (const ResolvedField& f : ci.class_constants) out << render_class_constant_decl(f, current_module, ctx);
    emit_dataclass_default_helpers(out, ci, ctx, cpp_out);

    // Constructor. Two shapes (value-vs-reference.md §2 / §2a):
    //   1. Default: mechanical, over the field list (base @value_type fields
    //      first, then own), defined inline here -- S6a never sees typed
    //      bodies, but a field-copy ctor needs none.
    //   2. A user `def __init__(self, ...)`: that
    //      `__init__` becomes the struct's C++ constructor -- an arbitrary
    //      CPython-shaped signature with native C++ defaults. The mechanical
    //      field ctor is suppressed entirely (there is exactly one ctor).
    //      The user body is emitted out-of-line in the .cpp (emit_source
    //      .cpp's emit_constructor) for a non-generic class, or spliced
    //      inline here for a generic one (C++ templates can't split .h/.cpp,
    //      generics.md §4). The body assigns every no-default field; value-
    //      type fields are plain non-const members, so body assignment is
    //      fine and frozen-ness is still enforced by the absence of setters.
    std::vector<ResolvedField> all_fields = collect_value_type_fields(ci, ctx);
    if (has_own_method(ci, "__init__")) {
        for (const ResolvedFunction& m : ci.methods) {
            if (m.name != "__init__") continue;
            out << render_kwonly_struct_decl(m.params, m.name, current_module, "    ", &ctx, m.type_params, is_generic);
            if (is_generic) {
                out << "\n    "
                    << render_generic_definition(typed, ctx.own_interface, ctx.outline, ctx.all_interfaces,
                                                 method_body_key(ci, m), /*add_override=*/false,
                                                 ctx.emit_line_directives);
                continue;
            }
            std::string kw_struct_type =
                has_keyword_only_params(m.params) ? kwonly_struct_usage_name(m.name, m.type_params, m.params) : "";
            out << "\n    " << ctx.export_api << ci.name << "("
                << render_params(m.params, current_module, /*with_defaults=*/true, &ctx, kw_struct_type) << ")"
                << (emits_noexcept(m) ? " noexcept" : "") << ";\n";
        }
    } else if (value_base != nullptr && !ci.dataclass.present &&
               find_method_recursive(ci, "__init__", ctx) != nullptr) {
        out << "\n    using " << base_class_cpp_name(*value_base, current_module, ctx) << "::"
            << find_class_interface(value_base->id, ctx)->name << ";\n";
    } else if (dataclass_init_is_method(ci, ctx) ||
               (value_base != nullptr && find_method_recursive(ci, "__init__", ctx) != nullptr)) {
        // Each field on its own: the base's constructor would run its `__post_init__`, or its own `__init__`, too early.
        out << "\n    " << ci.name << "("
            << render_params(natpy::sema::dataclass_init_params(all_fields, ci.id), current_module, /*with_defaults=*/true, &ctx)
            << ") : " << ci.name << "(NatPy::rt::LateInit{}) {\n";
        emit_dataclass_init_stores(out, all_fields, ci, ctx);
        out << "    }\n";
    } else {
        out << "\n    " << ci.name << "("
            << render_params(natpy::sema::dataclass_init_params(all_fields, ci.id), current_module, /*with_defaults=*/true, &ctx)
            << ")";
        std::vector<std::string> init_parts;
        if (value_base != nullptr) {
            const ClassInterface* bci = find_class_interface(value_base->id, ctx);
            std::vector<ResolvedField> base_fields = collect_value_type_fields(*bci, ctx);
            std::string args;
            for (size_t i = 0; i < base_fields.size(); ++i) {
                if (i != 0) args += ", ";
                args += cpp_safe_identifier(base_fields[i].name);
            }
            init_parts.push_back(base_class_cpp_name(*value_base, current_module, ctx) + "(" + args + ")");
        }
        for (const ResolvedField& f : ci.fields) {
            if (base_holds_field(ci, f.name, ctx)) continue;
            init_parts.push_back(cpp_safe_identifier(f.name) + "(" + ctor_param_read(f) + ")");
        }
        if (!init_parts.empty()) {
            out << " : ";
            for (size_t i = 0; i < init_parts.size(); ++i) {
                if (i != 0) out << ", ";
                out << init_parts[i];
            }
        }
        out << " {}\n";
    }

    // Empty-state constructor (runtime/include/natpy_rt/detail/late_init.h).
    // A *field* of this struct type, in some other class, may be
    // late-initialized: its owner's `__init__` assigns it from a statement
    // the member-initializer list can't hoist, so the member is constructed
    // empty first and assigned in the constructor body
    // (classes-inheritance.md §4a). Member-wise empty -- it deliberately
    // does not run this type's own `__init__`, which is arbitrary user code.
    out << "\n    explicit " << ci.name << "(NatPy::rt::LateInit)";
    {
        std::vector<std::string> late_parts;
        if (value_base != nullptr) {
            late_parts.push_back(base_class_cpp_name(*value_base, current_module, ctx) + "(NatPy::rt::LateInit{})");
        }
        for (const ResolvedField& f : ci.fields) {
            if (base_holds_field(ci, f.name, ctx)) continue;
            late_parts.push_back(cpp_safe_identifier(f.name) + "(" +
                                  render_empty_state(cpp_storage_type(f.type, current_module, &ctx)) + ")");
        }
        if (!late_parts.empty()) {
            out << " : ";
            for (size_t i = 0; i < late_parts.size(); ++i) {
                if (i != 0) out << ", ";
                out << late_parts[i];
            }
        }
    }
    out << " {}\n";

    // dunder-methods.md §1: a value type's `__del__(self)` is its C++ destructor body -- the struct isn't
    // GC-managed (memory-model.md §1) and has no base chain, so C++'s destructor timing is already exact.
    const ResolvedFunction* del = nullptr;
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == "__del__") del = &m;
    }
    if (del != nullptr && is_generic) {
        out << "    "
            << render_generic_definition(typed, ctx.own_interface, ctx.outline, ctx.all_interfaces, ci.name + ".__del__",
                                         /*add_override=*/false, ctx.emit_line_directives);
    } else if (del != nullptr) {
        out << "    " << ctx.export_api << "~" << ci.name << "();\n";
    }

    // Keyword-only-parameter bundle structs (type_mapping.h's "Keyword-only
    // parameter struct/bitfield lowering"): one nested struct per method
    // that has any keyword-only parameters, declared here -- before any
    // method that uses it as a parameter type -- so ordinary "declared
    // before used" class-member lookup finds it. A generic class's/method's
    // own type parameters are handled by render_kwonly_struct_decl itself
    // (only templated over whichever ones a keyword-only parameter's type
    // actually mentions, type_mapping.h's kwonly_struct_relevant_type_
    // params) -- a class-generic-only method (the common case) stays a
    // perfectly ordinary nested struct, implicitly reaching the class's own
    // template parameters just by being declared inside its body.
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == "__init__") continue;  // declared ahead of the constructor
        out << render_kwonly_struct_decl(m.params, m.name, current_module, "    ", &ctx, m.type_params, is_generic);
    }

    bool has_explicit_eq = has_own_method(ci, "__eq__");
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == "__init__" || m.name == "__del__") continue;  // value types don't get a user-authored ctor in this battery
        bool method_is_generic = !m.type_params.empty();
        if (is_generic || method_is_generic) {
            defer_member_template(out, typed, ci, m, ctx, m.is_static || m.is_classmethod ? "static " : "");
            continue;
        }
        std::string cpp_name = cpp_method_name(m.name, /*is_value_type=*/true);
        bool is_static_like = m.is_static || m.is_classmethod;
        std::string kw_struct_type = has_keyword_only_params(m.params) ? kwonly_struct_name(m.name) : "";
        const std::string api = member_defined_in_header(ci, m) ? "inline " : ctx.export_api;
        out << "    " << api << (is_static_like ? "static " : "") << render_return_type(m, current_module, &ctx) << " " << cpp_name
            << "(" << render_params(m.params, current_module, /*with_defaults=*/true, &ctx, kw_struct_type) << ")";
        // `__post_init__` runs as part of the constructor, and assigns fields as it does.
        if (!is_static_like && m.name != "__post_init__") out << " const";
        if (emits_noexcept(m)) out << " noexcept";
        out << ";\n";
        // Reflected arithmetic (operators-dunders.md §3): beyond the ordinary
        // renamed-member declaration above, also emit a `friend` free
        // operator so the primitive can appear on the left (`2.0 * Scale`).
        if (m.name == "__radd__") emit_value_friend_operator(out, ci, ctx, m, "+");
        else if (m.name == "__rsub__") emit_value_friend_operator(out, ci, ctx, m, "-");
        else if (m.name == "__rmul__") emit_value_friend_operator(out, ci, ctx, m, "*");
        else if (m.name == "__rand__") emit_value_friend_operator(out, ci, ctx, m, "&");
        else if (m.name == "__ror__") emit_value_friend_operator(out, ci, ctx, m, "|");
        else if (m.name == "__rxor__") emit_value_friend_operator(out, ci, ctx, m, "^");
        else if (m.name == "__rlshift__") emit_value_friend_operator(out, ci, ctx, m, "<<");
        else if (m.name == "__rrshift__") emit_value_friend_operator(out, ci, ctx, m, ">>");
    }

    // The runtime answers `is` of two values and searches a list of them with the struct's `==`. A user's `__eq__` in
    // reach says so, and `is` then asks field by field; so it does of a struct with no `==`, with one that says
    // more than that one is a copy, or with a float that memory cannot tell a copied NaN by (generics.md §3a).
    const bool runs_code = equality_may_run_code(ci.id, ctx);
    if (runs_code) out << "    static constexpr bool natpy_eq_runs_code = true;\n";
    const bool has_eq =
        find_method_recursive(ci, "__eq__", ctx) != nullptr || (ci.dataclass.present && ci.dataclass.eq);
    if (ci.emit_cpp.empty() && !all_fields.empty() && (runs_code || !has_eq || hides_a_nan(all_fields, ctx) || equal_without_being_a_copy(all_fields, ctx))) {
        out << "    template <typename Same>\n    bool natpy_same_fields(const " << ci.name
            << "& other, const Same& same) const {\n        return ";
        for (size_t f = 0; f < all_fields.size(); ++f) {
            const std::string name = cpp_safe_identifier(all_fields[f].name);
            out << (f != 0 ? " && " : "") << "same(this->" << name << ", other." << name << ")";
        }
        out << ";\n    }\n";
    }

    std::vector<ResolvedField> compared_fields;
    for (const ResolvedField& f : all_fields) {
        if (f.compare) compared_fields.push_back(f);
    }
    if (ci.dataclass.present && !has_explicit_eq) {
        if (ci.dataclass.eq) {
            const bool nothrow =
                std::all_of(compared_fields.begin(), compared_fields.end(), [&](const ResolvedField& f) {
                    return !f.type.is_type_param && natpy::analysis::eq_nothrow(ctx.all_interfaces, f.type.id);
                });
            const char* specifiers = nothrow ? ") const noexcept { return " : ") const { return ";
            out << "    bool operator==(const " << ci.name << "& other" << specifiers;
            if (compared_fields.empty()) {
                out << "true";
            } else {
                for (size_t i = 0; i < compared_fields.size(); ++i) {
                    if (i != 0) out << " && ";
                    std::string fn = cpp_safe_identifier(compared_fields[i].name);
                    // A field of a base that depends on a type parameter is found through `this` alone.
                    const char* own = ci.type_params.empty() || ci.bases.empty() ? "" : "this->";
                    // A callable has no C++ `==` of its own (function.h).
                    if (mentions_callable(compared_fields[i].type.id)) {
                        out << "NatPy::rt::PythonEquator{}(" << own << fn << ", other." << fn << ")";
                    } else {
                        out << "(" << own << fn << " == other." << fn << ")";
                    }
                }
            }
            out << "; }\n";
            out << "    bool operator!=(const " << ci.name << "& other" << specifiers << "!(*this == other); }\n";
        } else {
            out << "    bool operator==(const " << ci.name << "& other) const = delete;\n";
            out << "    bool operator!=(const " << ci.name << "& other) const = delete;\n";
        }
    }

    // A frozen dataclass with eq=True (the default for @value_type -- always
    // frozen) is hashable in real CPython, from the same field tuple used for
    // `__eq__` above. Synthesized here as a member *template* (a dummy
    // defaulted type parameter, never actually varied) rather than an
    // ordinary method: NatpyHasDunderHash's concept check only needs the call
    // `t.__hash__()` to be well-formed against this declaration (explicit
    // `int64_t` return, no deduction needed), which a `requires`-expression
    // resolves without instantiating the body -- so a value type whose
    // fields aren't all hash-able (collections.h's PythonHasher has no
    // overload for every possible field type) still compiles fine as long as
    // nothing actually calls `__hash__()` on it, exactly mirroring how
    // PythonEquator/PythonHasher themselves defer a missing-overload error to
    // the first real usage instead of failing every value type eagerly.
    if (natpy::sema::dataclass_hash_action(ci) == natpy::sema::DataclassHashAction::Synthesize) {
        out << "    template <typename NatpyHashTag = void>\n";
        out << "    int64_t __hash__() const" << (struct_hash_nothrow(all_fields, ctx) ? " noexcept" : "") << " {\n";
        out << "        size_t h = 0;\n";
        for (const ResolvedField& f : all_fields) {
            if (!natpy::sema::dataclass_field_hashed(f)) continue;
            std::string fn = cpp_safe_identifier(f.name);
            out << "        h ^= NatPy::rt::PythonHasher{}(" << fn
                << ") + 0x9e3779b97f4a7c15ULL + (h << 6) + (h >> 2);\n";
        }
        out << "        return static_cast<int64_t>(h);\n";
        out << "    }\n";
    } else if (natpy::sema::dataclass_hash_action(ci) == natpy::sema::DataclassHashAction::Unhashable) {
        // A non-frozen `eq` dataclass has `__hash__ = None` in CPython: hashing one -- as a dict key, a set member,
        // a field of a hashed frozen value -- raises TypeError, exactly as the reference-class version does
        // (emit_dataclass_dunders). A template like the synthesized one, so nothing is instantiated unless hashed.
        out << "    template <typename NatpyHashTag = void>\n";
        out << "    [[noreturn]] int64_t __hash__() const {\n";
        out << "        NatPy::rt::natpy_throw_type_error(\"unhashable type: '" << ci.name << "'\");\n";
        out << "    }\n";
    }

    // @dataclass(order=True) (classes-inheritance.md §5a): the `compare=True`
    // fields compared as a tuple, in field order -- the same
    // natpy_dataclass_order a reference dataclass uses.
    if (ci.dataclass.present && ci.dataclass.order) {
        std::string self_fields;
        std::string other_fields;
        for (size_t i = 0; i < compared_fields.size(); ++i) {
            std::string fn = cpp_safe_identifier(compared_fields[i].name);
            self_fields += (i == 0 ? "this->" : ", this->") + fn;
            other_fields += (i == 0 ? "other." : ", other.") + fn;
        }
        for (const auto& [dunder, op, kind] : {std::tuple<const char*, const char*, const char*>{"__lt__", "<", "Lt"},
                                               {"__le__", "<=", "Le"},
                                               {"__gt__", ">", "Gt"},
                                               {"__ge__", ">=", "Ge"}}) {
            out << "    bool operator" << op << "(const " << ci.name
                << "& other) const { return NatPy::rt::natpy_dataclass_order(NatPy::rt::NatpyOrderOp::" << kind
                << ", std::tie(" << self_fields << "), std::tie(" << other_fields << ")); }\n";
        }
    }

    const auto is_own_type = [&](const TypeId& id) { return id.module == ci.id.module && id.name == ci.id.name; };
    const auto is_object = [](const TypeId& id) { return is_core_type(id, "object"); };
    // A comparison declared on `other: object` boxes a value of the class itself, wherever two of them are compared: an
    // expression, a container's search, a dict key.
    for (const ResolvedFunction& m : ci.methods) {
        const std::string name = cpp_method_name(m.name, /*is_value_type=*/true);
        static const std::set<std::string> kComparisons = {"__eq__", "__ne__", "__lt__", "__le__", "__gt__", "__ge__"};
        if (kComparisons.count(m.name) == 0) continue;
        const ResolvedType& operand = m.params[0].type;
        const std::string storage = cpp_storage_type(operand, current_module, &ctx);
        const bool boxes = is_object(operand.id);
        if (!boxes && !(operand.nullable && is_own_type(operand.id))) continue;
        out << "    bool " << name << "(const " << ci.name << "& other) const { return this->" << name << "(" << storage
            << (boxes ? "(NatPy::rt::natpy_box(other))" : "(other)") << "); }\n";
        if (!boxes || !operand.nullable) continue;
        // Else the standard library would compare an empty `std::optional` without asking the method, and None itself could
        // be either operand.
        out << "    bool " << name << "(decltype(NatPy::rt::natpy_none)) const { return this->" << name << "(" << storage
            << "()); }\n"
            << "    bool " << name << "(const std::optional<" << ci.name << ">& other) const { return other.has_value() ? *this "
            << name.substr(std::string("operator").size()) << " *other : this->" << name << "(" << storage << "()); }\n";
    }

    // `a > b` through `__lt__` alone is `b < a`, the reflected operator (operators-dunders.md §8).
    for (const auto& [dunder, op, reflected, own] :
         {std::tuple<const char*, const char*, const char*, const char*>{"__lt__", "<", "__gt__", ">"},
          {"__le__", "<=", "__ge__", ">="},
          {"__gt__", ">", "__lt__", "<"},
          {"__ge__", ">=", "__le__", "<="}}) {
        const ResolvedFunction* m = nullptr;
        for (const ResolvedFunction& candidate : ci.methods) {
            if (candidate.name == reflected) m = &candidate;
        }
        if (m == nullptr || find_method_recursive(ci, dunder, ctx) != nullptr) continue;
        if (!is_own_type(m->params[0].type.id) && !is_object(m->params[0].type.id)) continue;
        out << "    bool operator" << op << "(const " << ci.name << "& other) const { return other " << own
            << " *this; }\n";
    }

    if (ci.dataclass.present && ci.dataclass.repr && !has_own_method(ci, "__repr__")) {
        out << "    NatPy::rt::Ref<NatPy::builtins::str> __repr__() { return " << dataclass_repr_call(all_fields, ctx)
            << "; }\n";
    }

    emit_type_descriptor(out, ci, ctx, current_module, /*is_value_type=*/true, "NatPy::rt::type", "",
                         "", /*out_of_line=*/nullptr, ci.type_params.empty() ? cpp_out : nullptr);

    out << "};\n\n";
    // std::is_standard_layout_v is asserted only where value_type_is_standard_layout
    // (interface.h) holds: single value-type inheritance (modules.md §3) lets a base and its
    // subclass both declare fields, which breaks standard layout, as does embedding such a type
    // or a fixed tuple of several slots (`std::tuple` is not standard-layout).
    // Not asserting is_trivially_copyable_v here: a value type may embed a
    // `str` field (NatPy::rt::Ref<NatPy::builtins::str>, e.g. mixed_value_type_str.py's
    // UserToken), whose non-trivial copy constructor (refcount bump) makes
    // the *type* non-trivially-copyable while still being exactly the flat,
    // no-vtable, no-own-refcount value-type shape the docs intend --
    // `!is_polymorphic_v` (no vtable) is the one guarantee that holds
    // unconditionally and is asserted always.
    // A class *template* can't be named bare in a static_assert (`Pair`,
    // with no `<T>`, isn't a type) -- these structural guarantees hold at
    // every concrete instantiation just the same, but checking that would
    // need a concrete instantiation to check *against*, which no single
    // point in this header has (generics.md doesn't specify one -- deferred
    // entirely to the C++ compiler at each instantiation site, same as
    // every other generic-body correctness question, §3).
    if (!is_generic) {
        if (natpy::sema::value_type_is_standard_layout(
                ci, {}, [&ctx](const TypeId& id) { return find_class_interface(id, ctx); })) {
            out << "static_assert(std::is_standard_layout_v<" << ci.name
                << ">, \"value_type must remain standard layout\");\n";
        }
        out << "static_assert(!std::is_polymorphic_v<" << ci.name
            << ">, \"value_type must not contain virtual functions\");\n\n";
    }
}

// Python's own `repr()` of a string value, as source text (quotes included):
// single-quoted, switching to double quotes when the value contains a single
// quote but no double quote, exactly like CPython. Used to build an enum
// member's `__repr__` text (`<Color.RED: 'my_red'>`) at compile time. Control
// characters are not escaped -- an enum member value is a source literal, and
// no fixture declares one containing them.
std::string render_python_str_repr(const std::string& value) {
    bool has_single = value.find('\'') != std::string::npos;
    bool has_double = value.find('"') != std::string::npos;
    char quote = (has_single && !has_double) ? '"' : '\'';
    std::string out(1, quote);
    for (char c : value) {
        if (c == '\\' || c == quote) out += '\\';
        out += c;
    }
    out += quote;
    return out;
}

// An `enum.Enum`/`IntEnum`/`StrEnum` class (value-vs-reference.md §7): a flat
// value-category struct wrapping a nested `enum class Value : int64_t`
// discriminant, plus the synthetic `value`/`name` property getters, the
// comparison/hash dunders, the per-kind implicit conversion operator, and a
// nested `type` descriptor carrying one plain, non-static `const <Class>`
// field per declared enum member plus a `const Ref<dict<...>> __members__`
// field.
//
// Member constants and `__members__` are ordinary instance fields of the
// nested `type` singleton, initialized once in its own constructor
// (`emit_type_descriptor`'s `extra_ctor_init` splice); a member constant is a
// plain value, so it needs no `_Property<I, V, S>` descriptor.
// `Color.RED` itself is a static constant of the class, so reading one costs nothing; the descriptor's fields are what
// iterating a `type[E]` value reads.
//
// One deliberate deviation from the doc's worked C++ example, forced by C++
// rather than chosen:
//   - `__natpy_get_name()` returns `Ref<str>`, not the doc's
//     `std::string_view`: the checker types `.name` as an ordinary `str`
//     (checker.cpp's type_of_attribute), so returning the view would make
//     every `.name` read need a wrapping conversion at the use site, and
//     would let a `str`-typed slot bind a view. `value` for the all-str shape
//     already materializes a `str` the same way.
// An `IntEnum`/`StrEnum` emits no type at all: it erases to `int64_t`/`Ref<str>`
// (value-vs-reference.md §7), and every *member read* is inlined as that
// underlying literal at its use site (emit_source.cpp's enum_member_access).
// What cannot be inlined is a lookup keyed on a value only known at runtime --
// `.name`, `repr()`, the validity check a `MyInt(v)` construction needs, and
// the class-level `__members__` view. Those become free
// functions, emitted `inline` in the header so no .cpp-side machinery is
// involved and an importing module gets them for free.
//
// The enum's own name is available as a C++ identifier prefix precisely
// because no struct claims it.
void emit_erased_enum_helpers(std::ostringstream& out, const ClassInterface& ci, const AnnotationContext& ctx) {
    using natpy::sema::EnumKind;
    using natpy::sema::ResolvedEnumMember;
    (void)ctx;
    const std::string str_cls = "NatPy::builtins::str";
    const std::string str_t = "NatPy::rt::Ref<" + str_cls + ">";
    const bool is_int = ci.enum_kind == EnumKind::IntEnum;
    const std::string under = is_int ? "int64_t" : str_t;
    const std::string param = is_int ? "int64_t v" : "const " + str_t + "& v";
    const std::string pfx = cpp_safe_identifier(ci.name) + "__natpy_";

    // The literal each member carries, as the erased underlying value.
    auto member_literal = [&](const ResolvedEnumMember& em) {
        if (is_int) return render_int_literal(em.int_value.value_or(0));
        return render_shared_str_literal(em.str_value.value_or(""), str_cls);
    };

    // A chain, not a switch: the underlying value is an ordinary int/str, and
    // for a StrEnum it is not even a switchable type. Declaration order also
    // makes a CPython-style alias (two names, one value) resolve to the first
    // name, matching `Kind.B.name == 'A'`.
    for (int pass = 0; pass < 2; ++pass) {
        const char* what = pass == 0 ? "name" : "repr";
        out << "inline " << str_t << " " << pfx << what << "_of(" << param << ") {\n";
        for (const ResolvedEnumMember& em : ci.enum_members) {
            std::string value_repr = em.str_value.has_value() ? render_python_str_repr(*em.str_value)
                                                              : std::to_string(em.int_value.value_or(0));
            std::string text = pass == 0 ? em.name : "<" + ci.name + "." + em.name + ": " + value_repr + ">";
            out << "    if (v == " << member_literal(em) << ") return NatPy::rt::natpy_make_ref<" << str_cls << ">("
                << render_static_str_literal(text) << ");\n";
        }
        out << "    NatPy::rt::natpy_throw_not_a_member(v, \"" << ci.name << "\");\n";
        out << "}\n";
    }

    // `MyInt(v)`: CPython raises ValueError for a value no member carries, so
    // the checked conversion is the construction. A literal argument folds
    // away at the C++ level; anything else pays the chain once.
    out << "inline " << under << " " << pfx << "check(" << param << ") {\n";
    for (const ResolvedEnumMember& em : ci.enum_members) {
        out << "    if (v == " << member_literal(em) << ") return v;\n";
    }
    out << "    NatPy::rt::natpy_throw_not_a_member(v, \"" << ci.name << "\");\n";
    out << "}\n";

    // `__members__`, built fresh per call -- it is cold, and a namespace-scope handle
    // would need the GC live before static initialization runs.
    std::string dict_t = "NatPy::rt::Ref<NatPy::builtins::dict<" + str_t + ", " + under + ">>";
    out << "inline " << dict_t << " " << pfx << "members() {\n";
    out << "    return NatPy::rt::natpy_display<NatPy::builtins::dict<" << str_t << ", " << under << ">>({";
    for (size_t i = 0; i < ci.enum_members.size(); ++i) {
        if (i != 0) out << ", ";
        out << "{NatPy::rt::natpy_make_ref<" << str_cls << ">(" << render_static_str_literal(ci.enum_members[i].name)
            << "), " << member_literal(ci.enum_members[i]) << "}";
    }
    out << "});\n}\n\n";
}

void emit_enum_struct(std::ostringstream& out, const ClassInterface& ci, const AnnotationContext& ctx,
                      const TypedModule& typed, std::ostringstream* cpp_out) {
    using natpy::sema::EnumKind;
    using natpy::sema::EnumValueShape;
    using natpy::sema::ResolvedEnumMember;
    const std::string& current_module = ctx.own_interface.dotted_name;
    const std::string str_cls = "NatPy::builtins::str";
    const std::string str_t = "NatPy::rt::Ref<" + str_cls + ">";
    // Every enum's `Value` enumerators are plain ints; only the all-int
    // shapes carry the *declared* Python values as explicit initializers. For
    // an all-str/mixed enum the discriminant is purely internal (the real
    // values come out of `__natpy_get_value()`), so implicit 0,1,2,... is
    // both correct and what the doc specifies.
    bool int_valued = ci.enum_value_shape == EnumValueShape::AllInt;

    // Enums are never generic and never subclassable (validate.cpp rejects
    // both), so no template header and an unconditional `final`.
    out << "class " << ci.name << " final {\n";
    out << "public:\n";
    out << "    using natpy_type_self = " << ci.name << ";\n";
    out << nti_id_decl("    ", nti_type_id_expr(ci, current_module));
    out << "public:\n";
    for (const std::string& raw : ci.emit_cpp) out << marked_glue(raw) << "\n";
    out << "    enum class Value : int64_t {\n";
    for (size_t i = 0; i < ci.enum_members.size(); ++i) {
        const ResolvedEnumMember& em = ci.enum_members[i];
        out << "        " << cpp_safe_identifier(em.name);
        if (int_valued) out << " = " << render_int_literal(*em.int_value);
        out << (i + 1 == ci.enum_members.size() ? "\n" : ",\n");
    }
    out << "    };\n\n";
    // The tag the `IsAnyEnum` concept keys on (object.h), which constrains the implicit type parameter
    // a bare `Enum` parameter annotation desugars to. A `static constexpr` member affects neither
    // standard layout nor polymorphism, so the static_asserts at the tail of this function hold.
    out << "    static constexpr NatPy::rt::EnumTag __natpy_enum_tag = NatPy::rt::EnumTag::Plain;\n\n";
    out << "    constexpr " << ci.name << "(Value value) : _value(value) {}\n";

    // Empty-state constructor (runtime/include/natpy_rt/detail/late_init.h):
    // a *field* of this enum type, in some other class, may be late-
    // initialized when its owner's `__init__` assigns it from a statement
    // the member-initializer list can't hoist (classes-inheritance.md §4a).
    // Unlike a `@value_type` struct's member-wise-empty LateInit ctor, an
    // enum has no per-field emptiness to recurse into -- it picks its first
    // declared member as the arbitrary-but-deterministic empty discriminant,
    // same spirit as a primitive field's `T{}` zero. A zero-member enum
    // (legal but uninstantiable) has no member to pick and needs no ctor:
    // nothing can ever construct one to place in a field to begin with.
    if (!ci.enum_members.empty()) {
        out << "    explicit " << ci.name << "(NatPy::rt::LateInit) : _value(Value::"
            << cpp_safe_identifier(ci.enum_members[0].name) << ") {}\n";
    }

    // Construction from a member's own string value (`Color("my_red")`) --
    // only meaningful for the all-str shapes, where every declared value is a
    // distinct string literal. The int shapes get their own checked lookup
    // (`Color(2)`, below); the mixed shape has no single value type to accept.
    if (!int_valued && ci.enum_value_shape == EnumValueShape::AllStr && !ci.enum_members.empty()) {
        out << "    explicit " << ci.name << "(" << str_t
            << " value) : _value(Value::" << cpp_safe_identifier(ci.enum_members[0].name) << ") {\n";
        for (size_t i = 0; i < ci.enum_members.size(); ++i) {
            const ResolvedEnumMember& em = ci.enum_members[i];
            // Comparison operand only (`value == ...`) -- a bare
            // `StaticStr` (implicitly convertible to `std::string_view`,
            // string.h) needs no `str`/`StringStorage` allocation here.
            out << "        " << (i == 0 ? "if" : "} else if") << " (value == "
                << render_static_str_literal(em.str_value.value_or("")) << ") {\n";
            out << "            _value = Value::" << cpp_safe_identifier(em.name) << ";\n";
        }
        out << "        } else {\n";
        out << "            NatPy::rt::natpy_throw_not_a_member(value, \"" << ci.name << "\");\n";
        out << "        }\n";
        out << "    }\n";
    }

    // Construction from a member's own int value (`Color(2)`): CPython looks the value up among the members and
    // raises ValueError for one no member carries -- a checked lookup, not a cast.
    if (int_valued) {
        out << "    explicit " << ci.name << "(int64_t value) : _value(Value::"
            << cpp_safe_identifier(ci.enum_members[0].name) << ") {\n";
        out << "        switch (value) {\n";
        for (const ResolvedEnumMember& em : ci.enum_members) {
            out << "            case INT64_C(" << *em.int_value << "): _value = Value::" << cpp_safe_identifier(em.name)
                << "; return;\n";
        }
        out << "            default: break;\n";
        out << "        }\n";
        out << "        NatPy::rt::natpy_throw_not_a_member(value, \"" << ci.name << "\");\n";
        out << "    }\n";
    }

    // `value` (value-vs-reference.md §7's three special cases): the all-int
    // shapes return the discriminant directly (it already holds the declared
    // int), the all-str shapes switch to a fresh `str`, and the mixed shape
    // erases each member's own literal into `object` -- an int through
    // `natpy_box()` (memory-model.md), a str by plain upcast since a `str` is
    // already an object and boxing it again would produce a
    // `Boxed<Ref<str>>` no `cast` could see through.
    if (int_valued) {
        out << "    constexpr int64_t __natpy_get_value() const { return static_cast<int64_t>(_value); }\n";
    } else {
        bool mixed = ci.enum_value_shape == EnumValueShape::Mixed;
        std::string ret = mixed ? "NatPy::rt::Ref<NatPy::rt::object>" : str_t;
        out << "    " << ret << " __natpy_get_value() const {\n";
        out << "        switch (_value) {\n";
        for (const ResolvedEnumMember& em : ci.enum_members) {
            out << "            case Value::" << cpp_safe_identifier(em.name) << ": return ";
            if (em.str_value.has_value()) {
                out << "NatPy::rt::natpy_make_ref<" << str_cls << ">("
                    << render_static_str_literal(*em.str_value) << ")";
            } else {
                out << "NatPy::rt::natpy_box<int64_t>(" << render_int_literal(em.int_value.value_or(0)) << ")";
            }
            out << ";\n";
        }
        out << "        }\n";
        out << "        NatPy::rt::natpy_throw_value_error(\"invalid " << ci.name
            << " discriminant\");\n";
        out << "    }\n";
    }

    out << "    " << str_t << " __natpy_get_name() const {\n";
    out << "        switch (_value) {\n";
    for (const ResolvedEnumMember& em : ci.enum_members) {
        out << "            case Value::" << cpp_safe_identifier(em.name) << ": return NatPy::rt::natpy_make_ref<"
            << str_cls << ">(" << render_static_str_literal(em.name) << ");\n";
    }
    out << "        }\n";
    out << "        NatPy::rt::natpy_throw_value_error(\"invalid " << ci.name
        << " discriminant\");\n";
    out << "    }\n";

    // `__repr__`/`__str__`: CPython's own enum spellings, `<Class.NAME: <value repr>>`
    // and `Class.NAME`. Both are fully determined per member at
    // compile time, so each is a switch over precomputed literals. These are
    // not optional niceties: repr.h dispatches `print`/`str`/`repr` through
    // these dunders, and a `dict[str, <Enum>]` (every enum's own
    // `__members__()`) instantiates the container's `__repr__` regardless of
    // whether the program ever prints one.
    for (int pass = 0; pass < 2; ++pass) {
        const char* dunder = pass == 0 ? "__repr__" : "__str__";
        const bool declared = std::any_of(ci.methods.begin(), ci.methods.end(),
                                          [&](const ResolvedFunction& m) { return m.name == dunder; });
        if (declared) continue;
        out << "    " << str_t << " " << dunder << "() const {\n";
        out << "        switch (_value) {\n";
        for (const ResolvedEnumMember& em : ci.enum_members) {
            std::string value_repr = em.str_value.has_value() ? render_python_str_repr(*em.str_value)
                                                             : std::to_string(em.int_value.value_or(0));
            const std::string text = pass == 0 ? "<" + ci.name + "." + em.name + ": " + value_repr + ">" : ci.name + "." + em.name;
            out << "            case Value::" << cpp_safe_identifier(em.name) << ": return NatPy::rt::natpy_make_ref<"
                << str_cls << ">("
                << render_static_str_literal(text) << ");\n";
        }
        out << "        }\n";
        out << "        NatPy::rt::natpy_throw_value_error(\"invalid " << ci.name
            << " discriminant\");\n";
        out << "    }\n";
    }
    out << "    constexpr auto operator<=>(const " << ci.name << "& other) const = default;\n";
    // A Python `__hash__` returns a Python `int`, so this returns int64_t like
    // any other compiled dunder -- collections.h's PythonHasher does its own
    // static_cast<size_t> at the call site. Deliberately NOT constexpr:
    // std::hash<T>::operator() is not required to be constexpr by the
    // standard -- libstdc++/libc++ permit it as a quality-of-implementation
    // extension for integral/enum keys, but MSVC's STL does not, and marking
    // this constexpr made every enum type fail to compile under real MSVC
    // (C3615, "constexpr function cannot result in a constant expression").
    if (std::none_of(ci.methods.begin(), ci.methods.end(), [](const ResolvedFunction& m) { return m.name == "__hash__"; })) {
        out << "    int64_t __hash__() const { return static_cast<int64_t>(std::hash<Value>()(_value)); }\n";
    }

    // User-declared methods, declaration-only (bodies land in the .cpp) --
    // same shape as emit_value_struct's own loop. `ci.methods` holds only
    // genuinely declared methods: enum members are `Assign` nodes captured
    // into `enum_members` (frontend/outline.cpp), and `value`/`name`/
    // `__members__` are synthesized here, never resolved into methods.
    for (const ResolvedFunction& m : ci.methods) {
        out << render_kwonly_struct_decl(m.params, m.name, current_module, "    ", &ctx, m.type_params);
    }
    for (const ResolvedFunction& m : ci.methods) {
        const bool is_static_like = m.is_static || m.is_classmethod;
        if (!m.type_params.empty()) {
            defer_member_template(out, typed, ci, m, ctx, is_static_like ? "static " : "");
            continue;
        }
        const std::string kw_struct_type = has_keyword_only_params(m.params) ? kwonly_struct_name(m.name) : "";
        out << "    " << ctx.export_api << (is_static_like ? "static " : "") << render_return_type(m, current_module, &ctx)
            << " " << cpp_method_name(m.name, /*is_value_type=*/true) << "("
            << render_params(m.params, current_module, /*with_defaults=*/true, &ctx, kw_struct_type) << ")";
        if (!is_static_like) out << " const";
        if (emits_noexcept(m)) out << " noexcept";
        out << ";\n";
        // Two members, as the runtime compares the elements of a container.
        if (m.name == "__eq__" && m.params.at(0).type.id.name != ci.name) {
            out << "    bool operator==(const " << ci.name << "& other) const { return operator==(NatPy::rt::natpy_convert_elem<"
                << cpp_storage_type(m.params[0].type, current_module, &ctx) << ">(other)); }\n";
        }
    }

    // Member constants and `__members__` are plain, non-static fields of the
    // nested `type` singleton (this function's own header comment) --
    // `extra_decls` is the bare declaration for each (spliced before the class
    // closes), `extra_ctor_init` is the matching constructor-initializer-list
    // entry (spliced before the constructor's `{}`). Declaration
    // order matters: RED/GREEN/... must precede `__members__`, since C++
    // constructs non-static members in declaration order and `__members__`'s
    // own initializer references its sibling members by unqualified name
    // (implicit `this->RED`), which requires them already constructed.
    std::string members_dict = qualified_generic_class_name("dict", ctx) + "<" + str_t + ", " + ci.name + ">";
    std::ostringstream extra_decls;
    std::ostringstream extra_ctor_init;
    for (const ResolvedEnumMember& em : ci.enum_members) {
        extra_decls << "        const " << ci.name << " " << cpp_safe_identifier(em.name) << ";\n";
        extra_ctor_init << ",\n            " << cpp_safe_identifier(em.name) << "(" << ci.name
                         << "(Value::" << cpp_safe_identifier(em.name) << "))";
    }
    extra_decls << "        const NatPy::rt::Ref<" << members_dict << "> __members__;\n";
    extra_ctor_init << ",\n            __members__(NatPy::rt::natpy_display<" << members_dict << ">({";
    for (size_t i = 0; i < ci.enum_members.size(); ++i) {
        if (i != 0) extra_ctor_init << ", ";
        extra_ctor_init << "{NatPy::rt::natpy_make_ref<" << str_cls << ">("
                         << render_static_str_literal(ci.enum_members[i].name) << "), "
                         << cpp_safe_identifier(ci.enum_members[i].name) << "}";
    }
    extra_ctor_init << "}))";

    // Split declaration/definition (emit_type_descriptor's `out_of_line`
    // mode): the nested `type` singleton holds non-static fields of `Color`
    // itself (`const Color RED;`), which requires `Color` complete at the
    // point of declaration -- impossible while `type` is still nested inside
    // Color's own (necessarily still-incomplete) body. `out` gets only a
    // forward declaration; the real definition is built into `out_of_line`
    // and spliced in below, after `Color`'s own closing `};`.
    std::ostringstream out_of_line;
    emit_type_descriptor(out, ci, ctx, current_module, /*is_value_type=*/true, "NatPy::rt::EnumType", extra_decls.str(),
                          extra_ctor_init.str(), &out_of_line, cpp_out);  // an enum is never generic

    // `Color.RED` is a constant of the class, defined once the class is complete.
    std::string constants;
    for (const ResolvedEnumMember& em : ci.enum_members) {
        const std::string member = cpp_safe_identifier(em.name);
        if (member == "Value") continue;  // render_enum_member
        out << "    static const " << ci.name << " " << member << ";\n";
        constants += "inline constexpr " + ci.name + " " + ci.name + "::" + member + "(Value::" + member + ");\n";
    }
    out << "\nprivate:\n    Value _value;\n";
    out << "};\n" << constants << "\n";
    out << out_of_line.str();
    out << "\n";
    out << "static_assert(std::is_standard_layout_v<" << ci.name
        << ">, \"enum value must remain standard layout\");\n";
    out << "static_assert(!std::is_polymorphic_v<" << ci.name
        << ">, \"enum value must not contain virtual functions\");\n\n";
}

// Emits the free glue operators for a reflected/mixed arithmetic or bitwise
// dunder pair (operators-dunders.md §3): a member `<name>` (its own literal
// dunder name -- cpp_method_name leaves these unrenamed, see its own comment)
// plus a namespace-scope `inline` operator that null-checks and dispatches.
// The member declaration itself is emitted by the caller's normal method
// loop; this only emits the free-function glue.
void emit_glue_pair(std::ostringstream& out, const ClassInterface& ci, const AnnotationContext& ctx,
                     const char* python_op, const char* python_rop, const char* op_symbol) {
    const std::string& current_module = ctx.own_interface.dotted_name;
    // One glue operator per declared signature: an `@overload`-declared dunder
    // (functions-and-calls.md §11) contributes one per overload.
    std::vector<const ResolvedFunction*> fwds;
    std::vector<const ResolvedFunction*> revs;
    for (const ResolvedFunction& m : ci.methods) {
        // One with type parameters of its own is called by name, with its type arguments (emit_dunder_call).
        // `__add__(self)` and `__add__(self, *, o)`, which no operator can call, have none; S5 rejects a comparison without
        // its operand.
        if (m.params.empty() || has_keyword_only_params(m.params) || !m.type_params.empty()) continue;
        if (m.name == python_op) fwds.push_back(&m);
        if (m.name == python_rop) revs.push_back(&m);
    }
    std::string type_params;  // `typename K, typename V`
    std::string generic_suffix;
    for (const ResolvedTypeParam& tp : ci.type_params) {
        type_params += (type_params.empty() ? "typename " : ", typename ") + tp.name;
        generic_suffix += (generic_suffix.empty() ? "<" : ", ") + tp.name;
    }
    if (!type_params.empty()) generic_suffix += ">";
    std::string self_type =
        "NatPy::rt::Ref<" + qualified_class_name(ci.id, current_module, &ctx) + generic_suffix + ">";
    // The other operand is a non-deduced context: the class's own type parameters come from the class's operand alone, so
    // an argument of a subclass of the declared operand type (`set | frozenset` against `__or__(other: _BaseSet[T])`)
    // converts instead of failing template argument deduction. An `A | None` operand gets an operator for the `Ref` of a
    // subclass too: C++ does not chain the two conversions from `Ref<Sub>` to `NullableRef<A>`.
    struct Operand {
        std::string prefix;  // of the operator's declaration
        std::string type;
        std::string opens, closes;  // around the operand where the member takes it
    };
    auto operand_forms = [&](const ResolvedFunction& m) {
        static const std::string kNullable = "NatPy::rt::NullableRef<";
        const std::string type = cpp_param_type(m.params[0].type, current_module, &ctx);
        std::vector<Operand> forms{
            {type_params.empty() ? "" : "template <" + type_params + ">\n", "std::type_identity_t<" + type + ">", "", ""}};
        if (type.starts_with(kNullable)) {
            const std::string handle = "NatPy::rt::Ref<" + type.substr(kNullable.size());
            forms.push_back({"template <" + type_params + (type_params.empty() ? "" : ", ") +
                                 "typename NatpyOperand>\n    requires std::is_convertible_v<NatPy::rt::Ref<NatpyOperand>, " + handle +
                                 ">\n",
                             "const NatPy::rt::Ref<NatpyOperand>&", handle + "(", ")"});
        }
        return forms;
    };
    for (const ResolvedFunction* fwd : fwds) {
        for (const Operand& other : operand_forms(*fwd)) {
            out << other.prefix << "inline " << render_return_type(*fwd, current_module, &ctx) << " operator" << op_symbol
                << "(const " << self_type << "& lhs, " << other.type << " rhs) {\n"
                << "    if (!lhs) NatPy::rt::natpy_throw_null_pointer_exception(\"binary op on None\");\n"
                << "    return lhs->"
                << (fwd->has_reflected_slot ? operator_entry_cpp_name(python_op) : cpp_method_name(python_op, false)) << "("
                << other.opens << "rhs" << other.closes << ");\n"
                << "}\n\n";
        }
    }
    // A reflected dunder whose operand is this same class (`set[T].__rand__(
    // self, other: set[T])`) would emit a second free operator with the
    // mirror-image signature, and `a & b` between two `Ref<set<T>>` then has
    // two equally-viable candidates -- an ambiguous-overload error at every
    // use site. Python never consults `__rand__` for a same-type pair
    // anyway: the left operand's forward `__and__` wins outright, so the
    // reflected operator is dropped whenever the forward one exists -- as is one
    // taking a base class, which the forward operator of the left operand's class
    // asks where it comes first (emit_reflected_slots). With no
    // forward dunder declared the reflected one is the only lowering there is.
    // A None operand needs no operator: its dunder is called by name (user_binop).
    for (const ResolvedFunction* rev : revs) {
        const std::vector<TypeId> mro =
            natpy::sema::class_mro(ci.id, [&](const TypeId& id) { return find_class_interface(id, ctx); });
        const bool takes_own_kind = std::any_of(mro.begin(), mro.end(), [&](const TypeId& id) {
            return rev->params[0].type.id.name == id.name && rev->params[0].type.id.module == id.module;
        });
        if (takes_own_kind && find_method_recursive(ci, python_op, ctx) != nullptr) continue;
        for (const Operand& other : operand_forms(*rev)) {
            out << other.prefix << "inline " << render_return_type(*rev, current_module, &ctx) << " operator" << op_symbol
                << "(" << other.type << " lhs, const " << self_type << "& rhs) {\n"
                << "    if (!rhs) NatPy::rt::natpy_throw_null_pointer_exception(\"binary op on None\");\n"
                << "    return rhs->" << cpp_method_name(python_rop, false) << "(" << other.opens << "lhs" << other.closes << ");\n"
                << "}\n\n";
        }
    }
}

// The fields the dataclass constructor of `ci`, its own or an inherited one, takes; none when it has no such constructor.
std::vector<ResolvedField> fields_taken_by(const ClassInterface& ci, const AnnotationContext& ctx) {
    const natpy::sema::Constructor constructor =
        natpy::sema::constructor_of(ci, [&](const TypeId& id) { return find_class_interface(id, ctx); });
    if (constructor.kind != natpy::sema::Constructor::Kind::Dataclass) return {};
    return collect_value_type_fields(*constructor.owner, ctx);
}

// How the fields a class body declares start, before any `__init__`: member initializers, and stores into the fields of a
// base that this class gives another starting value.
struct FieldStarts {
    std::vector<std::string> initializers;
    std::string stores;
};
// `assigned`: the fields that an inherited dataclass `__init__` assigns after that.
FieldStarts field_starts(const ClassInterface& ci, const AnnotationContext& ctx, const std::set<std::string>& assigned = {}) {
    FieldStarts starts;
    for (const ResolvedField& f : ci.fields) {
        if (assigned.count(f.name) != 0) continue;
        const std::string name = cpp_safe_identifier(f.name);
        const bool in_base = base_holds_field(ci, f.name, ctx);
        // A class-body value is where every instance starts (CPython: the class attribute an instance reads
        // until it assigns its own); `__init__` assigns over it. A `default_factory` has no class attribute.
        if (f.default_expr != nullptr && (!ci.dataclass.present || !f.default_cell.empty())) {
            const std::string value = render_field_initial_value(f, ctx);
            if (in_base) starts.stores += "this->" + name + " = " + value + "; ";
            else starts.initializers.push_back(name + "(" + value + ")");
        } else if (!in_base) {
            starts.initializers.push_back(name + "(" +
                                          render_empty_state(cpp_storage_type(f.type, ctx.own_interface.dotted_name, &ctx)) + ")");
        }
    }
    return starts;
}

// The base's initializer in a synthesized dataclass constructor (own or inherited), spelled as `suffix` completes it: its
// share of the parameters, for the one base with state (classes-inheritance.md §1a), which constructs its own ancestors.
// `call` is "" where it takes no fields.
struct BaseInit {
    std::string call;
    std::set<std::string> fields;
};
BaseInit dataclass_base_init(const ClassInterface& ci, const AnnotationContext& ctx, const std::string& suffix = "") {
    natpy::sema::ClassLookup lookup = [&](const TypeId& id) { return find_class_interface(id, ctx); };
    const std::optional<size_t> primary = natpy::sema::primary_base_index(ci, lookup);
    const ClassInterface* bci = primary.has_value() ? lookup(ci.bases[*primary].id) : nullptr;
    BaseInit out;
    if (bci == nullptr) return out;
    std::string args;
    for (const ResolvedField& f : fields_taken_by(*bci, ctx)) {
        args += (args.empty() ? "" : ", ") + base_ctor_arg(f, ci);
        out.fields.insert(f.name);
    }
    if (out.fields.empty()) return out;
    out.call = base_class_cpp_name(ci.bases[*primary], ctx.own_interface.dotted_name, ctx) + suffix + "(" + args + ")";
    return out;
}

// Whether some ancestor of `ci` has `dunder`, declared or dataclass-synthesized -- a
// synthesized one then overrides it.
bool ancestor_has_dunder(const ClassInterface& ci, const std::string& dunder, const AnnotationContext& ctx) {
    const ClassInterface* cur = ci.bases.empty() ? nullptr : find_class_interface(ci.bases[0].id, ctx);
    while (cur != nullptr) {
        // A field-less dataclass is an interface, which gets none (emit_ref_dataclass_dunders).
        if (has_own_method(*cur, dunder) ||
            (!cur->is_interface && natpy::sema::dataclass_synthesizes_dunder(*cur, dunder))) {
            return true;
        }
        cur = cur->bases.empty() ? nullptr : find_class_interface(cur->bases[0].id, ctx);
    }
    return false;
}

// The parameter type of the nearest ancestor's own `dunder`, so a synthesized override of it
// really overrides (`Ref<object>` when no ancestor declares one).
std::string dataclass_dunder_param_type(const ClassInterface& ci, const std::string& dunder,
                                        const AnnotationContext& ctx) {
    const std::string& current_module = ctx.own_interface.dotted_name;
    const ClassInterface* cur = ci.bases.empty() ? nullptr : find_class_interface(ci.bases[0].id, ctx);
    while (cur != nullptr) {
        for (const ResolvedFunction& m : cur->methods) {
            if (m.name == dunder) return param_signature_cpp_type(m.params[0], current_module, &ctx);
        }
        cur = cur->bases.empty() ? nullptr : find_class_interface(cur->bases[0].id, ctx);
    }
    return "NatPy::rt::Ref<NatPy::rt::object>";
}

// A reference `@dataclass`'s synthesized `__eq__`/`__hash__`/ordering (classes-inheritance.md
// §5a), CPython's: `==` compares the `compare=True` fields when `other`'s class is exactly this
// one (identity otherwise); `__hash__` follows dataclass_hash_action; `order=True` compares the
// field tuples and raises TypeError across classes. Virtual, with the same C++ signature as a
// user-authored dunder, so the runtime dispatchers (PythonEquator/PythonHasher/PythonLess and
// the `Ref<T>` comparison operators, dunder_concepts.h) find them, and a subclass's override
// wins through a base-typed handle.
void emit_ref_dataclass_dunders(std::ostringstream& out, const ClassInterface& ci, const AnnotationContext& ctx) {
    if (!ci.dataclass.present || ci.is_interface) return;
    std::vector<std::string> compared;
    std::vector<std::string> hashed;
    for (const ResolvedField& f : collect_value_type_fields(ci, ctx)) {
        if (f.compare) compared.push_back(cpp_safe_identifier(f.name));
        if (natpy::sema::dataclass_field_hashed(f)) hashed.push_back(cpp_safe_identifier(f.name));
    }
    auto joined = [](const std::vector<std::string>& names, const std::string& prefix) {
        std::string text;
        for (size_t i = 0; i < names.size(); ++i) text += (i == 0 ? "" : ", ") + prefix + names[i];
        return text;
    };
    if (ci.dataclass.repr && !has_own_method(ci, "__repr__")) {
        out << "    virtual NatPy::rt::Ref<NatPy::builtins::str> __repr__()"
            << (ancestor_has_dunder(ci, "__repr__", ctx) ? " override" : "") << " { return "
            << dataclass_repr_call(collect_value_type_fields(ci, ctx), ctx) << "; }\n";
    }
    if (ci.dataclass.eq && !has_own_method(ci, "__eq__")) {
        out << "    virtual bool operator==(" << dataclass_dunder_param_type(ci, "__eq__", ctx) << " other)"
            << (ancestor_has_dunder(ci, "__eq__", ctx) ? " override" : "") << " {\n"
            << "        if (static_cast<NatPy::rt::object*>(this) == static_cast<NatPy::rt::object*>(other.get())) "
               "return true;\n"
            << "        auto* peer = NatPy::rt::natpy_dataclass_peer(this, other.get());\n"
            << "        return peer != nullptr";
        for (const std::string& name : compared) {
            out << " && NatPy::rt::natpy_dataclass_field_eq(this->" << name << ", peer->" << name << ")";
        }
        out << ";\n    }\n";
    }
    switch (natpy::sema::dataclass_hash_action(ci)) {
        case natpy::sema::DataclassHashAction::Synthesize:
            out << "    virtual int64_t __hash__()" << (ancestor_has_dunder(ci, "__hash__", ctx) ? " override" : "")
                << " { return NatPy::rt::natpy_dataclass_hash(" << joined(hashed, "this->") << "); }\n";
            break;
        case natpy::sema::DataclassHashAction::Unhashable:
            out << "    virtual int64_t __hash__()" << (ancestor_has_dunder(ci, "__hash__", ctx) ? " override" : "")
                << " { NatPy::rt::natpy_throw_type_error(\"unhashable type: '" << ci.name << "'\"); }\n";
            break;
        case natpy::sema::DataclassHashAction::Inherit:
            break;
    }
    if (!ci.dataclass.order) return;
    struct OrderDunder {
        const char* name;
        const char* op;
        const char* kind;
    };
    for (const OrderDunder& d : {OrderDunder{"__lt__", "<", "Lt"}, OrderDunder{"__le__", "<=", "Le"},
                                  OrderDunder{"__gt__", ">", "Gt"}, OrderDunder{"__ge__", ">=", "Ge"}}) {
        out << "    virtual bool operator" << d.op << "(" << dataclass_dunder_param_type(ci, d.name, ctx) << " other)"
            << (ancestor_has_dunder(ci, d.name, ctx) ? " override" : "") << " {\n"
            << "        auto* peer = NatPy::rt::natpy_dataclass_peer(this, other.get());\n"
            << "        if (peer == nullptr) NatPy::rt::natpy_throw_unordered(\"" << d.op
            << "\", this, other.get());\n"
            << "        return NatPy::rt::natpy_dataclass_order(NatPy::rt::NatpyOrderOp::" << d.kind << ", std::tie("
            << joined(compared, "this->") << "), std::tie(" << joined(compared, "peer->") << "));\n    }\n";
    }
}

void emit_ref_class(std::ostringstream& out, const ClassInterface& ci, const AnnotationContext& ctx,
                     const TypedModule& typed, std::ostringstream* cpp_out) {
    const std::string& current_module = ctx.own_interface.dotted_name;
    bool is_generic = !ci.type_params.empty();
    // A reference class's forward declaration (below) already carries its
    // default template argument, if any -- this definition must not repeat
    // it (C++ only allows one), but the `requires` clause must be repeated
    // identically.
    out << render_class_template_params(ci, ctx, current_module, /*include_defaults=*/false);
    out << "class " << ci.name << (ci.is_final ? " final" : "") << " : ";
    std::vector<std::string> parts;
    // classes-inheritance.md §1a: the one stateful base is the primary base, inherited non-virtually; every
    // stateless base (interfaces, field-less mixins) is `virtual`, so a diamond such as `Sequence[T]`'s two paths
    // to `Iterable[T]` keeps one subobject.
    natpy::sema::ClassLookup lookup = [&](const TypeId& id) { return find_class_interface(id, ctx); };
    for (const ResolvedBase& b : ci.bases) {
        parts.push_back(std::string(natpy::sema::base_is_stateful(b, lookup) ? "public " : "virtual public ") +
                         base_class_cpp_name(b, current_module, ctx));
    }
    std::string family;
    if (is_generic && is_exception_derived_class(ci, ctx)) {
        family = exception_family_cpp_type(ci.id);
        parts.push_back("virtual public " + family);
    }
    if (parts.empty()) {
        out << "virtual public NatPy::rt::object";
    } else {
        for (size_t i = 0; i < parts.size(); ++i) {
            if (i != 0) out << ", ";
            out << parts[i];
        }
    }
    out << " {\npublic:\n";
    {
        std::vector<std::string> nti_bases;
        for (const ResolvedBase& b : ci.bases) nti_bases.push_back(base_class_cpp_name(b, current_module, ctx));
        if (!family.empty()) nti_bases.push_back(family);
        if (!natpy::sema::class_descriptor_is_erased(ci, lookup) &&
            natpy::sema::classes_named_as_type(ci, current_module).count(ci.name) != 0) {
            out << "    class type_npy7;\n";
        }
        // Declared again below a class that has it: it is inherited, and ambiguous from two bases.
        const std::string below = redefined_below_mask(ci, lookup);
        const std::vector<TypeId> mro = natpy::sema::class_mro(ci.id, lookup);
        const bool inherited = std::any_of(mro.begin(), mro.end(), [&](const TypeId& id) {
            const ClassInterface* c = lookup(id);
            return c != nullptr && c->id != ci.id && redefined_below_mask(*c, lookup) != "0";
        });
        // An ordering of two objects asks the classes that have one (natpy_dynamic_order); a generic's might not compile.
        const bool orders = ci.type_params.empty() && std::any_of(mro.begin(), mro.end(), [&](const TypeId& id) {
            const ClassInterface* c = lookup(id);
            return c != nullptr && c->type_params.empty() &&
                   ((!c->is_interface && natpy::sema::dataclass_synthesizes_dunder(*c, "__lt__")) ||
                    std::any_of(c->methods.begin(), c->methods.end(), [](const ResolvedFunction& m) {
                        return m.name == "__lt__" || m.name == "__le__" || m.name == "__gt__" || m.name == "__ge__";
                    }));
        });
        if (orders) out << "    static constexpr bool natpy_orders = true;\n";
        if (below != "0" || inherited) out << "    static constexpr unsigned natpy_redefined_below = " << below << ";\n";
        out << nti_members("    ", ci.name, nti_type_id_expr(ci, current_module),
                           natpy::sema::class_is_stateful(ci, lookup), nti_bases, ci.name,
                           // Every class but a Protocol or a C++-abstract one: "interface" is a shape heuristic,
                           // not "abstract", so an interface-shaped class may still be instantiated
                           // (runtime-type-info.md §3).
                           /*instantiable=*/!ci.is_protocol && needs_most_derived_overrides(ci, ctx), &ci, current_module, "",
                           ctx.export_api, is_generic ? nullptr : cpp_out, ci.name);
    }

    // Class-body-level `__emit_cpp__("raw C++ text")` (docs/04-compiler-
    // internals/cpp-glue.md): zero or more, concatenated verbatim in source
    // order, spliced immediately after the opening `public:` label and
    // before any NatPy-declared field. This is what lets a stdlib class
    // (e.g. `list[T]`) declare a raw storage field under its own access
    // specifier (typically `protected:`) and a raw constructor
    // (`std::initializer_list<T>`, ...) without the compiler needing to
    // understand either -- the payload's own trailing access-specifier
    // label (if any) carries forward into the NatPy-generated fields/
    // methods that follow, so a block ending in `public:` keeps everything
    // after it public, matching this class's own default.
    for (const std::string& raw : ci.emit_cpp) out << marked_glue(raw) << "\n";

    for (const ResolvedField& f : ci.fields) {
        if (base_holds_field(ci, f.name, ctx)) continue;
        out << "    " << cpp_storage_type(f.type, current_module, &ctx) << " " << cpp_safe_identifier(f.name) << ";\n";
    }
    for (const ResolvedField& f : ci.class_constants) out << render_class_constant_decl(f, current_module, ctx);
    emit_dataclass_default_helpers(out, ci, ctx, cpp_out);
    if (ci.is_protocol) {
        // A property of a Protocol, read from whatever satisfies it: a property or a plain attribute (generics.md §3).
        for (const natpy::sema::PropertyInfo& p : ci.properties) {
            const std::string getter = "x->__natpy_get_" + p.name + "()";
            out << "    template <typename NatpyMember>\n    static auto natpy_read_" << p.name << "(const NatpyMember& x) {\n"
                << "        if constexpr (requires { " << getter << "; }) return " << getter << ";\n"
                << "        else return x->" << cpp_safe_identifier(p.name) << ";\n    }\n";
        }
    }

    // Keyword-only-parameter bundle structs (see emit_value_struct's
    // matching block for the fuller rationale) -- declared before any
    // method/constructor that uses one as a parameter type, `__init__`
    // included (emit_constructor, emit_source.cpp, unpacks its own bundle
    // right after the opening brace instead of hoisting kwonly-derived
    // field inits into the member-initializer list). An abstract method
    // declares its struct too, since its pure-virtual slot takes the bundle
    // that every override and every call through the base reference uses;
    // an override aliases the overridden method's struct instead of
    // declaring its own (inherited_kwonly_struct_alias). A generic
    // class's/method's own type parameters are handled by
    // render_kwonly_struct_decl itself.
    for (const ResolvedFunction& m : ci.methods) {
        std::string alias = inherited_kwonly_struct_alias(ci, m, current_module, ctx);
        out << (alias.empty()
                    ? render_kwonly_struct_decl(m.params, m.name, current_module, "    ", &ctx, m.type_params, is_generic)
                    : alias);
    }

    // The trivial constructor every compiled reference class gets
    // (classes-inheritance.md §4a): mechanical setup only -- bases default-
    // construct, every field reaches its storage type's empty state
    // (late_init.h) -- with the translated Python `__init__` body living in
    // the separate, non-virtual `__init__` method below. Emitted for every
    // class, not only one that declares `__init__`: a derived class's own
    // trivial constructor default-constructs every virtual ancestor, which
    // is what removes the need to forward constructor arguments up an
    // inheritance chain at all.
    //
    // A class that inherits a builtin exception's constructor takes the
    // Python-level arguments there instead (exceptions.md §5), and its `Foo()`
    // delegates to that constructor.
    //
    // Skipped when the class's synthesized dataclass constructor is
    // itself callable with no arguments (every field defaulted): a second
    // zero-argument constructor would make `Base()` ambiguous, and that
    // constructor already produces the class's Python-level empty state.
    const ResolvedFunction* own_init = nullptr;
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == "__init__") own_init = &m;
    }
    bool has_zero_arg_dataclass_ctor = false;
    const ClassInterface* const dataclass_owner = inherited_dataclass_ctor_owner(ci, ctx);
    // `@dataclass(init=False)` leaves an inherited `__init__` in place.
    const bool own_dataclass_ctor = ci.dataclass.present && dataclass_owner == nullptr &&
                                    natpy::sema::constructor_of(ci, lookup).kind != natpy::sema::Constructor::Kind::Init;
    if (own_init == nullptr) {
        const ClassInterface* ctor_owner = own_dataclass_ctor ? &ci : dataclass_owner;
        if (ctor_owner != nullptr && !dataclass_init_is_method(ci, ctx)) {
            has_zero_arg_dataclass_ctor = true;
            for (const ResolvedParam& q : natpy::sema::dataclass_init_params(collect_value_type_fields(*ctor_owner, ctx), ci.id)) {
                if (!q.has_default) has_zero_arg_dataclass_ctor = false;
            }
        }
    }
    if (!has_zero_arg_dataclass_ctor) {
        std::vector<std::string> trivial_parts;
        std::string ctor_params;
        if (exception_ctor_is_builtin(ci, ctx)) {
            std::optional<size_t> primary = natpy::sema::primary_base_index(ci, lookup);
            ctor_params = "NatPy::rt::NatpyExceptionArgs args";
            trivial_parts.push_back("NatPy::rt::object()");
            trivial_parts.push_back(base_class_cpp_name(ci.bases[*primary], current_module, ctx) +
                                    "(std::move(args))");
        }
        const FieldStarts starts = field_starts(ci, ctx);
        trivial_parts.insert(trivial_parts.end(), starts.initializers.begin(), starts.initializers.end());
        const std::string explicit_ctor = ctor_params.empty() ? "" : "explicit ";
        std::string init_list;
        for (size_t i = 0; i < trivial_parts.size(); ++i) init_list += (i == 0 ? " : " : ", ") + trivial_parts[i];
        const std::string body = starts.stores.empty() ? " {}\n" : " { " + starts.stores + "}\n";
        if (!is_generic && ctx.header_deps->out_of_line.count(ci.name) != 0) {
            // A field is a `Ref` of an imported class this header only forward-declares (header_deps.h): building and
            // destroying that `Ref` needs the class complete, so the constructor and the destructor are defined in
            // the module's .cpp, which includes the class's header.
            out << "    " << explicit_ctor << ctx.export_api << ci.name << "(" << ctor_params << ");\n";
            out << "    " << ctx.export_api << "~" << ci.name << "();\n";
            *cpp_out << ci.name << "::" << ci.name << "(" << ctor_params << ")" << init_list << body;
            *cpp_out << ci.name << "::~" << ci.name << "() = default;\n";
        } else {
            out << "    " << explicit_ctor << ci.name << "(" << ctor_params << ")" << init_list << body;
        }
        if (!ctor_params.empty()) {
            out << "    " << ci.name << "() : " << ci.name << "(NatPy::rt::NatpyExceptionArgs{}) {}\n";
        }
    }

    const ResolvedFunction* init = own_init;
    if (init != nullptr && (is_generic || !init->type_params.empty())) {
        // An overloaded (or union-parameter) `__init__` is one expanded method per signature, each with its own body key.
        for (const ResolvedFunction& m : ci.methods) {
            if (m.name == "__init__") defer_member_template(out, typed, ci, m, ctx, "");
        }
    } else if (init != nullptr) {
        // `__init__` is a plain, NON-VIRTUAL method (classes-inheritance.md
        // §4a). The call site always knows the concrete class it is
        // instantiating, so virtual dispatch would only add vtable traffic;
        // non-virtual also matches Python, where `Base.__init__(self, ...)`
        // names one specific implementation rather than dispatching.
        // The keyword-only bundle is the same one every other method gets;
        // as a method, `__init__`'s unpack prologue runs before any of its
        // own body, so nothing about the bundle needs special handling here.
        // An overloaded (or union-parameter) `__init__` arrives here already expanded into one method
        // per signature (with_overloads_expanded), each declared as its own C++ overload.
        for (const ResolvedFunction& m : ci.methods) {
            if (m.name != "__init__") continue;
            std::string kw_struct_type = has_keyword_only_params(m.params)
                                              ? kwonly_struct_usage_name(m.name, m.type_params, m.params)
                                              : "";
            out << "    " << (member_defined_in_header(ci, m) ? std::string("inline ") : ctx.export_api) << "void __init__("
                << render_params(m.params, current_module, true, &ctx, kw_struct_type) << ")"
                << (emits_noexcept(m) ? " noexcept" : "") << ";\n";
        }
    } else if (own_dataclass_ctor) {
        // A reference-type @dataclass with no explicit __init__: synthesize
        // one from the field list, same shape as the value-type ctor -- the
        // ancestors' own dataclass fields (inherited, CPython's field order)
        // go to their constructors, the class's own fields are initialized
        // here.
        std::vector<ResolvedField> all_fields = collect_value_type_fields(ci, ctx);
        const bool only_method = dataclass_init_is_method(ci, ctx);
        if (!only_method) {
            out << "    " << ci.name << "("
                << render_params(natpy::sema::dataclass_init_params(all_fields, ci.id), current_module, /*with_defaults=*/true, &ctx)
                << ")";
            const BaseInit base_init = dataclass_base_init(ci, ctx);
            std::vector<std::string> init_parts;
            if (!base_init.call.empty()) init_parts.push_back(base_init.call);
            std::string restarted;
            for (const ResolvedField& f : all_fields) {
                std::string fn = cpp_safe_identifier(f.name);
                if (!base_holds_field(ci, f.name, ctx)) {
                    init_parts.push_back(fn + "(" + ctor_param_read(f) + ")");
                } else if (base_init.fields.count(f.name) == 0) {
                    restarted += "this->" + fn + " = " + fn + "; ";
                }
            }
            for (size_t i = 0; i < init_parts.size(); ++i) out << (i == 0 ? " : " : ", ") << init_parts[i];
            out << (restarted.empty() ? " {}\n" : " { " + restarted + "}\n");
        }
        // The same field signature as a plain `__init__` method, so a subclass's `super().__init__(...)` has a
        // member to call; it initializes the ancestors' fields through the base's own `__init__`.
        out << "    void __init__("
            << render_params(natpy::sema::dataclass_init_params(all_fields, ci.id), current_module, /*with_defaults=*/true, &ctx)
            << ") {\n";
        if (only_method) {
            // Every field here, the ancestors' too: their own `__init__` would call `__post_init__` as well.
            emit_dataclass_init_stores(out, all_fields, ci, ctx);
        } else {
            const BaseInit base_init = dataclass_base_init(ci, ctx, "::__init__");
            if (!base_init.call.empty()) out << "        " << base_init.call << ";\n";
            for (const ResolvedField& f : all_fields) {
                const bool own = std::any_of(ci.fields.begin(), ci.fields.end(), [&](const ResolvedField& o) { return o.name == f.name; });
                if (!own && base_init.fields.count(f.name) != 0) continue;
                out << "        this->" << cpp_safe_identifier(f.name) << " = " << ctor_param_read(f) << ";\n";
            }
        }
        out << "    }\n";
    } else if (dataclass_owner != nullptr && !dataclass_init_is_method(ci, ctx)) {
        // No own `__init__`, and the nearest ancestor that constructs this
        // class is a dataclass: it inherits that dataclass's synthesized
        // `__init__`, so construct every dataclass ancestor from the same
        // field list.
        std::vector<ResolvedField> all_fields = collect_value_type_fields(*dataclass_owner, ctx);
        const std::vector<TypeId> owner_args = base_instantiation(ci, *dataclass_owner, ctx)->args;
        for (ResolvedField& f : all_fields) f.type = substitute_type_params(f.type, dataclass_owner->type_params, owner_args, ctx);
        out << "    " << ci.name << "("
            << render_params(natpy::sema::dataclass_init_params(all_fields, ci.id), current_module, /*with_defaults=*/true, &ctx)
            << ")";
        const std::string base_init = dataclass_base_init(ci, ctx).call;
        // The other fields start as this class's body says.
        std::set<std::string> assigned;
        for (const ResolvedField& f : all_fields) assigned.insert(f.name);
        const FieldStarts starts = field_starts(ci, ctx, assigned);
        std::string init_list = base_init;
        for (const std::string& part : starts.initializers) init_list += (init_list.empty() ? "" : ", ") + part;
        out << (init_list.empty() ? "" : " : " + init_list) << (starts.stores.empty() ? " {}\n" : " { " + starts.stores + "}\n");
    }
    // A class with no `__init__` of its own and no dataclass ancestor needs
    // no constructor declaration at all: `__init__` is an ordinary method,
    // so `natpy_make_init<Derived>(args)` finds the nearest ancestor's by ordinary
    // C++ name lookup -- the same class the Python semantics name.

    // dunder-methods.md §1: `__del__` is an ordinary virtual method (emitted with the other methods below). The topmost
    // class of a `__del__` hierarchy adds the one once-only guard and the `natpy_finalize` hook that runs the
    // most-derived `__del__` automatically -- SGCL calls it before clearing the object's fields, the refcounted backend
    // from `release()` before any destructor starts -- so every `__del__` body sees the fully-formed dynamic type.
    bool has_own_del = false;
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == "__del__") has_own_del = true;
    }
    const std::vector<TypeId> finalized = finalized_bases(ci, ctx);
    if (has_own_del && !ci.is_interface && finalized.empty()) {
        out << "    bool natpy_del_done_ = this->natpy_arm_finalizer();\n";
        out << "    virtual void natpy_finalize() noexcept {\n";
        out << "        if (natpy_del_done_) return;\n";
        out << "        natpy_del_done_ = true;\n";
        out << "        try { this->__del__(); } catch (...) { NatPy::rt::natpy_report_unraisable(this); }\n";
        out << "    }\n";
    } else if (finalized.size() > 1) {  // each has a guard of its own; the object is finalized once
        out << "    void natpy_finalize() noexcept override { "
            << bare_reference_inner_type(ResolvedType{finalized[0]}, current_module, &ctx) << "::natpy_finalize(); }\n";
    }

    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == "__init__") continue;
        std::string cpp_name = cpp_method_name(m.name, /*is_value_type=*/false);
        if (natpy::sema::is_dispatched_generic(ci, m, lookup)) {
            if (!m.is_abstract) defer_member_template(out, typed, ci, m, ctx, "");
            if (!m.is_abstract || m.dispatches) emit_generic_dispatch(out, ci, m, ctx, cpp_out);
            continue;
        }
        // C++ has no virtual template, and nothing calls a Protocol's method through the Protocol.
        if (ci.is_protocol && m.is_abstract && !m.type_params.empty()) continue;
        emit_reflected_slots(out, ci, m, current_module, ctx, cpp_out);
        const CovariantSlot covariant = covariant_slot(ci, m, ctx, current_module);
        const size_t first_default = first_unshared_default(covariant, m);
        const std::string slot_name = covariant_cpp_name(cpp_name, covariant.depth);
        auto emit_forwarders = [&] {
            for (const InheritedSlot& slot : covariant.forwards) {
                emit_slot_forwarder(out, ci, m, slot, slot_name, slot_return_type(ci, m, current_module, ctx), current_module,
                                    ctx, cpp_out);
            }
        };
        if ((m.is_static || m.is_classmethod) && !m.is_overload && m.type_params.empty()) {
            std::vector<TypeId> own_args;
            for (const ResolvedTypeParam& tp : ci.type_params) own_args.push_back(TypeId{"", tp.name, {}, true});
            std::vector<InheritedSlot> slots;
            collect_static_slots(ci, m.name, {}, {}, ctx, current_module, slots);
            if (m.has_static_slot) {
                slots.push_back(slot_of(ci, static_slot_signature(m), own_args, ctx, current_module));
                slots.back().cpp_name = static_slot_cpp_name(ci, m);
            }
            for (const InheritedSlot& slot : slots) {
                emit_slot_forwarder(out, ci, m, slot, cpp_name, render_return_type(m, current_module, &ctx), current_module, ctx,
                                    cpp_out, /*opens=*/slot.owner == &ci);
            }
        }
        if (m.is_abstract && (m.is_static || m.is_classmethod)) {
            // C++ has no abstract static function; a class that leaves it abstract has no instance.
            std::string kw_struct_type = has_keyword_only_params(m.params)
                                              ? kwonly_struct_usage_name(m.name, m.type_params, m.params, is_generic)
                                              : "";
            out << "    static " << render_return_type(m, current_module, &ctx) << " " << cpp_name << "("
                << render_params(m.params, current_module, true, &ctx, kw_struct_type) << ") {"
                << (m.returns_none ? std::string()
                                   : " NatPy::rt::natpy_raise(NatPy::rt::natpy_make_ref<NatPy::builtins::NotImplementedError>("
                                     "NatPy::rt::natpy_exception_args()));")
                << " }\n";
            continue;
        }
        if (m.is_abstract) {
            std::string kw_struct_type = has_keyword_only_params(m.params)
                                              ? kwonly_struct_usage_name(m.name, m.type_params, m.params, is_generic)
                                              : "";
            out << "    virtual " << render_return_type(m, current_module, &ctx) << " " << slot_name << "("
                << render_params(m.params, current_module, true, &ctx, kw_struct_type, first_default) << ")"
                << (emits_noexcept(m) ? " noexcept" : "") << " = 0;\n";
            // Its body, which only a subclass's `super()` runs, is defined after the class like any member of a template.
            if (is_generic && !m.is_stub) {
                std::ostringstream declared_above;
                defer_member_template(declared_above, typed, ci, m, ctx, "");
            }
            emit_forwarders();
            continue;
        }
        // @classmethod merges with @staticmethod into a native `static`
        // member (modules.md §4: cls is already stripped by S4, so from
        // here on a classmethod is indistinguishable from a staticmethod).
        bool is_static_like = m.is_static || m.is_classmethod;
        bool method_is_generic = !m.type_params.empty();
        if (is_generic || method_is_generic) {
            // A template's methods can't be declared here and defined
            // out-of-line in the .cpp (generics.md §4) -- the full in-class
            // definition is spliced in instead. `render_generic_definition` ->
            // `emit_method` renames a generator-shaped method's own body to
            // `generator_override_cpp_name` when it hides a base method
            // (emit_source.cpp), matching the non-generic path below; this
            // path also follows up with the covariant `Iterator[T]` adapter
            // under the original name below, so a class template like
            // `dict[K, V]` implementing `Mapping[K, V]`'s
            // `keys()`/`items()`/`values()` via `yield` gets a real
            // implementation of the pure-virtual base slot rather than an
            // "abstract class" compile error. A method with its own type
            // params (`method_is_generic`) can never be virtual in the first
            // place (C++ constraint), so it can never hide/adapt a base
            // virtual either -- the adapter only applies when the genericity
            // is the *class's*.
            bool generic_overrides = !method_is_generic && !is_static_like &&
                                      (covariant.overrides || (covariant.depth == 0 && overrides_base_method(ci, m, ctx, current_module))) &&
                                      !generator_hides_base_method(ci, m, ctx);
            // A `@final` method that overrides nothing is no virtual slot either, so a class template instantiates it
            // only where it is called (generics.md §2a).
            std::vector<ResolvedTypeParam> base_tps;
            std::vector<TypeId> base_args;
            const bool final_root = natpy::sema::is_private_method(m) ||
                                    (m.is_final && find_base_method_substituted(ci, m.name, ctx, base_tps, base_args) == nullptr);
            // A member function template cannot be virtual (C++ constraint), and a final
            // class adds no vtable slot of its own.
            std::string member_prefix =
                is_static_like ? "static " : (method_is_generic || ci.is_final || final_root ? "" : "virtual ");
            defer_member_template(out, typed, ci, m, ctx, member_prefix, generic_overrides);
            if (!method_is_generic && generator_hides_base_method(ci, m, ctx)) {
                emit_generator_adapter(out, ci, m, slot_name, generator_override_cpp_name(cpp_name), current_module, ctx,
                                       covariant.depth == 0 || covariant.overrides);
            }
            emit_forwarders();
            continue;
        }
        std::string kw_struct_type = has_keyword_only_params(m.params) ? kwonly_struct_name(m.name) : "";
        const bool overrides =
            covariant.overrides || (covariant.depth == 0 && overrides_base_method(ci, m, ctx, current_module));
        // A generator-shaped method can't actually override a same-named
        // base virtual (NatPy::rt::GeneratorImpl<T> is never a covariant return of
        // whatever the base declares -- see generator_hides_base_method's
        // doc comment); its own coroutine body is always emitted under a
        // distinct, non-virtual C++ name instead of colliding with the
        // inherited vtable slot.
        bool hides_via_generator = generator_hides_base_method(ci, m, ctx);
        cpp_name = hides_via_generator ? generator_override_cpp_name(cpp_name) : slot_name;
        // A final class adds no vtable slot of its own: a method matching a base virtual still overrides it.
        std::string method_prefix = is_static_like ? "static " : (hides_via_generator || ci.is_final || natpy::sema::is_private_method(m) ? "" : "virtual ");
        const std::string api = member_defined_in_header(ci, m) ? "inline " : ctx.export_api;
        out << "    " << api << method_prefix
            << render_return_type(m, current_module, &ctx) << " " << cpp_name << "("
            << render_params(m.params, current_module, true, &ctx, kw_struct_type, first_default) << ")";
        if (emits_noexcept(m)) out << " noexcept";
        if (overrides && !is_static_like && !hides_via_generator) out << " override";
        out << ";\n";
        // The body of a memoized method lives under this hidden, non-virtual name (emit_source.cpp's emit_lru_wrapper).
        if (m.is_lru_cached) {
            out << "    " << ctx.export_api << "static NatPy::rt::LruCacheHandle& " << cpp_name << "__natpy_lru_cache();\n";
            out << "    " << api << render_return_type(m, current_module, &ctx) << " " << cpp_name << "__natpy_lru_impl("
                << render_params(m.params, current_module, /*with_defaults=*/false, &ctx) << ")"
                << (emits_noexcept(m) ? " noexcept" : "") << ";\n";
        }
        if (hides_via_generator) {
            emit_generator_adapter(out, ci, m, slot_name, cpp_name, current_module, ctx,
                                   covariant.depth == 0 || covariant.overrides);
        }
        emit_forwarders();
    }

    emit_inherited_choices(out, ci, current_module, ctx, cpp_out);
    emit_ref_dataclass_dunders(out, ci, ctx);

    emit_type_descriptor(out, ci, ctx, current_module, /*is_value_type=*/false, "NatPy::rt::type", "",
                         "", /*out_of_line=*/nullptr, ci.type_params.empty() ? cpp_out : nullptr);

    out << "};\n\n";

    // `str` hand-writes its own friend `operator+` for str+str directly in
    // its __emit_cpp__ block (checker.cpp special-cases str+str Add ahead of
    // the generic dunder lookup, so codegen emits raw `lhs + rhs` relying on
    // that friend, not a method-dispatching glue operator) -- emitting the
    // __add__/__radd__ glue pair too would collide with it. Every other
    // operator (e.g. __mul__/__rmul__ for `str * int` repetition) has no
    // such hand-written overload, so only __add__/__radd__ are skipped for
    // str, not the whole glue-pair block.
    bool is_str_class = ci.id.module == "builtins" && ci.id.name == "str";
    if (!is_str_class) emit_glue_pair(out, ci, ctx, "__add__", "__radd__", "+");
    emit_glue_pair(out, ci, ctx, "__sub__", "__rsub__", "-");
    emit_glue_pair(out, ci, ctx, "__mul__", "__rmul__", "*");
    emit_glue_pair(out, ci, ctx, "__and__", "__rand__", "&");
    emit_glue_pair(out, ci, ctx, "__or__", "__ror__", "|");
    emit_glue_pair(out, ci, ctx, "__xor__", "__rxor__", "^");
    emit_glue_pair(out, ci, ctx, "__lshift__", "__rlshift__", "<<");
    emit_glue_pair(out, ci, ctx, "__rshift__", "__rrshift__", ">>");
}

namespace {

// True iff `m` (declared on `declaring_ci`) is a real virtual-dispatch target a synthesized
// variance view (below) should forward: never `__init__`/`__del__` (two-phase construction, not
// part of the Python-visible virtual surface), never static/classmethod (no `this` to convert
// through), never a method with its own type parameters (a member function template can't be
// virtual in C++, so it can never reach the base class's vtable slot in the first place -- it's
// reached, if at all, through an ordinary forwarded virtual method further down the same call,
// which is safe since the view has no fields of its own). A `@property` getter/setter/deleter is
// an ordinary method here too -- each is already renamed to its own unique `__natpy_get_<name>`/
// `__natpy_set_<name>`/`__natpy_del_<name>` C++ identifier at the outline stage (frontend/
// outline.cpp), so it needs no special property-vs-method casing at all: forwarding it exactly
// like any other method is what makes `view->prop` / `view->prop = v` see through to `__inner`.
// A keyword-only or `*args` parameter is forwarded too (emit_variance_view rebuilds the F-side
// kwonly struct / var-tuple below); only `**kwargs` has no view-forwarding shape (its per-item
// conversion would need a dict-keyed rebuild this compiler doesn't generate for a view). A
// generator-shaped method is forwardable only through its own real, Ref-returning
// adapter override (emit_generator_adapter) -- the raw coroutine slot (`NatPy::rt::
// GeneratorImpl<T>`) has no view-adapter form. A `@final` method, or one with its own bracketed
// type parameters, is never forwarded either -- natpy::sema::is_virtual_for_variance (variance.h)
// is the single shared predicate: neither shape is a real C++ vtable slot a view could override
// in the first place (a final method is never reached through any override; a member function template can never be
// virtual at all), so it
// is simply inherited from `G<T...>` -- the view's own base, the target instantiation -- exactly
// like any other non-overridden base member. Kept in lockstep with variance.cpp's own
// view_ineligibility_reason, which runs the same residual-unforwardable checks (`**kwargs`, a
// non-adapter generator, plus is_virtual_for_variance itself) so a shape this function rejects is
// never silently dropped -- it makes the whole class view-ineligible instead, with the offending
// member named.
bool view_forwardable_method(const ClassInterface& declaring_ci, const ResolvedFunction& m,
                             const AnnotationContext& ctx) {
    if (m.name == "__init__" || m.name == "__del__") return false;
    if (m.is_static || m.is_classmethod) return false;
    if (!natpy::sema::is_virtual_for_variance(m)) return false;
    if (m.is_generator) return generator_hides_base_method(declaring_ci, m, ctx);
    return true;
}

// Walks `base_ci`'s own methods, then recurses into its bases -- substituting each hop's own
// formal type parameters into `g`'s type-parameter space, exactly like find_base_method_
// substituted/overrides_base_method above -- collecting one ResolvedFunction (params/return
// already expressed in `g`'s own type-parameter names) per distinct forwardable method name
// reachable from `g`: its full base-chain MRO's abstract + concrete virtual surface (generic-
// variance.md §6), mirroring the member set the checker's own variance-inference walk already
// considers. The first class level a name is found at wins (most-derived-from-`g`'s-own-
// perspective, matching find_method_recursive's own DFS order), so a subclass's own override --
// not an ancestor's now-shadowed signature -- is what a synthesized view forwards.
void collect_view_methods_impl(const ClassInterface& base_ci, const std::vector<ResolvedTypeParam>& base_tps,
                                const std::vector<TypeId>& args_in_g_space, const AnnotationContext& ctx,
                                std::map<std::string, ResolvedFunction>& out, std::set<std::string>& visited) {
    std::string key = base_ci.id.module + ":" + base_ci.id.name;
    if (!visited.insert(key).second) return;
    auto substitute_into = [&](const ResolvedFunction& m) {
        ResolvedFunction substituted = m;
        map_types(substituted, [&](const ResolvedType& t) { return substitute_type_params(t, base_tps, args_in_g_space, ctx); });
        return substituted;
    };
    for (size_t i = 0; i < base_ci.methods.size(); ++i) {
        const ResolvedFunction& m = base_ci.methods[i];
        // An `@overload`-declared method (unions.md / functions-and-calls.md §11) has NO real
        // signature of its own on `m` (its `params`/`return_type` are the union-typed
        // implementation's, an artifact of param-union-context resolution -- see
        // overrides_base_method's identical caveat above) -- each of `m.overloads`' own
        // arms is a distinct C++ virtual override the synthesized view must forward too, or
        // the view is left an abstract class with unimplemented pure-virtual arms.
        if (!m.overloads.empty()) {
            for (const ResolvedFunction& ov : m.overloads) {
                std::string ov_key = m.name + "#" + std::to_string(ov.overload_index);
                if (out.count(ov_key) != 0) continue;
                if (!view_forwardable_method(base_ci, ov, ctx)) continue;
                out[ov_key] = substitute_into(ov);
            }
            continue;
        }
        if (out.count(m.name) != 0) continue;
        if (!view_forwardable_method(base_ci, m, ctx)) continue;
        out[m.name] = substitute_into(m);
    }
    for (const ResolvedBase& b : base_ci.bases) {
        const ClassInterface* bci = find_class_interface(b.id, ctx);
        if (bci == nullptr) continue;
        std::vector<TypeId> next_args;
        for (const TypeId& a : b.id.args) next_args.push_back(natpy::sema::substitute_type_params(a, base_tps, args_in_g_space));
        collect_view_methods_impl(*bci, bci->type_params, next_args, ctx, out, visited);
    }
}

std::vector<ResolvedFunction> collect_view_methods(const ClassInterface& g, const AnnotationContext& ctx) {
    std::map<std::string, ResolvedFunction> out;
    std::set<std::string> visited;
    std::vector<TypeId> identity_args;
    for (const ResolvedTypeParam& tp : g.type_params) identity_args.push_back(TypeId{"", tp.name, {}, true});
    collect_view_methods_impl(g, g.type_params, identity_args, ctx, out, visited);
    std::vector<ResolvedFunction> result;
    result.reserve(out.size());
    for (auto& [name, fn] : out) {
        (void)name;
        result.push_back(fn);
    }
    return result;
}

}  // namespace

// Synthesizes `G__variance_view<F0,...,Fn,T0,...,Tn>` (generic-variance.md §6) right after `G`'s
// own definition, for every generic class the shared variance core (src/sema/variance.h's
// view_ineligibility_reason) accepts: no instance field anywhere in its own base chain, no
// opaque `@__cpp_include__` base, not `@final`, actually generic. This is the C#-`IEnumerable
// <out T>`-style mechanism that lets checker.cpp's maybe_mark_variance_conversion license ANY
// plan_conversion-sound covariant/contravariant instantiation coercion for `ci` with NO hand-
// written `<Name>CovariantView` adapter: NatPy::rt::natpy_variance_convert<TTo> (runtime/include/
// natpy_rt/detail/variance.h) finds this class through its own natpy_variance_traits<G<F...>>::
// wrap<T...> specialization (emitted below, next to `NatPy::rt`'s own primary template) and
// constructs it directly.
//
// The view derives `G<T0,...,Tn>` (the caller's own DECLARED target instantiation) and holds one
// non-owning handle to the real `G<F0,...,Fn>` object (the value's own ACTUAL instantiation) --
// a real C++ constructor, not `natpy_make_init`, since this is an internal RT-shaped class like
// `_Generator`, never a Python-authored one. Every forwardable method in `G`'s full base-chain
// MRO (collect_view_methods above) gets a real override: each parameter converts T-side -> F-
// side (contravariant position -- a caller holding the `G<T...>`-typed view passes a T-shaped
// argument, which the real `G<F...>`-shaped method underneath needs converted down to F) before
// the inner call, and the inner call's own F-shaped result converts F-side -> T-side (covariant
// position) before returning. Getting these two directions swapped is exactly the soundness bug
// variance analysis exists to prevent (generic-variance.md's audit finding #9) -- a contravariant
// slot's own `plan_conversion` licenses the reversed pair for exactly this reason, and this
// function's own per-parameter/per-return convert calls realize that reversal uniformly for
// every slot, whatever its own declared variance, since each is simply "the type this exact
// parameter/return position resolves to under the T-side substitution" vs. "...under the F-side
// substitution" -- the direction naturally falls out of which one is which, with no separate
// per-slot-variance branch needed here at all.
void emit_variance_view(std::ostringstream& out, const ClassInterface& ci, const AnnotationContext& ctx) {
    if (ci.type_params.empty()) return;  // nothing to vary
    ClassLookup lookup = [&ctx](const TypeId& id) -> const ClassInterface* { return find_class_interface(id, ctx); };
    if (natpy::sema::view_ineligibility_reason(ci, lookup).has_value()) return;

    const std::string& current_module = ctx.own_interface.dotted_name;
    size_t n = ci.type_params.size();
    std::vector<std::string> f_names, t_names;
    std::vector<TypeId> f_args, t_args;
    for (size_t i = 0; i < n; ++i) {
        f_names.push_back("__F" + std::to_string(i));
        t_names.push_back("__T" + std::to_string(i));
        f_args.push_back(TypeId{"", f_names[i], {}, true});
        t_args.push_back(TypeId{"", t_names[i], {}, true});
    }
    auto join = [](const std::vector<std::string>& names) {
        std::string s;
        for (size_t i = 0; i < names.size(); ++i) s += (i == 0 ? "" : ", ") + names[i];
        return s;
    };
    std::string view_name = ci.name + "__variance_view";

    std::vector<ResolvedFunction> methods = collect_view_methods(ci, ctx);

    out << "template <";
    for (size_t i = 0; i < n; ++i) out << (i == 0 ? "" : ", ") << "typename " << f_names[i];
    for (size_t i = 0; i < n; ++i) out << ", typename " << t_names[i];
    out << ">\n";
    out << "class " << view_name << " final : public " << ci.name << "<" << join(t_names) << "> {\n";
    out << "    NatPy::rt::Ref<" << ci.name << "<" << join(f_names) << ">> __inner;\n";
    out << "public:\n";
    {
        std::string base = ci.name + "<" + join(t_names) + ">";
        std::string id = "NatPy::rt::natpy_type_mix(NatPy::rt::natpy_type_hash(" +
                         render_string_literal(current_module + "." + view_name) + ")";
        for (const std::string& t : t_names) id += ", NatPy::rt::natpy_type_id_v<" + t + ">";
        for (const std::string& f : f_names) id += ", NatPy::rt::natpy_type_id_v<" + f + ">";
        id += ")";
        out << nti_members("    ", view_name, id, natpy::sema::class_is_stateful(ci, lookup), {base}, ci.name,
                           /*instantiable=*/true, nullptr, current_module,
                           "    static constexpr uint32_t natpy_type_flags = NatPy::rt::NATPY_TI_VIEW;\n");
    }
    out << "    explicit " << view_name << "(NatPy::rt::Ref<" << ci.name << "<" << join(f_names)
        << ">> inner) : __inner(std::move(inner)) {}\n";

    for (const ResolvedFunction& m : methods) {
        ResolvedFunction t_sig = m;
        map_types(t_sig, [&](const ResolvedType& t) { return substitute_type_params(t, ci.type_params, t_args, ctx); });
        ResolvedFunction f_sig = m;
        map_types(f_sig, [&](const ResolvedType& t) { return substitute_type_params(t, ci.type_params, f_args, ctx); });

        const std::string cpp_name =
            m.is_overload ? cpp_method_name(m.name, /*is_value_type=*/false)
                          : covariant_call_name(ci, m.name, cpp_method_name(m.name, /*is_value_type=*/false), ctx, current_module);
        // A keyword-only bundle struct is declared inside WHICHEVER class actually declares
        // this method (render_kwonly_struct_decl, above) -- possibly an ancestor of `ci`, not
        // `ci` itself. Naming it qualified through `ci<...>::` still resolves correctly even
        // then: C++ unqualified nested-name lookup inside a derived class's own scope searches
        // its base classes too, so `ci<T-or-F-args>::<name>__KwOnly` finds an inherited struct
        // exactly like it would find one `ci` declares directly -- no separate declaring-class
        // bookkeeping is needed here. A forwardable method never carries its own type
        // parameters (view_forwardable_method), so the struct is never bundle-disqualified
        // (kwonly_struct_bundle_disqualified only fires for a REQUIRED-vs-nested-generic shape
        // keyed off the method's own type params, which are always empty here).
        // `typename`-prefixed: `ci.name<F-or-T-args>::<name>__KwOnly` is a dependent qualified
        // name inside this template (`__F0`.../`__T0`... are the view's own template
        // parameters), required both as a parameter TYPE (render_params below) and as a
        // functional-style brace-init TYPE (the rebuilt F-side literal further down).
        std::string t_kw_struct = has_keyword_only_params(t_sig.params)
                                       ? ("typename " + ci.name + "<" + join(t_names) + ">::" + kwonly_struct_name(m.name))
                                       : "";
        std::string f_kw_struct = has_keyword_only_params(f_sig.params)
                                       ? ("typename " + ci.name + "<" + join(f_names) + ">::" + kwonly_struct_name(m.name))
                                       : "";

        // A generator method is forwarded through its adapter, which returns what the method declares.
        const std::string t_ret_type = m.is_generator ? cpp_storage_type(t_sig.return_type, current_module, &ctx)
                                                      : render_return_type(t_sig, current_module, &ctx);

        out << "    " << t_ret_type << " " << cpp_name << "("
            << render_params(t_sig.params, current_module, /*with_defaults=*/false, &ctx, t_kw_struct)
            << ")"
            << ((m.is_generator ? base_slot_emits_noexcept(ci, m, ctx) : emits_noexcept(m)) ? " noexcept" : "")
            << " override {\n";

        // Positional/`*args` arguments convert one at a time; keyword-only arguments are read
        // out of the T-side bundle (`__kw`, never individually declared as a C++ parameter once
        // bundled -- render_params' own kwonly_struct_type contract) and rebuilt into a fresh
        // F-side bundle, one field per keyword-only parameter, in the same declaration order.
        std::vector<std::string> call_arg_pieces;
        // One converted field per keyword-only parameter, in declaration order.
        std::vector<std::string> kw_field_pieces;
        for (size_t i = 0; i < m.params.size(); ++i) {
            const ResolvedParam& tp = t_sig.params[i];
            const ResolvedParam& fp = f_sig.params[i];
            if (tp.kind == natpy::frontend::ParamKind::KeywordOnly) {
                const std::string f_field_type = cpp_storage_type(fp.type, current_module, &ctx);
                const std::string field = kwonly_arg_name() + "." + cpp_safe_identifier(tp.name);
                const std::string converted = "NatPy::rt::natpy_variance_convert<" + f_field_type + ">(" +
                                              (tp.has_default ? "*" : "") + field + ")";
                const std::string keyword = "NatPy::rt::Keyword<" + f_field_type + ">";
                kw_field_pieces.push_back(
                    tp.has_default ? field + " ? " + keyword + "(" + converted + ") : " + keyword + "()" : converted);
                continue;
            }
            std::string t_param_name = cpp_safe_identifier(tp.name);
            if (tp.kind == natpy::frontend::ParamKind::VarArg) {
                // A `list` of an element type that varies would have made the class invariant (variance.h).
                call_arg_pieces.push_back(t_param_name);
                continue;
            }
            if (m.is_coroutine_body && !m.is_async_generator && i == 0) {
                call_arg_pieces.push_back("NatPy::rt::CoroStart::NowBorrowed");  // the view awaits it, and holds its object
                continue;
            }
            std::string f_param_type = cpp_storage_type(fp.type, current_module, &ctx);
            call_arg_pieces.push_back("NatPy::rt::natpy_variance_convert<" + f_param_type + ">(" + t_param_name + ")");
        }
        if (!f_kw_struct.empty()) {
            std::string kw_literal = f_kw_struct + "{";
            for (size_t i = 0; i < kw_field_pieces.size(); ++i) kw_literal += (i == 0 ? "" : ", ") + kw_field_pieces[i];
            call_arg_pieces.push_back(kw_literal + "}");
        }
        std::string call_args;
        for (size_t i = 0; i < call_arg_pieces.size(); ++i) call_args += (i == 0 ? "" : ", ") + call_arg_pieces[i];

        std::string inner_call = "__inner->" + cpp_name + "(" + call_args + ")";
        if (m.is_coroutine_body && m.is_async_generator) {
            out << "        return " << inner_call << ";\n";
        } else if (m.is_coroutine_body) {
            const std::string element = cpp_storage_type(*t_sig.element_type, current_module, &ctx);
            out << "        co_return NatPy::rt::natpy_variance_convert<" << element << ">(co_await " << inner_call << ");\n";
        } else if (m.is_async && !m.is_async_generator) {
            out << "        return NatPy::rt::natpy_make_ref<" << bare_reference_inner_type(t_sig.return_type, current_module, &ctx) << ">("
                << covariant_call_name(ci, kCoroPrefix + m.name, cpp_method_name(kCoroPrefix + m.name, /*is_value_type=*/false), ctx, current_module)
                << "(NatPy::rt::CoroStart::Later";
            for (const ResolvedParam& p : t_sig.params) {
                if (p.kind != natpy::frontend::ParamKind::KeywordOnly) out << ", std::move(" << cpp_safe_identifier(p.name) << ")";
            }
            out << (t_kw_struct.empty() ? "" : ", std::move(" + kwonly_arg_name() + ")") << "));\n";
        } else if (m.is_generator || !t_sig.returns_none) {
            out << "        return NatPy::rt::natpy_variance_convert<" << t_ret_type << ">(" << inner_call << ");\n";
        } else {
            out << "        " << inner_call << ";\n";
        }
        out << "    }\n";
    }

    out << "    NatPy::rt::object* __natpy_view_target__() override { return __inner->__natpy_view_target__(); }\n";
    // The view's own NatpyDynOps entries (type_info.h) forward every dynamic-dispatch dunder to `__inner`, so a view
    // is observably identical to the object it wraps for `==`, `hash()`, `repr()`, `str()`, and
    // `type(x)`/`x.__class__` (generic-variance.md §6 "Transparency"). `==`'s `other` is unwrapped too, since the
    // other side may itself be a view over the same underlying object.
    out << "    using natpy_own_dyn = " << view_name << ";\n";
    out << "    NatPy::rt::Ref<NatPy::rt::type> natpy_own_class() { return __inner->__class__(); }\n";
    out << "    std::string natpy_own_repr_utf8() { return __inner->natpy_dynamic_repr_utf8(); }\n";
    out << "    std::string natpy_own_str_utf8() { return __inner->natpy_dynamic_str_utf8(); }\n";
    out << "    std::string natpy_own_format_utf8(std::string_view spec) { return __inner->natpy_dynamic_format_utf8(spec); }\n";
    out << "    int natpy_own_eq(NatPy::rt::object* other) { return NatPy::rt::natpy_eq_answer_of(__inner.get(), other "
           "!= nullptr ? other->__natpy_view_target__() : other); }\n";
    out << "    size_t natpy_own_hash() { return __inner->natpy_dynamic_hash(); }\n";
    out << "    bool natpy_own_truthy() { return __inner->natpy_dynamic_truthy(); }\n";
    out << "    NatPy::rt::NatpyItems natpy_own_items(NatPy::rt::NatpyItemSink& sink) { return "
           "__inner->natpy_dynamic_items(sink); }\n";
    out << "};\n\n";

    // `natpy_variance_traits<G<F...>>::wrap<T...>` (runtime/include/natpy_rt/detail/variance.h's
    // own extension-point shape) lives in `NatPy::rt` -- the primary template's own namespace --
    // never `current_module`'s, so this briefly closes and reopens the module's own namespace
    // block around it, an ordinary and fully legal C++ technique (a partial specialization must
    // be declared in the same namespace as its primary template, or one enclosing it).
    out << namespace_close(current_module);
    out << "namespace NatPy { namespace rt {\n";
    out << "template <";
    for (size_t i = 0; i < n; ++i) out << (i == 0 ? "" : ", ") << "typename " << f_names[i];
    out << ">\n";
    std::string qualified_g = module_namespace(current_module) + "::" + ci.name;
    std::string qualified_view = module_namespace(current_module) + "::" + view_name;
    out << "struct natpy_variance_traits<" << qualified_g << "<" << join(f_names) << ">> {\n";
    out << "    static constexpr bool has_view = true;\n";
    // One `VarianceKind` per slot, in declaration order -- feeds
    // `NatPy::rt::all_slots_convertible_v` (runtime/include/natpy_rt/detail/
    // variance.h) below, the soundness guard that rejects a wrong-direction
    // or otherwise unrealizable `wrap<To...>` request at the template level
    // (generic-variance.md §6.3) instead of silently building a bogus view.
    out << "    static constexpr NatPy::rt::VarianceKind slots[] = {";
    for (size_t i = 0; i < n; ++i) {
        out << (i == 0 ? "" : ", ") << "NatPy::rt::VarianceKind::"
            << (ci.type_params[i].variance == natpy::sema::Variance::Covariant       ? "Covariant"
                : ci.type_params[i].variance == natpy::sema::Variance::Contravariant ? "Contravariant"
                : ci.type_params[i].variance == natpy::sema::Variance::Bivariant     ? "Bivariant"
                                                                                      : "Invariant");
    }
    out << "};\n";
    out << "    template <";
    for (size_t i = 0; i < n; ++i) out << (i == 0 ? "" : ", ") << "typename " << t_names[i];
    out << ">\n";
    out << "    requires NatPy::rt::all_slots_convertible_v<slots, std::tuple<" << join(f_names)
        << ">, std::tuple<" << join(t_names) << ">>\n";
    out << "    static Ref<" << qualified_g << "<" << join(t_names) << ">> wrap(const Ref<" << qualified_g << "<"
        << join(f_names) << ">>& inner) {\n";
    out << "        return natpy_make_ref<" << qualified_view << "<" << join(f_names) << ", " << join(t_names)
        << ">>(inner);\n";
    out << "    }\n";
    out << "};\n";
    out << "} }  // namespace NatPy::rt\n";
    out << namespace_open(current_module);
}

// Same-module value-type class names that `ci`'s own field storage or any of its
// methods' in-class default-argument declarations require to already be a complete
// type: a plain field of another value type embeds it directly (C++
// needs its size right there, not deferred), and a same-module value-type parameter
// default on a method declared inside the class body (whether the bare type or
// Optional[T], which renders as `std::optional<T> p = std::nullopt`) is only checked
// in the "complete-class context" immediately after *this* class's own closing brace
// (the ordinary C++ rule for member-function default arguments) -- so by the time
// that happens, T must already be complete, which means T's own struct must be fully
// emitted before this one even starts (classes are never interleaved mid-definition).
// A self-reference (T is `ci` itself) needs no edge: a self-embedding field is
// already impossible (infinite size) so never occurs, and a self-typed parameter
// default resolves fine on its own once this class's closing brace is reached, which
// is exactly where the complete-class context re-checks it.
// A fixed tuple stores its slots inline too (`std::tuple<V, V>` needs `V` complete), so every
// same-module class named among a tuple's arguments, at any depth, is a candidate as well; the
// caller keeps only the value types among them.
std::set<std::string> same_module_value_type_deps(const ClassInterface& ci, const std::string& current_module) {
    std::set<std::string> deps;
    std::function<void(const TypeId&)> tuple_slots = [&](const TypeId& id) {
        for (const TypeId& a : id.args) {
            if (a.module == current_module && a.name != ci.name) deps.insert(a.name);
            if (is_core_type(a, "tuple")) tuple_slots(a);
        }
    };
    auto consider = [&](const ResolvedType& t) {
        if (t.category == TypeCategory::Value && t.id.module == current_module && t.id.name != ci.name) {
            deps.insert(t.id.name);
        }
        if (is_core_type(t.id, "tuple")) tuple_slots(t.id);
    };
    for (const ResolvedField& f : ci.fields) consider(f.type);
    for (const ResolvedFunction& m : with_overloads_expanded(ci).methods) {
        for (const ResolvedParam& p : m.params) consider(p.type);
    }
    return deps;
}

// Topologically orders `iface.classes` so a same-module base is emitted (as
// a full definition) before any class deriving from it -- required for
// value-type struct embedding and for C++'s "base must be complete" rule in
// general. Cross-module bases don't need ordering here (already complete via
// #include). Falls back to declaration order on a cycle (shouldn't happen;
// modules.md §5 rejects those at S4) rather than looping forever.
// Topologically orders one already-filtered set of classes by same-module
// base-class dependency, appending into `result`/`emitted` (shared across
// both the value-type and reference-class passes in topo_order_classes, so a
// base lookup never cares which pass its base happens to fall in).
// `check_value_deps` additionally orders by same_module_value_type_deps above --
// only meaningful (and only ever passed true) for the value-type pass: a reference
// class's fields/defaults reach another same-module value type via a fully-emitted
// value pass that always runs first (see topo_order_classes below), and a
// reference-to-reference relationship never needs a same-module value-type-shaped
// completeness edge at all (NullableRef<T>/Ref<T> only need T forward-declared).
// Either pass orders a class after those whose `type[C]` it names. A value type that names a reference class's waits for
// the reference pass: `left_over`, when given, receives the classes this pass cannot place.
void topo_order_classes_into(std::vector<const ClassInterface*> pending, const std::string& current_module,
                              std::vector<const ClassInterface*>& result, std::set<std::string>& emitted,
                              bool check_value_deps, std::vector<const ClassInterface*>* left_over = nullptr) {
    // A dependency only orders classes of this same pass (a tuple's slot may name a reference class).
    std::set<std::string> pass_names;
    for (const ClassInterface* ci : pending) pass_names.insert(ci->name);
    while (!pending.empty()) {
        std::vector<const ClassInterface*> next_pending;
        for (const ClassInterface* ci : pending) {
            bool ready = true;
            for (const ResolvedBase& b : ci->bases) {
                if (b.id.module == current_module && emitted.count(b.id.name) == 0) {
                    ready = false;
                    break;
                }
            }
            if (ready) {
                for (const std::string& dep : natpy::sema::classes_named_as_type(*ci, current_module)) {
                    if (dep != ci->name && emitted.count(dep) == 0) ready = false;
                }
            }
            if (ready && check_value_deps) {
                for (const std::string& dep : same_module_value_type_deps(*ci, current_module)) {
                    if (emitted.count(dep) == 0 && pass_names.count(dep) != 0) {
                        ready = false;
                        break;
                    }
                }
            }
            if (ready) {
                result.push_back(ci);
                emitted.insert(ci->name);
            } else {
                next_pending.push_back(ci);
            }
        }
        if (next_pending.size() == pending.size()) {
            if (left_over != nullptr) {
                *left_over = std::move(next_pending);
                return;
            }
            // No progress (a cycle) -- flush the rest in original order.
            for (const ClassInterface* ci : next_pending) result.push_back(ci);
            break;
        }
        pending.swap(next_pending);
    }
}

// Every @value_type struct's full definition is emitted before any reference
// class's: a reference class method can use a same-module value type as a
// `T | None = None` parameter, which the header renders as
// `std::optional<T> p = std::nullopt` in the method's declaration (not just
// its out-of-line definition) -- and instantiating that default argument
// requires T to already be a complete type, which a forward declaration
// (emitted earlier, above) does not satisfy. Value types emitted first,
// reference classes second; each group keeps its own base-dependency order
// via topo_order_classes_into (a value type cannot inherit from a reference
// class or vice versa, so the two passes never need to interleave). The
// value-type pass also orders by same_module_value_type_deps (composition/
// default-argument completeness, not just inheritance) since `iface.classes`
// is a `std::map` keyed by name -- two unrelated (no base relationship)
// value types would otherwise emit in alphabetical order regardless of which
// one embeds/defaults-against the other, e.g. `KinematicModel` (embeds
// `Vec` as a plain field and defaults an `Optional[Vec]` method parameter to
// `None`) sorting before `Vec` purely because 'K' < 'V'.
std::vector<const ClassInterface*> topo_order_classes(const ResolvedInterface& iface) {
    std::vector<const ClassInterface*> result;
    std::set<std::string> emitted;
    std::vector<const ClassInterface*> value_pending, ref_pending, waiting;
    for (const auto& [name, ci] : iface.classes) {
        (void)name;
        (ci.is_value_type ? value_pending : ref_pending).push_back(&ci);
    }
    topo_order_classes_into(std::move(value_pending), iface.dotted_name, result, emitted, /*check_value_deps=*/true, &waiting);
    if (!waiting.empty()) {
        // The reference classes these value types need, then the value types, ahead of every other reference class.
        std::set<std::string> needed;
        std::vector<const ClassInterface*> todo = waiting;
        while (!todo.empty()) {
            const ClassInterface* ci = todo.back();
            todo.pop_back();
            std::set<std::string> deps = natpy::sema::classes_named_as_type(*ci, iface.dotted_name);
            for (const ResolvedBase& b : ci->bases) {
                if (b.id.module == iface.dotted_name) deps.insert(b.id.name);
            }
            for (const std::string& dep : deps) {
                if (needed.insert(dep).second) todo.push_back(&iface.classes.at(dep));
            }
        }
        std::vector<const ClassInterface*> first, rest;
        for (const ClassInterface* ci : ref_pending) (needed.count(ci->name) != 0 ? first : rest).push_back(ci);
        first.insert(first.end(), waiting.begin(), waiting.end());
        topo_order_classes_into(std::move(first), iface.dotted_name, result, emitted, /*check_value_deps=*/true);
        ref_pending = std::move(rest);
    }
    topo_order_classes_into(std::move(ref_pending), iface.dotted_name, result, emitted, /*check_value_deps=*/false);
    return result;
}

}  // namespace

namespace {

// Whether `t` names a class of `iface`'s own module that has no forward declaration ahead of the
// class definitions: a (non-erased) enum or a generic class -- or a class's nested descriptor
// (`type[C]` is `C::type_npy7`), which needs `C` complete.
bool type_mentions_undeclared_class(const natpy::sema::TypeId& t, const ResolvedInterface& iface) {
    if (is_builtins_module(t.module) && t.name == "type") {
        for (const natpy::sema::TypeId& a : t.args) {
            if (a.module == iface.dotted_name) return true;
        }
    }
    if (t.module == iface.dotted_name) {
        const ClassInterface& ci = iface.classes.at(t.name);
        if (!ci.type_params.empty()) return true;
        if (ci.enum_kind != natpy::sema::EnumKind::None && !natpy::sema::is_erased_enum_kind(ci.enum_kind)) return true;
    }
    for (const natpy::sema::TypeId& a : t.args) {
        if (type_mentions_undeclared_class(a, iface)) return true;
    }
    return false;
}

bool signature_mentions_undeclared_class(const ResolvedFunction& fn, const ResolvedInterface& iface) {
    if (!fn.returns_none && type_mentions_undeclared_class(fn.return_type.id, iface)) return true;
    for (const ResolvedParam& p : fn.params) {
        if (type_mentions_undeclared_class(p.type.id, iface)) return true;  // `*args: E` is a `list[E]`
    }
    return false;
}

}  // namespace

std::string emit_header(const ResolvedInterface& iface, const ModuleOutline& outline,
                         const std::map<std::string, ResolvedInterface>& all_interfaces, const TypedModule& typed,
                         bool emit_line_directives, std::string* out_cpp_definitions,
                         const std::string& library_name, bool forward_decl_imports) {
    std::ostringstream out;
    const std::string export_api = library_name.empty() ? std::string() : library_api_macro(library_name) + " ";
    // Collects the definitions this header hands off to the module's own `.cpp` (see emit_type_descriptor).
    std::ostringstream cpp_definitions;
    std::ostringstream* const cpp_out = &cpp_definitions;
    // Which imported modules the header may forward-declare (header_deps.h).
    HeaderDepsPlan deps_plan = plan_header_deps(iface, outline, typed, all_interfaces, forward_decl_imports);
    out << "// Generated by natpy. Do not edit by hand.\n";
    out << "#pragma once\n\n";
    // natpy_rt/natpy.h first, ahead of every standard header below: it
    // defines _CRT_DECLARE_NONSTDC_NAMES=0 before including anything else,
    // which must land before any standard header transitively drags in
    // MSVC's UCRT <ctype.h> (natpy.h's own comment has the full story --
    // otherwise `isascii` collides with builtins::str::isascii()).
    out << "#include \"natpy_rt/natpy.h\"\n";
    // Ahead of the imported modules' headers, each of which defines its own library's macro.
    if (!library_name.empty()) out << library_api_prologue(library_name);
    out << "#include <concepts>\n";
    out << "#include <cstdint>\n";
    out << "#include <functional>\n";
    out << "#include <optional>\n";
    out << "#include <stdexcept>\n";
    out << "#include <tuple>\n";
    out << "#include <type_traits>\n\n";

    // The imported modules' `#include`s and forward declarations (header_deps.h): which of them the header needs
    // complete is only known once the header text below exists, so a placeholder stands in until then.
    static const std::string kImportIncludesPlaceholder = "/*__natpy_import_includes__*/\n";
    out << kImportIncludesPlaceholder;

    // @__cpp_include__("header.h"[, undef_capture={...}][, cpp_only=True])
    // (docs/04-compiler-internals/cpp-glue.md): one #include per unique
    // header declared by any class in this module, in class-declaration
    // order (a class may stack several of these -- one per header). A
    // leading '<' selects the angle-bracket spelling (a system/runtime
    // header, e.g. "<natpy_rt/collections.h>" written as
    // "natpy_rt/collections.h" is quoted by default -- write the brackets
    // explicitly in the decorator string, e.g. "<vector>", to get
    // `#include <vector>`); anything else is emitted quoted.
    //
    // `cpp_only=True` headers are skipped here entirely -- they are
    // `#include`d only in this module's generated `.cpp` (emit_source.cpp),
    // never in this header, on the class author's promise that no
    // header-visible declaration (field/parameter type, base, generic
    // function body) names a symbol from that header.
    // Module-level `__cpp_include__(...)` statements come first, then each
    // class's decorators.
    std::vector<const natpy::frontend::CppIncludeSpec*> all_cpp_includes;
    for (const natpy::frontend::CppIncludeSpec& spec : outline.cpp_includes) all_cpp_includes.push_back(&spec);
    for (const natpy::frontend::ClassDecl& cls : outline.classes) {
        for (const natpy::frontend::CppIncludeSpec& spec : cls.cpp_includes) all_cpp_includes.push_back(&spec);
    }
    std::vector<const natpy::frontend::CppIncludeSpec*> ordered_cpp_includes;
    {
        std::vector<std::string> seen;
        for (const natpy::frontend::CppIncludeSpec* spec : all_cpp_includes) {
            if (spec->header.empty() || spec->cpp_only) continue;
            if (std::find(seen.begin(), seen.end(), spec->header) != seen.end()) continue;
            seen.push_back(spec->header);
            ordered_cpp_includes.push_back(spec);
            if (spec->header.front() == '<') {
                out << "#include " << spec->header << "\n";
            } else {
                out << "#include \"" << spec->header << "\"\n";
            }
        }
    }

    // Header emission must not introduce aliases into the global scope --
    // every cross-module reference is spelled through its fully-qualified
    // name here; the .cpp emitter may still add local aliases inside the
    // generated translation unit when needed.
    out << "\n";

    // `undef_capture` (cpp-glue.md): for each `{"SYMBOL": type}` entry
    // requested by any class's `@__cpp_include__` above, a tiny inline
    // accessor function reads the macro's *live* expansion -- not a
    // frozen constant, so a stateful macro like `errno` still re-reads
    // the real current value on every call, exactly as if the macro
    // itself were still visible. A `None` capture value skips the
    // accessor entirely (the symbol only needed to be gone, never read).
    // Deduplicated by symbol across the whole module -- two classes
    // requesting the same capture would otherwise redefine the same
    // accessor function.
    //
    // Every accessor is emitted into its own brief namespace block,
    // *before* any `#undef` -- it must be compiled while the macro is
    // still live, so `SYMBOL` inside its body still expands to the real
    // macro text; undefining first would leave a bare, undeclared
    // identifier there instead.
    //
    // The capture bracket is deliberately independent of where the header
    // itself is `#include`d: `#pragma push_macro`/`#undef`/`pop_macro` are
    // all well-defined on a macro that is not currently defined, and what
    // the bracket actually protects is *this header's own* declarations
    // against a macro some earlier header in the translation unit made
    // live. So a `cpp_only` spec still gets its bracket here -- that is
    // what lets `os`/`io`/`signal` keep `<fcntl.h>`/`<cstdio>`/`<csignal>`
    // out of every consumer's translation unit while their own module-level
    // `extern int64_t O_RDONLY;`-shaped declarations stay safe. Only the
    // accessor bodies below are gated on the include being present.
    std::vector<std::string> captured_symbols;
    for (const natpy::frontend::CppIncludeSpec* spec : all_cpp_includes) {
        for (const natpy::frontend::CppIncludeCapture& cap : spec->undef_capture) {
            if (std::find(captured_symbols.begin(), captured_symbols.end(), cap.symbol) != captured_symbols.end()) {
                continue;
            }
            captured_symbols.push_back(cap.symbol);
        }
    }

    if (!captured_symbols.empty()) {
        out << namespace_open(iface.dotted_name) << "\n";
        out << "// synthetic captures\n";
        for (const natpy::frontend::CppIncludeSpec* spec : ordered_cpp_includes) {
            for (const natpy::frontend::CppIncludeCapture& cap : spec->undef_capture) {
                if (!cap.cpp_type.has_value()) continue;
                std::string cpp_type = *cap.cpp_type == "int"     ? "int64_t"
                                        : *cap.cpp_type == "float" ? "double"
                                                                    : "bool";
                out << "inline " << cpp_type << " natpy_captured_" << cap.symbol << "() { return static_cast<"
                    << cpp_type << ">(" << cap.symbol << "); }\n";
            }
        }
        out << "\n";
        out << namespace_close(iface.dotted_name);
    }

    // Every symbol captured above is genuinely undefined for the rest of
    // this header's own declarations (so this module's own subsequent
    // code -- an `extern` variable, a field, a parameter -- can freely
    // reuse the bare name; this is the actual point of the feature:
    // `builtins.py`'s `OSError` once collided with a field literally
    // named `errno` before `undef_capture` existed). The `#pragma
    // push_macro`/`pop_macro` pair around it makes this fully reversible
    // -- required because a header, unlike a `.cpp`, can be `#include`d
    // from many different contexts (any module that imports this one),
    // so it must leave the preprocessor state exactly as it found it
    // once its own declarations are done: `pop_macro` right after this
    // header's closing namespace (below) restores every symbol before
    // control returns to whatever `#include`d this header.
    if (!captured_symbols.empty()) {
        out << "\n// protection begin\n";
        for (const std::string& sym : captured_symbols) {
            out << "#pragma push_macro(\"" << sym << "\")\n";
        }
        out << "\n";
        for (const std::string& sym : captured_symbols) {
            out << "#undef " << sym << "\n";
        }
        out << "\n";
    }

    out << namespace_open(iface.dotted_name);
    out << "\n";

    // Per-module initialization entry point (modules.md §6.4): guarantees
    // every module-level variable this module (transitively) depends on is
    // fully constructed before this module's own variables construct.
    // Defined in the matching .cpp (emit_source.cpp's render()); declared
    // here so any importer's own `__natpy_init_module__` body can call it
    // before touching this module's variables. Idempotent (a module-level
    // static guard inside the definition), so a diamond-shaped or repeated
    // import graph calls it any number of times safely. The guard is a plain
    // flag: every caller holds natpy_rt_import_lock() (modules.md §6.4).
    out << export_api << "void __natpy_init_module__();\n\n";

    // Built up front (rather than at its first previous use site, after the
    // forward-declare loops) since render_template_params's requires-clause
    // rendering now needs it too, to look up whether a bound resolves to a
    // real class/interface (find_class_interface) for the loop just below.
    AnnotationContext ctx{outline, iface, all_interfaces, {}, nullptr, nullptr, emit_line_directives};
    ctx.typed = &typed;
    ctx.export_api = export_api;
    std::ostringstream deferred_definitions;
    ctx.deferred_header_definitions = &deferred_definitions;
    ctx.header_deps = &deps_plan;

    // Forward-declare every reference/interface class up front so field
    // types (NatPy::rt::Ref<T>/NatPy::rt::NullableRef<T> only need a forward declaration) don't
    // care about declaration order; full bodies below still need topological
    // ordering for inheritance (a base must be a complete type).
    //
    // Two passes, not one: `iface.classes` is a std::map, so this loop runs
    // in alphabetical-by-name order, not source order -- a generic class's
    // `requires` clause can name a bound class that happens to sort later
    // (e.g. `Box`'s bound `Ordered`, tests/cases/generics_bounded.py) and a
    // class template's forward declaration must carry the exact same
    // `requires` clause as its definition (C++'s redeclaration-consistency
    // rule for constrained templates), so simply hoisting it here isn't
    // enough -- the bound name itself must already be at least
    // forward-declared at that point, or `NatPy::rt::Ref<Ordered>` inside the
    // `requires` clause is an undeclared identifier. Pass 1 forward-declares
    // every NON-generic reference class first (a plain `class X;`, no
    // template header, so declaration order among these doesn't matter to
    // each other); pass 2 forward-declares every generic reference class
    // (carrying its `requires` clause, if any) once every plain class name
    // -- including any bound target, the realistic case for a bound naming
    // an ordinary class/interface -- is already visible. (A bound naming
    // ANOTHER generic class is not handled by this two-pass split and stays
    // a known limitation, not exercised by any fixture.)
    for (const auto& [name, ci] : iface.classes) {
        (void)name;
        if (!ci.type_params.empty()) continue;
        // A non-generic @value_type struct gets a plain `struct X;` here too
        // (not just reference classes): sibling value types in one module
        // reference each other only through method return/parameter types,
        // never as by-value fields (those go through topo_order_classes for
        // completeness), so a forward declaration is sufficient and lets the
        // struct bodies below be emitted in `iface.classes`'s alphabetical
        // order regardless of cross-reference direction. An erased enum has no class.
        if (ci.is_value_type) {
            if (natpy::sema::is_erased_enum_kind(ci.enum_kind)) continue;
            out << (ci.enum_kind == natpy::sema::EnumKind::None ? "struct " : "class ") << ci.name << ";\n";
        } else {
            out << "class " << ci.name << ";\n";
        }
    }
    for (const auto& [name, ci] : iface.classes) {
        (void)name;
        if (ci.is_value_type || ci.type_params.empty()) continue;
        // This forward declaration is the FIRST declaration of a reference
        // class template -- carries the default template argument, if any
        // (emit_ref_class's own definition below must not repeat it).
        out << render_class_template_params(ci, ctx, iface.dotted_name, /*include_defaults=*/true) << "class "
            << ci.name << ";\n";
    }
    out << "\n";

    // Every plain free function whose signature only needs the declarations above, declared
    // (without defaults) ahead of the classes: a method's or constructor's parameter default
    // may call one (`extra: int = compute()`), and the class body comes first. An `@overload`-
    // declared function is excluded: `fn.params` here is the implementation signature, not any
    // one of its callable stubs (`fn.overloads`), so this single-signature declaration would be
    // wrong for it -- the real per-overload declarations below cover it instead.
    std::set<std::string> functions_declared_early;
    for (const auto& [name, fn] : iface.functions) {
        if (!fn.type_params.empty() || has_keyword_only_params(fn.params) || !fn.overloads.empty()) continue;
        if (signature_mentions_undeclared_class(fn, iface)) continue;
        functions_declared_early.insert(name);
        out << (function_defined_in_header(fn) ? std::string("inline ") : ctx.export_api)
            << render_return_type(fn, iface.dotted_name, &ctx) << " " << cpp_safe_identifier(fn.name)
            << "(" << render_params(fn.params, iface.dotted_name, false, &ctx) << ")"
            << (emits_noexcept(fn) ? " noexcept" : "") << ";\n";
    }
    out << "\n";

    // A generic free function is declared here too, ahead of the classes, when its first declaration can be
    // complete this early (no keyword-only bundle struct, no parameter default -- a function template's
    // defaults belong to its first declaration and may name later module state): a generic method's body is
    // a template definition inside its class, and two-phase lookup resolves the method's unqualified call to
    // a free template only against declarations visible there (tests/cases/generic_forward_calls.py).
    std::set<std::string> generic_functions_declared_early;
    for (const auto& [name, fn] : iface.functions) {
        if (fn.type_params.empty() || has_keyword_only_params(fn.params)) continue;
        if (signature_mentions_undeclared_class(fn, iface)) continue;
        if (std::any_of(fn.params.begin(), fn.params.end(), [](const ResolvedParam& p) { return p.has_default; })) {
            continue;
        }
        generic_functions_declared_early.insert(name);
        out << render_template_params(fn.type_params, ctx, iface.dotted_name, /*include_defaults=*/true, &fn.params)
            << render_return_type(fn, iface.dotted_name, &ctx) << " " << cpp_safe_identifier(fn.name) << "("
            << render_params(fn.params, iface.dotted_name, false, &ctx) << ")"
            << (emits_noexcept(fn) ? " noexcept" : "") << ";\n";
    }
    out << "\n";

    // `Final` constants with a compile-time-constant initializer are scalars with no class dependencies, so
    // they are declared ahead of the classes: a method's or constructor's parameter default may read one.
    std::set<std::string> constexpr_final_vars =
        constexpr_eligible_final_module_vars(outline, iface, &ctx.all_interfaces);
    // Constexpr-lowered `Final` constants themselves, in source order (a
    // later one's initializer may reference an earlier one by bare name --
    // constexpr_eligible_final_module_vars only ever admits that when the
    // referenced name is already in the set, i.e. already emitted here).
    // `inline` lets this header-defined constexpr be included by every
    // importer with no ODR violation (mirrors how a header-only generic
    // function body is handled just below), and needs no `.cpp` counterpart
    // at all -- unlike the lazy `extern`-reference vars below, a constexpr's
    // value is fully known at this declaration.
    for (const ConstexprFinalDecl& decl : constexpr_final_module_decls(outline, iface, &ctx.all_interfaces)) {
        const ResolvedType& type = iface.variables.at(decl.name);
        std::string t = cpp_storage_type(type, iface.dotted_name, &ctx);
        out << "inline constexpr " << t << " " << cpp_safe_identifier(decl.name) << " = " << decl.initializer << ";\n";
        // A tuple whose slots are all one type also gets its slots as a `std::array`, which a runtime-indexed
        // `T[i]` reads instead of the per-slot accessor table (tuple.md §4); never odr-used, it costs nothing
        // where nobody indexes. An importer spells it `<module>::<name>__natpy_arr`.
        if (std::optional<HomogeneousTupleShape> shape = constexpr_homogeneous_tuple_shape(type)) {
            out << "inline constexpr std::array<" << shape->element_text << ", " << shape->count << "> "
                << cpp_safe_identifier(decl.name) << "__natpy_arr = NatPy::rt::natpy_tuple_as_array<"
                << shape->element_text << ">(" << cpp_safe_identifier(decl.name) << ");\n";
        }
    }
    out << "\n";

    // The lazily-constructed module variables' reference declarations, ahead of the classes: a method's or
    // constructor's parameter default may name one (`result: object | None = _UNSPECIFIED`), and a class body
    // sees only what is already declared. A reference to a forward-declared class needs no complete type; the
    // storage buffer and the definition stay after the classes. A `type[C]` variable's type names a class's
    // nested descriptor, and a generic instantiation (`Box[C]`) may carry a `requires` clause the still-incomplete
    // `C` cannot satisfy, so both are left to the later declaration.
    const std::function<bool(const TypeId&)> names_user_class = [&](const TypeId& id) {
        return (!id.module.empty() && id.module != "builtins") || std::any_of(id.args.begin(), id.args.end(), names_user_class);
    };
    if (iface.dotted_name != "builtins") {
        for (const auto& [name, vtype] : iface.variables) {
            const bool of_own_class = std::any_of(vtype.id.args.begin(), vtype.id.args.end(), names_user_class);
            if (constexpr_final_vars.count(name) != 0 || of_own_class) continue;
            std::string t = cpp_storage_type(vtype, iface.dotted_name, &ctx);
            if (t.find("type_npy") != std::string::npos) continue;
            out << "extern " << ctx.export_api << t << "& " << cpp_safe_identifier(name) << ";\n";
        }
        out << "\n";
    }

    // `type` itself is provided by the runtime library (`NatPy::rt::type`,
    // object.h), already a complete type by the time any generated header's
    // own `#include "natpy_rt/natpy.h"` reaches this point, so no special
    // hoisting is needed for it anymore (unlike before it moved out of
    // natpy_stdlib/builtins.py). `builtins` itself still needs plain
    // source-declaration order rather than `topo_order_classes`'s
    // inheritance-only topological sort: several builtins classes with no
    // Python-level inheritance edge between them (e.g. `str`) are still
    // used as a template argument / member type by classes declared later
    // in the file, which only works if `str`'s own body precedes theirs --
    // exactly the order the module's source already provides.
    std::vector<const ClassInterface*> class_order;
    if (iface.dotted_name == "builtins") {
        for (const natpy::frontend::ClassDecl& cls : outline.classes) {
            class_order.push_back(&iface.classes.at(cls.name));
        }
    } else {
        class_order = topo_order_classes(iface);
    }
    for (const ClassInterface* ci : class_order) {
        // A method's default argument and a field's initial value read their cells, so the accessors precede
        // the class.
        for (const ResolvedFunction& m : ci->methods) emit_default_cell_decls(out, m, ctx);
        emit_class_attr_cell_decls(out, *ci, ctx, /*after_class=*/false);
        if (ci->enum_kind != natpy::sema::EnumKind::None) {
            // An enum is a value type too (interface.cpp's resolve_class), so
            // this must precede the generic value-struct branch.
            if (natpy::sema::is_erased_enum_kind(ci->enum_kind)) {
                emit_erased_enum_helpers(out, *ci, ctx);
            } else {
                emit_enum_struct(out, with_overloads_expanded(*ci), ctx, typed, cpp_out);
            }
        } else if (ci->is_value_type) {
            emit_value_struct(out, with_overloads_expanded(*ci), ctx, typed, cpp_out);
        } else {
            emit_ref_class(out, with_overloads_expanded(*ci), ctx, typed, cpp_out);
            emit_variance_view(out, *ci, ctx);
        }
        emit_class_attr_cell_decls(out, *ci, ctx, /*after_class=*/true);
    }

    // Keyword-only-parameter bundle structs for every free function
    // (type_mapping.h's "Keyword-only parameter struct/bitfield lowering"),
    // namespace-scope, declared before either loop below uses one as a
    // parameter type. A generic function's own type parameters are handled
    // by render_kwonly_struct_decl itself (only templated over whichever
    // ones a keyword-only parameter's type actually mentions).
    for (const auto& [name, fn] : iface.functions) {
        (void)name;
        out << render_kwonly_struct_decl(fn.params, fn.name, iface.dotted_name, "", &ctx, fn.type_params);
    }

    // Module-level variables (e.g. `math.pi`, `sys.version`) construct
    // lazily, inside this module's `__natpy_init_module__` (declared above),
    // rather than directly at namespace-scope declaration -- that is what
    // lets `__natpy_init_module__` call every direct import's own init
    // first and so guarantee cross-module initialization order (modules.md
    // §6.4; emit_source.cpp's render() defines the function body). Each
    // variable is a namespace-scope C++ *reference*, bound (with no access,
    // so no lifetime violation -- see emit_source.cpp's matching comment)
    // to an aligned raw byte buffer that `__natpy_init_module__` later
    // placement-news the real value into; this works uniformly for every
    // storage type, default-constructible or not (a non-nullable `Ref<T>`
    // has no default constructor), so there is no default-constructible /
    // non-default-constructible split. A `Final` var gets no C++ `const`
    // here -- same as a `Final` class field (types.h's `Field::is_final`
    // comment) -- write-once is enforced purely at the semantic layer
    // (checker.cpp's check_ann_assign), since real `const` would need the
    // value at the declaration itself, defeating the whole point of
    // deferring construction into the init function. Emitted here, right
    // after the full class definitions and BEFORE any free-function forward
    // declaration or definition (including a generic function's inline,
    // header-only body, just below): a generic free function's body is
    // spliced directly into this header as a real C++ template definition,
    // and two-phase lookup resolves an unqualified name used in a dependent
    // context only against declarations already visible at the template's
    // own definition point -- a module-level variable's declaration must
    // therefore already be in scope before ANY function (generic or not) is
    // declared, not just before the generic ones, so that a generic
    // function's inline body can see it regardless of the variable's own
    // textual position in the original Python source
    // (tests/cases/module_var_generic_visibility.py's own repro).
    // `Final[T]` module constants with a compile-time-constant initializer
    // (final-constants.md) skip the lazy storage-buffer/placement-new
    // scheme entirely below -- see type_mapping.h's own comment on this
    // function for why, and emit_source.cpp's matching skip in its own
    // module-var loop, which this set must (and does, by construction)
    // agree with.
    for (const auto& [name, vtype] : iface.variables) {
        if (constexpr_final_vars.count(name) != 0) continue;
        std::string t = cpp_storage_type(vtype, iface.dotted_name, &ctx);
        std::string id = cpp_safe_identifier(name);
        out << "extern " << ctx.export_api << t << "& " << id << ";\n";
    }
    out << "\n";

    // A free function's default argument reads its cell (functions-and-calls.md §6).
    for (const auto& [name, fn] : iface.functions) {
        (void)name;
        emit_default_cell_decls(out, fn, ctx);
    }

    // Forward-declare every generic free function up front, mirroring the
    // reference-class forward-declare loop just above and for the same
    // underlying reason: `iface.functions` is a `std::map`, so definitions
    // below are emitted in alphabetical-by-name order, not source order --
    // a generic function whose body calls another generic function that
    // happens to sort later (e.g. `first_of_pair` calling `pair_up`) would
    // otherwise see an as-yet-undeclared callee. An unqualified call whose
    // argument is of a dependent type (the caller's own type parameter) is
    // looked up only against declarations visible at the *template
    // definition* point plus ADL -- and ADL finds nothing here, since a
    // bare type parameter has no associated namespace -- so two-phase
    // lookup requires the callee's declaration to already be visible
    // in-source, not merely defined later in the same header.
    for (const auto& [name, fn] : iface.functions) {
        if (fn.type_params.empty() || generic_functions_declared_early.count(name) != 0) continue;
        // First declaration of this generic free function -- carries the
        // default template argument, if any (the definition below must not
        // repeat it).
        std::string kw_struct_type = has_keyword_only_params(fn.params)
                                          ? kwonly_struct_usage_name(fn.name, fn.type_params, fn.params) : "";
        out << render_template_params(fn.type_params, ctx, iface.dotted_name, /*include_defaults=*/true, &fn.params)
            << render_return_type(fn, iface.dotted_name, &ctx) << " " << cpp_safe_identifier(fn.name) << "("
            << render_params(fn.params, iface.dotted_name, true, &ctx, kw_struct_type) << ")"
            << (emits_noexcept(fn) ? " noexcept" : "") << ";\n";
    }
    out << "\n";

    // Every non-generic free function, declared first without its defaults: a default argument
    // may call another module function (`n: int = compute()`), and `iface.functions` is
    // alphabetical, not source order. A function with defaults is redeclared with them below.
    // An `@overload`-declared function is excluded the same way as the class-forward-declare
    // loop above: `fn.params` is its implementation signature, not one of its callable stubs.
    auto has_defaults = [](const ResolvedFunction& fn) {
        return std::any_of(fn.params.begin(), fn.params.end(), [](const ResolvedParam& p) { return p.has_default; });
    };
    for (const auto& [name, fn] : iface.functions) {
        if (!fn.type_params.empty() || !fn.overloads.empty()) continue;
        std::string kw_struct_type = has_keyword_only_params(fn.params)
                                          ? kwonly_struct_usage_name(fn.name, fn.type_params, fn.params) : "";
        if (functions_declared_early.count(name) == 0) out << (function_defined_in_header(fn) ? std::string("inline ") : ctx.export_api)
            << render_return_type(fn, iface.dotted_name, &ctx) << " " << cpp_safe_identifier(fn.name)
            << "(" << render_params(fn.params, iface.dotted_name, false, &ctx, kw_struct_type) << ")"
            << (emits_noexcept(fn) ? " noexcept" : "") << ";\n";
        // The body of a memoized function lives under this hidden name (emit_source.cpp's emit_lru_wrapper).
        if (fn.is_lru_cached) {
            out << ctx.export_api << "NatPy::rt::LruCacheHandle& " << cpp_safe_identifier(fn.name) << "__natpy_lru_cache();\n";
            out << ctx.export_api << render_return_type(fn, iface.dotted_name, &ctx) << " " << cpp_safe_identifier(fn.name)
                << "__natpy_lru_impl(" << render_params(fn.params, iface.dotted_name, false, &ctx) << ")"
                << (emits_noexcept(fn) ? " noexcept" : "") << ";\n";
        }
    }

    // The generic ones last: their bodies, in the header, may leave out any function's defaults.
    std::vector<const ResolvedFunction*> declared;
    for (const auto& [_, fn] : iface.functions) {
        if (fn.type_params.empty()) declared.push_back(&fn);
    }
    declared.push_back(nullptr);  // then those of generic classes and methods
    for (const auto& [_, fn] : iface.functions) {
        if (!fn.type_params.empty()) declared.push_back(&fn);
    }
    for (const ResolvedFunction* declared_fn : declared) {
        if (declared_fn == nullptr) {
            out << deferred_definitions.str();
            continue;
        }
        const ResolvedFunction& fn = *declared_fn;
        // An overloaded function's real declarations (per-stub, below) were never covered by the
        // forward-declare loop just above, so it must always fall through to them.
        if (fn.type_params.empty() && !has_defaults(fn) && fn.overloads.empty()) continue;
        if (!fn.type_params.empty()) {
            // A generic free function is emitted header-only, full body
            // in-place (generics.md §4) -- see emit_source.cpp's matching
            // emit_function_def skip, which never emits an out-of-line
            // definition for this qualified name. Its declaration was
            // already emitted by the forward-declare loop just above.
            // Re-declaration: no defaults here, already on the forward declaration above.
            out << render_template_params(fn.type_params, ctx, iface.dotted_name, /*include_defaults=*/false, &fn.params)
                << render_generic_definition(typed, iface, outline, all_interfaces, fn.name, /*add_override=*/false,
                                             emit_line_directives);
            continue;
        }
        std::vector<const ResolvedFunction*> signatures;
        for (const ResolvedFunction& ov : fn.overloads) signatures.push_back(&ov);
        if (signatures.empty()) signatures.push_back(&fn);
        for (const ResolvedFunction* sig : signatures) {
            std::string kw_struct_type = has_keyword_only_params(sig->params)
                                              ? kwonly_struct_usage_name(sig->name, sig->type_params, sig->params)
                                              : "";
            out << (function_defined_in_header(*sig) ? std::string("inline ") : ctx.export_api)
                << render_return_type(*sig, iface.dotted_name, &ctx) << " "
                << cpp_safe_identifier(sig->name) << sig->cpp_suffix << "("
                << render_params(sig->params, iface.dotted_name, true, &ctx, kw_struct_type) << ")"
                << (emits_noexcept(*sig) ? " noexcept" : "") << ";\n";
        }
    }
    out << "\n";

    // Property descriptors have no free module-scope accessor functions --
    // every property-descriptor read (`MyClass.age`, `A[int].age`, a
    // `type[C]`-typed variable's `.age`, and `type(x).age`/`x.__class__.age`
    // too, since `type(x)`/`x.__class__` themselves type as the concrete
    // `type[C]`) lowers to a plain, statically-typed C++ call of the nested
    // `type` class's own `__prop_<name>()` accessor
    // (emit_type_descriptor above, emit_source.cpp's emit_attribute) -- no
    // cross-module accessor function is needed since
    // `OtherModule::MyClass::s__class__()` (or the `natpy_cast_object`-
    // downcast equivalent) is already reachable wherever `MyClass`'s header
    // is included.

    // The defaults that depend on a type parameter (functions-and-calls.md §6) may use anything the module declares.
    for (const auto& [_, fn] : iface.functions) emit_default_templates(out, fn, {}, ctx);
    for (const auto& [_, ci] : iface.classes) {
        for (const ResolvedFunction& m : ci.methods) emit_default_templates(out, m, ci.type_params, ctx);
    }

    // `@__inline__` definitions (cpp-glue.md): after every declaration of the module, so a body sees all of them.
    for (const auto& [name, fn] : iface.functions) {
        for (const ResolvedFunction& ov : fn.overloads) {
            if (!function_defined_in_header(ov)) continue;
            out << render_header_inline_definition(typed, iface, outline, all_interfaces,
                                                   natpy::sema::overload_body_key(name, ov.overload_index),
                                                   emit_line_directives);
        }
        if (!function_defined_in_header(fn)) continue;
        out << render_header_inline_definition(typed, iface, outline, all_interfaces, name, emit_line_directives);
    }
    for (const auto& [name, ci] : iface.classes) {
        (void)name;
        for (const ResolvedFunction& m : ci.methods) {
            for (const ResolvedFunction& ov : m.overloads) {
                if (!member_defined_in_header(ci, ov)) continue;
                out << render_header_inline_definition(typed, iface, outline, all_interfaces, method_body_key(ci, ov),
                                                       emit_line_directives);
            }
            if (!member_defined_in_header(ci, m)) continue;
            out << render_header_inline_definition(typed, iface, outline, all_interfaces, method_body_key(ci, m),
                                                   emit_line_directives);
        }
    }

    out << namespace_close(iface.dotted_name);

    // @__instantiate__ (cpp-glue.md): the module's `.cpp` holds the listed instantiations, so an includer emits no
    // out-of-line copy. Where the export goes differs: MSVC rejects dllexport on an `extern template` (C4910) and takes
    // it on the definition, MinGW ignores it on a definition that follows a plain `extern template` and takes it on
    // the declaration, and ELF/Mach-O keep default visibility on both.
    {
        std::ostringstream inst;
        std::ostringstream defs;
        const std::string ns = module_namespace(iface.dotted_name);
        for (const natpy::frontend::ClassDecl& cls : outline.classes) {
            for (const std::string& args : cls.instantiations) {
                const std::string name = ns + "::" + cls.name + "<" + args + ">";
                inst << "extern template class NATPY_EXTERN_API " << name << ";\n";
                defs << "template class NATPY_INSTANTIATE_API " << name << ";\n";
            }
        }
        if (!inst.str().empty()) {
            const std::string api = export_api.empty() ? std::string() : library_api_macro(library_name);
            const std::string building = "defined(NATPY_BUILDING_" + library_identifier(library_name) + ")";
            out << "\n#pragma push_macro(\"NATPY_EXTERN_API\")\n#undef NATPY_EXTERN_API\n";
            if (api.empty()) {
                out << "#define NATPY_EXTERN_API\n";
            } else {
                out << "#if defined(_WIN32) && !defined(__MINGW32__) && " << building
                    << "\n#define NATPY_EXTERN_API\n#else\n#define NATPY_EXTERN_API " << api << "\n#endif\n";
            }
            out << inst.str() << "#pragma pop_macro(\"NATPY_EXTERN_API\")\n";
            *cpp_out << "#pragma push_macro(\"NATPY_INSTANTIATE_API\")\n#undef NATPY_INSTANTIATE_API\n";
            if (api.empty()) {
                *cpp_out << "#define NATPY_INSTANTIATE_API\n";
            } else {
                *cpp_out << "#if defined(__MINGW32__) && " << building
                         << "\n#define NATPY_INSTANTIATE_API\n#else\n#define NATPY_INSTANTIATE_API " << api
                         << "\n#endif\n";
            }
            *cpp_out << defs.str() << "#pragma pop_macro(\"NATPY_INSTANTIATE_API\")\n";
        }
    }

    // Restore every symbol captured above, in reverse push order, now
    // that this header's own declarations are fully emitted -- this is
    // what makes the whole capture reversible for whatever `#include`s
    // this header next in the same translation unit (see the comment at
    // the `push_macro`/`#undef` site, above).
    if (!captured_symbols.empty()) {
        out << "\n// protection end - restore macros\n";
        for (auto it = captured_symbols.rbegin(); it != captured_symbols.rend(); ++it) {
            out << "#pragma pop_macro(\"" << *it << "\")\n";
        }
    }

    *out_cpp_definitions = cpp_definitions.str();

    // The header text is complete: decide which imported modules it includes and which it forward-declares.
    std::string text = out.str();
    {
        const size_t at = text.find(kImportIncludesPlaceholder);
        const HeaderIncludes includes = finalize_header_includes(deps_plan, text, iface, outline, all_interfaces);
        text.replace(at, kImportIncludesPlaceholder.size(), render_header_includes(includes));
    }

    text = with_short_module_names(std::move(text), iface, all_interfaces);
    if (!emit_line_directives) return text;
    // Resolves any kLineDirectiveResetSentinel left behind by a spliced
    // generic-body definition (render_generic_definition, above) -- this is
    // the only place that text's eventual line offset in the finished
    // header is actually known, so the reset can't be computed any earlier.
    return resolve_line_directive_resets(text, module_header_relpath(iface.dotted_name));
}

}  // namespace natpy::codegen
