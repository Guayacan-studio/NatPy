#include "variance.h"

#include <map>
#include <set>

namespace natpy::sema {

Variance collapse_lattice(VarianceLattice v) {
    switch (v) {
        case VarianceLattice::Covariant:
            return Variance::Covariant;
        case VarianceLattice::Contravariant:
            return Variance::Contravariant;
        case VarianceLattice::Bivariant:
            return Variance::Bivariant;  // a phantom parameter -- a real, storable resting state (types.h)
        case VarianceLattice::Invariant:
        default:
            return Variance::Invariant;
    }
}

VarianceLattice lattice_of(Variance v) {
    switch (v) {
        case Variance::Covariant:
            return VarianceLattice::Covariant;
        case Variance::Contravariant:
            return VarianceLattice::Contravariant;
        case Variance::Bivariant:
            return VarianceLattice::Bivariant;
        case Variance::Invariant:
        default:
            return VarianceLattice::Invariant;
    }
}

bool is_virtual_for_variance(const ResolvedFunction& m) { return !m.is_final && m.type_params.empty(); }

VarianceLattice variance_meet(VarianceLattice a, VarianceLattice b) {
    if (a == VarianceLattice::Bivariant) return b;
    if (b == VarianceLattice::Bivariant) return a;
    if (a == b) return a;
    return VarianceLattice::Invariant;  // Covariant meet Contravariant, or either meet Invariant
}

VariancePosition flip_position(VariancePosition p) {
    if (p == VariancePosition::Covariant) return VariancePosition::Contravariant;
    if (p == VariancePosition::Contravariant) return VariancePosition::Covariant;
    return VariancePosition::Invariant;
}

VariancePosition multiply_position(VariancePosition pos, Variance slot_variance) {
    if (pos == VariancePosition::Invariant || slot_variance == Variance::Invariant) return VariancePosition::Invariant;
    if (slot_variance == Variance::Contravariant) return flip_position(pos);
    return pos;  // Variance::Covariant (or Bivariant, no observer -- sign is moot) preserves the sign unchanged
}

std::optional<VariancePosition> multiply_position_lattice(VariancePosition pos, VarianceLattice slot_variance) {
    if (slot_variance == VarianceLattice::Bivariant) return std::nullopt;  // no evidence yet -- see this function's own header comment
    if (pos == VariancePosition::Invariant || slot_variance == VarianceLattice::Invariant) return VariancePosition::Invariant;
    if (slot_variance == VarianceLattice::Contravariant) return flip_position(pos);
    return pos;  // VarianceLattice::Covariant preserves the accumulated sign unchanged
}

const ClassInterface* lookup_class_or_builtin(const ClassLookup& lookup, const TypeId& id) {
    if (const ClassInterface* ci = lookup(id)) return ci;
    if (id.module.empty()) {
        TypeId qualified = id;
        qualified.module = "builtins";
        if (const ClassInterface* ci = lookup(qualified)) return ci;
    }
    return nullptr;
}

namespace {

// Forward-declared here (defined further below, alongside is_var_tuple/is_callable) so
// walk_type_id can recognize a fixed tuple before the generic ClassInterface-slot lookup runs --
// `tuple` has no ClassInterface of its own (it's a compiler-native per-shape type, tuple.md), so
// without this walk_type_id would otherwise fall through to the "opaque slot" Invariant fallback
// for every element, exactly like plan_conversion's own is_fixed_tuple branch already avoids.
bool is_fixed_tuple(const TypeId& id);

VarianceLattice position_to_lattice(VariancePosition pos) {
    switch (pos) {
        case VariancePosition::Covariant:
            return VarianceLattice::Covariant;
        case VariancePosition::Contravariant:
            return VarianceLattice::Contravariant;
        case VariancePosition::Invariant:
        default:
            return VarianceLattice::Invariant;
    }
}

void walk_type_id(const TypeId& id, const std::string& param_name, VariancePosition pos, VarianceLattice& acc,
                   const ClassLookup& lookup, const VarianceWorkingLookup& working_lookup, int depth) {
    if (depth > 64) return;  // a pathologically self-referential shape; nothing realistic nests this deep
    if (id.is_type_param) {
        if (id.name != param_name) return;
        acc = variance_meet(acc, position_to_lattice(pos));
        return;
    }
    // `Callable[[Arg0, ...], Ret]` (TypeId::args flattens to
    // [ArgTypeIds..., ReturnTypeId] -- types.cpp's resolve_subscript): a
    // structural built-in shape with no ClassInterface/type_params of its
    // own, so it needs its own rule (mypy's own: contravariant in every
    // parameter, covariant -- same sign as the enclosing position -- in the
    // return) rather than the generic per-slot lookup below.
    if (id.module.empty() && id.name == "Callable" && !id.args.empty()) {
        for (size_t i = 0; i + 1 < id.args.size(); ++i) {
            walk_type_id(id.args[i], param_name, flip_position(pos), acc, lookup, working_lookup, depth + 1);
        }
        walk_type_id(id.args.back(), param_name, pos, acc, lookup, working_lookup, depth + 1);
        return;
    }
    // A fixed `tuple[T0, ..., Tn]` (`id.module.empty() && id.name == "tuple"`, is_fixed_tuple's
    // own check -- forward-declared above): also a compiler-native, ClassInterface-less shape,
    // and per tuple.md/variance.h's own documented rule every element is covariant (tuples are
    // immutable, read-only through indexing/iteration) -- the same "structural shape with its own
    // hardcoded per-slot rule" treatment as Callable just above, not the generic per-slot lookup
    // below (which would otherwise read every element as an opaque, Invariant-fallback slot,
    // silently poisoning e.g. `_Mapping[K, V].items() -> _Iterator[tuple[K, V]]`'s own K/V
    // inference -- plan_conversion's matching is_fixed_tuple branch, and variance.h's own runtime
    // is_tuple_case_v, already treat a fixed tuple's elements as covariant; this is the inference
    // walk's own missing counterpart).
    if (is_fixed_tuple(id)) {
        for (const TypeId& elt : id.args) {
            walk_type_id(elt, param_name, pos, acc, lookup, working_lookup, depth + 1);
        }
        return;
    }
    const ClassInterface* nested = lookup_class_or_builtin(lookup, id);
    // The fixed point's own in-progress answer (VarianceWorkingLookup) takes
    // priority over `nested`'s stored, already-collapsed variance whenever
    // it tracks this class at all -- so a not-yet-resolved same-module
    // sibling's slot is read as its true, possibly-still-Bivariant lattice
    // value instead of whatever `nested->type_params[i].variance` happens to
    // hold this pass (interface.cpp no longer writes a mid-iteration proxy
    // into that field at all -- see VarianceWorkingLookup's own comment).
    const std::vector<VarianceLattice>* working_slots = working_lookup ? working_lookup(id) : nullptr;
    for (size_t i = 0; i < id.args.size(); ++i) {
        VarianceLattice slot_lattice;
        if (working_slots != nullptr && i < working_slots->size()) {
            slot_lattice = (*working_slots)[i];
        } else if (nested != nullptr && i < nested->type_params.size()) {
            slot_lattice = lattice_of(nested->type_params[i].variance);
        } else {
            slot_lattice = VarianceLattice::Invariant;  // an unresolvable/opaque slot stays the safe erasure fallback
        }
        std::optional<VariancePosition> next_pos = multiply_position_lattice(pos, slot_lattice);
        if (!next_pos.has_value()) continue;  // still Bivariant -- no evidence from this subtree this pass
        walk_type_id(id.args[i], param_name, *next_pos, acc, lookup, working_lookup, depth + 1);
    }
}

}  // namespace

void walk_type(const ResolvedType& t, const std::string& param_name, VariancePosition root_pos, VarianceLattice& acc,
               const ClassLookup& lookup, const VarianceWorkingLookup& working_lookup, int depth) {
    if (depth > 64) return;
    walk_type_id(t.id, param_name, root_pos, acc, lookup, working_lookup, depth + 1);
}

namespace {

bool is_numeric_primitive_name(const TypeId& id) {
    return id.module.empty() && (id.name == "int" || id.name == "float" || id.name == "bool");
}

bool is_bare_object(const TypeId& id) {
    return id.module.empty() && id.name == "object" && id.args.empty() && !id.nullable;
}

// True iff `from_id` is a value type (a native scalar or a `@value_type`
// class) -- generic-variance.md §4.1's other sound covariant-slot relation
// alongside a reference-type upcast: a value has no subtype relation to any
// reference class (no ClassInterface base chain to walk), but can always be
// soundly boxed into `object`.
bool is_value_type_id(const TypeId& id, const ClassLookup& lookup) {
    if (is_numeric_primitive_name(id)) return true;
    const ClassInterface* ci = lookup_class_or_builtin(lookup, id);
    return ci != nullptr && ci->category == TypeCategory::Value;
}

// Best-effort transitive base-chain reachability, mirroring checker.cpp's
// own class_derives_from (kept duplicated there deliberately -- S5 already
// has this exact predicate wired through its own diagnostics/caching, and
// this module's copy is the one interface.cpp's S4 passes now share, per
// audit #11's S4-vs-S4 duplication; S5's own copy stays out of scope for
// this phase). Returns true for identity too.
bool class_derives_from(const ClassLookup& lookup, const TypeId& derived, const TypeId& base, std::set<std::string>& visited) {
    if (derived.module == base.module && derived.name == base.name) return true;
    if (is_bare_object(base)) return true;  // object is every reference class's implicit universal base
    std::string key = canonical_type_id(derived);
    if (visited.count(key) != 0) return false;
    visited.insert(key);
    const ClassInterface* ci = lookup_class_or_builtin(lookup, derived);
    if (ci == nullptr) return false;
    for (const ResolvedBase& b : ci->bases) {
        if (class_derives_from(lookup, b.id, base, visited)) return true;
    }
    return false;
}
bool class_derives_from(const ClassLookup& lookup, const TypeId& derived, const TypeId& base) {
    std::set<std::string> visited;
    return class_derives_from(lookup, derived, base, visited);
}

// Substitutes every bare type-parameter leaf in `id` via `subst`, leaving
// anything not found untouched.
TypeId subst_type_id(const TypeId& id, const std::map<std::string, TypeId>& subst) {
    TypeId out = id;
    for (TypeId& a : out.args) a = subst_type_id(a, subst);
    if (id.is_type_param) {
        auto it = subst.find(id.name);
        if (it != subst.end()) return bound_type_param(id, it->second);
    }
    return out;
}

std::optional<TypeId> find_base_instantiation_impl(const ClassLookup& lookup, const TypeId& derived,
                                                    const std::string& base_module, const std::string& base_name,
                                                    std::set<std::string>& visited) {
    if (derived.module == base_module && derived.name == base_name) return derived;
    std::string key = canonical_type_id(derived);
    if (visited.count(key) != 0) return std::nullopt;
    visited.insert(key);
    const ClassInterface* ci = lookup_class_or_builtin(lookup, derived);
    if (ci == nullptr) return std::nullopt;
    std::map<std::string, TypeId> subst;
    for (size_t i = 0; i < ci->type_params.size() && i < derived.args.size(); ++i) {
        subst[ci->type_params[i].name] = derived.args[i];
    }
    for (const ResolvedBase& b : ci->bases) {
        TypeId substituted_base = subst.empty() ? b.id : subst_type_id(b.id, subst);
        if (std::optional<TypeId> found =
                find_base_instantiation_impl(lookup, substituted_base, base_module, base_name, visited)) {
            return found;
        }
    }
    return std::nullopt;
}

bool is_fixed_tuple(const TypeId& id) { return id.module.empty() && id.name == "tuple"; }
bool is_var_tuple(const TypeId& id) { return id.module == "builtins" && id.name == "_VarTuple"; }
bool is_callable(const TypeId& id) { return id.module.empty() && id.name == "Callable"; }

}  // namespace

std::optional<TypeId> erased_enum_value(const ClassLookup& lookup, const TypeId& id) {
    if (id.is_type_param || id.module.empty() || !id.args.empty()) return std::nullopt;
    const ClassInterface* ci = lookup_class_or_builtin(lookup, id);
    if (ci == nullptr || !is_erased_enum_kind(ci->enum_kind)) return std::nullopt;
    TypeId value = ci->enum_kind == EnumKind::IntEnum ? TypeId{"", "int", {}} : TypeId{"builtins", "str", {}};
    value.nullable = id.nullable;
    return value;
}

std::optional<TypeId> find_base_instantiation(const ClassLookup& lookup, const TypeId& derived,
                                              const std::string& base_module, const std::string& base_name) {
    std::set<std::string> visited;
    return find_base_instantiation_impl(lookup, derived, base_module, base_name, visited);
}

namespace {
void merge_views(ConversionPlan& into, const ConversionPlan& from) {
    into.views_needed.insert(into.views_needed.end(), from.views_needed.begin(), from.views_needed.end());
}
}  // namespace

std::vector<TypeId> needs_view_for(const ConversionPlan& plan) {
    std::vector<TypeId> out;
    std::set<std::string> seen;
    for (const TypeId& id : plan.views_needed) {
        std::string key = id.module + "::" + id.name;
        if (seen.insert(key).second) out.push_back(id);
    }
    return out;
}

std::optional<ConversionPlan> plan_conversion(const TypeId& from, const TypeId& to, const ClassLookup& lookup,
                                              const TypeParamBoundLookup& bound_lookup, int depth) {
    if (depth > 64) return std::nullopt;
    // A nullable source into a non-nullable target is never sound (audit
    // #10); a nullable target accepts a non-nullable source (a lift) and
    // every other case compares with nullability stripped, since it never
    // changes which class-identity relation applies.
    if (from.nullable && !to.nullable) return std::nullopt;
    bool needs_lift = !from.nullable && to.nullable;
    TypeId from_id = from;
    TypeId to_id = to;
    from_id.nullable = false;
    to_id.nullable = false;

    if (from_id == to_id) {
        return ConversionPlan{needs_lift, {}};
    }
    // `None` -- a `-> None` callable's result -- is held only by a nullable target (nullability.md), or by
    // `_NoneType`, `None` as a type argument's value (generics.md §7a).
    if (from_id.module.empty() && from_id.name == "None") {
        if (to.nullable || (to_id.module == "builtins" && to_id.name == "_NoneType")) return ConversionPlan{true, {}};
        return std::nullopt;
    }
    if (is_bare_object(to_id)) {
        if (is_value_type_id(from_id, lookup) || from_id.is_type_param) {
            return ConversionPlan{true, {}};  // box-on-demand (or an unbound type param -- object-like, generics.md)
        }
        // Any reference/interface class -- object is every one's implicit universal base.
        return ConversionPlan{needs_lift, {}};
    }
    if (from_id.is_type_param) {
        // A source type param with a resolved bound erases to that bound and
        // recurses (audit #10: `Source[T: Animal] -> Source[Animal]`) -- the
        // bound's own nullability is widened by the occurrence's own, so a
        // `T | None` occurrence stays sound even when the bound itself isn't
        // nullable. A target type param is licensed only by exact identity,
        // already handled above; anything else here is unresolvable.
        if (bound_lookup) {
            if (const ResolvedType* bound = bound_lookup(from_id.name)) {
                TypeId bound_id = bound->id;
                bound_id.nullable = bound_id.nullable || from.nullable;
                std::optional<ConversionPlan> via_bound =
                    plan_conversion(bound_id, to, lookup, bound_lookup, depth + 1);
                if (via_bound.has_value()) {
                    ConversionPlan out{true, via_bound->views_needed};
                    return out;
                }
            }
        }
        return std::nullopt;  // an open (or unbound) type param is only ever sound into bare `object` above
    }
    if (std::optional<TypeId> value = erased_enum_value(lookup, from_id)) {
        return plan_conversion(*value, to_id, lookup, bound_lookup, depth + 1);
    }
    if (is_numeric_primitive_name(from_id) && is_numeric_primitive_name(to_id)) {
        // bool -> int -> float, never the reverse.
        bool ok = to_id.name == "float" || (to_id.name == "int" && from_id.name == "bool");
        return ok ? std::optional<ConversionPlan>(ConversionPlan{true, {}}) : std::nullopt;
    }
    if (is_fixed_tuple(from_id) && is_fixed_tuple(to_id) && from_id.args.size() == to_id.args.size()) {
        ConversionPlan plan{needs_lift, {}};
        for (size_t i = 0; i < from_id.args.size(); ++i) {
            std::optional<ConversionPlan> elt =
                plan_conversion(from_id.args[i], to_id.args[i], lookup, bound_lookup, depth + 1);
            if (!elt.has_value()) return std::nullopt;
            plan.needs_runtime_work =
                plan.needs_runtime_work || elt->needs_runtime_work || from_id.args[i] != to_id.args[i];
            merge_views(plan, *elt);
        }
        return plan;
    }
    if (is_var_tuple(from_id) && is_var_tuple(to_id) && from_id.args.size() == 1 && to_id.args.size() == 1) {
        std::optional<ConversionPlan> elt =
            plan_conversion(from_id.args[0], to_id.args[0], lookup, bound_lookup, depth + 1);
        if (!elt.has_value()) return std::nullopt;
        ConversionPlan plan{needs_lift || elt->needs_runtime_work || from_id.args[0] != to_id.args[0], {}};
        merge_views(plan, *elt);
        return plan;
    }
    if (is_callable(from_id) && is_callable(to_id) && from_id.args.size() == to_id.args.size() &&
        !from_id.args.empty()) {
        ConversionPlan plan{needs_lift, {}};
        for (size_t i = 0; i + 1 < from_id.args.size(); ++i) {
            // Parameters are contravariant: the target's own parameter type must accept the source's.
            std::optional<ConversionPlan> p =
                plan_conversion(to_id.args[i], from_id.args[i], lookup, bound_lookup, depth + 1);
            if (!p.has_value()) return std::nullopt;
            plan.needs_runtime_work =
                plan.needs_runtime_work || p->needs_runtime_work || from_id.args[i] != to_id.args[i];
            merge_views(plan, *p);
        }
        std::optional<ConversionPlan> ret =
            plan_conversion(from_id.args.back(), to_id.args.back(), lookup, bound_lookup, depth + 1);
        if (!ret.has_value()) return std::nullopt;
        plan.needs_runtime_work =
            plan.needs_runtime_work || ret->needs_runtime_work || from_id.args.back() != to_id.args.back();
        merge_views(plan, *ret);
        return plan;
    }
    if (is_value_type_id(from_id, lookup)) {
        // A value type has no subtype relation to any reference class other
        // than the bare `object` case handled above -- unconditionally
        // unsound for every other target.
        return std::nullopt;
    }
    if (to_id.args.empty()) {
        // A plain (non-generic-argument) target: an ordinary reference upcast.
        return class_derives_from(lookup, from_id, to_id)
                   ? std::optional<ConversionPlan>(ConversionPlan{needs_lift, {}})
                   : std::nullopt;
    }
    std::optional<TypeId> matching = find_base_instantiation(lookup, from_id, to_id.module, to_id.name);
    if (!matching.has_value() || matching->args.size() != to_id.args.size()) return std::nullopt;
    const ClassInterface* iface = lookup_class_or_builtin(lookup, to_id);
    if (iface == nullptr || iface->type_params.size() != to_id.args.size()) return std::nullopt;
    ConversionPlan plan{needs_lift, {}};
    for (size_t i = 0; i < iface->type_params.size(); ++i) {
        if (matching->args[i] == to_id.args[i]) continue;
        Variance v = iface->type_params[i].variance;
        // `Iterable[Level]` read as `Iterable[int]` is the same C++ class.
        if (v == Variance::Covariant && erased_enum_value(lookup, matching->args[i]) == to_id.args[i]) continue;
        plan.needs_runtime_work = true;  // the two instantiations are different C++ types: a view is needed
        if (v == Variance::Bivariant) continue;  // no observer -- this slot itself needs no recursion/conversion at all
        std::optional<ConversionPlan> slot;
        if (v == Variance::Covariant) {
            slot = plan_conversion(matching->args[i], to_id.args[i], lookup, bound_lookup, depth + 1);
        } else if (v == Variance::Contravariant) {
            slot = plan_conversion(to_id.args[i], matching->args[i], lookup, bound_lookup, depth + 1);
        }
        if (!slot.has_value()) return std::nullopt;  // Invariant (no slot computed above), or an unsound recursion
        merge_views(plan, *slot);
    }
    if (plan.needs_runtime_work) {
        // This instantiation's own generic class needs a runtime view to
        // realize the differing-slot conversion (audit #14's own
        // eligibility check walks this set, not just the top level).
        TypeId view_id;
        view_id.module = to_id.module;
        view_id.name = to_id.name;
        plan.views_needed.push_back(view_id);
    }
    return plan;
}

std::optional<ConversionPlan> plan_conversion(const ResolvedType& from, const ResolvedType& to,
                                              const ClassLookup& lookup, const TypeParamBoundLookup& bound_lookup,
                                              int depth) {
    if (depth > 64) return std::nullopt;
    return plan_conversion(from.id, to.id, lookup, bound_lookup, depth);
}

namespace {

bool same_class_id(const TypeId& a, const TypeId& b) { return a.module == b.module && a.name == b.name; }

TypeId bare_object_id() {
    TypeId id;
    id.name = "object";
    return id;
}

// The ordered ancestor chain (self first, walking only the single Reference
// base every class has at most one of -- generic-variance.md's
// single-inheritance model, interface bases excluded) for `id`'s own class,
// substituting each hop's own formal type parameters with the previous
// hop's concrete arguments exactly like find_base_instantiation does, so
// join_types/meet_types's nearest-common-ancestor search compares concrete
// instantiations, not raw formal names.
std::vector<TypeId> ancestor_chain(const ClassLookup& lookup, const TypeId& id) {
    std::vector<TypeId> chain;
    std::set<std::string> visited;
    TypeId cur = id;
    cur.nullable = false;
    while (true) {
        std::string key = canonical_type_id(cur);
        if (!visited.insert(key).second) break;
        chain.push_back(cur);
        const ClassInterface* ci = lookup_class_or_builtin(lookup, cur);
        if (ci == nullptr) break;
        const ResolvedBase* primary = nullptr;
        for (const ResolvedBase& b : ci->bases) {
            if (b.category == TypeCategory::Reference) {
                primary = &b;
                break;
            }
        }
        if (primary == nullptr) break;
        std::map<std::string, TypeId> subst;
        for (size_t i = 0; i < ci->type_params.size() && i < cur.args.size(); ++i) {
            subst[ci->type_params[i].name] = cur.args[i];
        }
        cur = subst.empty() ? primary->id : subst_type_id(primary->id, subst);
        cur.nullable = false;
    }
    return chain;
}

// Every ancestor of `id`, interface bases included (breadth-first, self first), with type arguments substituted per hop.
std::vector<TypeId> all_ancestors(const ClassLookup& lookup, const TypeId& id) {
    std::vector<TypeId> out;
    std::set<std::string> visited;
    std::vector<TypeId> queue{id};
    queue.front().nullable = false;
    for (size_t head = 0; head < queue.size(); ++head) {
        TypeId cur = queue[head];
        if (!visited.insert(canonical_type_id(cur)).second) continue;
        out.push_back(cur);
        const ClassInterface* ci = lookup_class_or_builtin(lookup, cur);
        if (ci == nullptr) continue;
        std::map<std::string, TypeId> subst;
        for (size_t i = 0; i < ci->type_params.size() && i < cur.args.size(); ++i) {
            subst[ci->type_params[i].name] = cur.args[i];
        }
        for (const ResolvedBase& b : ci->bases) {
            TypeId next = subst.empty() ? b.id : subst_type_id(b.id, subst);
            next.nullable = false;
            queue.push_back(next);
        }
    }
    return out;
}

// The shared recursive core of join_types/meet_types: `is_join` selects
// which of the two dual operations is being computed at this level. A
// contravariant generic slot (or a Callable parameter, which is always
// contravariant) flips to the *other* operation for its own recursion --
// the same sign-flip plan_conversion's own per-slot direction uses, applied
// to a symmetric join/meet instead of a directional from/to check (this
// function's own header comment in variance.h has the full soundness
// argument for why the flip is correct in both directions).
std::optional<TypeId> combine_type_id(const TypeId& a, const TypeId& b, const ClassLookup& lookup, bool is_join,
                                      int depth) {
    if (depth > 64) return std::nullopt;
    bool result_nullable = is_join ? (a.nullable || b.nullable) : (a.nullable && b.nullable);
    TypeId a_id = a;
    TypeId b_id = b;
    a_id.nullable = false;
    b_id.nullable = false;

    if (a_id == b_id) {
        TypeId out = a_id;
        out.nullable = result_nullable;
        return out;
    }
    if (is_numeric_primitive_name(a_id) && is_numeric_primitive_name(b_id)) {
        auto rank = [](const std::string& n) { return n == "bool" ? 0 : n == "int" ? 1 : 2; };
        bool a_wider = rank(a_id.name) >= rank(b_id.name);
        TypeId out = is_join ? (a_wider ? a_id : b_id) : (a_wider ? b_id : a_id);
        out.nullable = result_nullable;
        return out;
    }
    if (is_callable(a_id) && is_callable(b_id) && a_id.args.size() == b_id.args.size() && !a_id.args.empty()) {
        TypeId out = a_id;
        out.args.clear();
        for (size_t i = 0; i + 1 < a_id.args.size(); ++i) {
            std::optional<TypeId> p = combine_type_id(a_id.args[i], b_id.args[i], lookup, !is_join, depth + 1);
            if (!p.has_value()) return std::nullopt;
            out.args.push_back(*p);
        }
        std::optional<TypeId> ret = combine_type_id(a_id.args.back(), b_id.args.back(), lookup, is_join, depth + 1);
        if (!ret.has_value()) return std::nullopt;
        out.args.push_back(*ret);
        out.nullable = result_nullable;
        return out;
    }
    if ((is_fixed_tuple(a_id) && is_fixed_tuple(b_id) && a_id.args.size() == b_id.args.size()) ||
        (is_var_tuple(a_id) && is_var_tuple(b_id) && a_id.args.size() == 1 && b_id.args.size() == 1)) {
        TypeId out = a_id;
        out.args.clear();
        for (size_t i = 0; i < a_id.args.size(); ++i) {
            std::optional<TypeId> e = combine_type_id(a_id.args[i], b_id.args[i], lookup, is_join, depth + 1);
            if (!e.has_value()) return std::nullopt;
            out.args.push_back(*e);
        }
        out.nullable = result_nullable;
        return out;
    }
    if (same_class_id(a_id, b_id) && !a_id.args.empty()) {
        const ClassInterface* iface = lookup_class_or_builtin(lookup, a_id);
        if (iface != nullptr && iface->type_params.size() == a_id.args.size() &&
            iface->type_params.size() == b_id.args.size()) {
            TypeId out = a_id;
            bool ok = true;
            for (size_t i = 0; i < iface->type_params.size() && ok; ++i) {
                if (a_id.args[i] == b_id.args[i]) continue;
                Variance v = iface->type_params[i].variance;
                if (v == Variance::Invariant) {
                    ok = false;
                    break;
                }
                if (v == Variance::Bivariant) {
                    // No member observes this slot, so neither operand's own value at it is
                    // evidence of anything -- there is no sign to flip, unlike a real co/
                    // contravariant slot. Order-independent rule (generic-variance.md §4): a
                    // join tries the operands' own join and falls back to `object` (always
                    // sound -- nothing reads through this slot anyway); a meet tries the
                    // operands' own meet and fails outright if even that has no sound answer
                    // (a meet has no safe "wider" fallback the way `object` is for a join).
                    std::optional<TypeId> slot = combine_type_id(a_id.args[i], b_id.args[i], lookup, is_join, depth + 1);
                    if (slot.has_value()) {
                        out.args[i] = *slot;
                    } else if (is_join) {
                        out.args[i] = bare_object_id();
                    } else {
                        ok = false;
                        break;
                    }
                    continue;
                }
                bool slot_is_join = (v == Variance::Covariant) ? is_join : !is_join;
                std::optional<TypeId> slot =
                    combine_type_id(a_id.args[i], b_id.args[i], lookup, slot_is_join, depth + 1);
                if (!slot.has_value()) {
                    ok = false;
                    break;
                }
                out.args[i] = *slot;
            }
            if (ok) {
                out.nullable = result_nullable;
                return out;
            }
            // An invariant-slot mismatch or an unsound recursion for the same
            // class falls through to the different-classes handling below
            // (still sound: e.g. two Invariant-slot-mismatched instantiations
            // of the same G at least share G itself as a common ancestor).
        }
    }
    // Different classes (or the same generic class whose own per-slot
    // combination above failed): a value type only ever relates to itself,
    // so boxing to `object` is the sole sound join and there is no sound
    // meet at all.
    if (is_value_type_id(a_id, lookup) || is_value_type_id(b_id, lookup)) {
        if (!is_join) return std::nullopt;
        TypeId out = bare_object_id();
        out.nullable = result_nullable;
        return out;
    }
    if (!is_join) {
        if (class_derives_from(lookup, a_id, b_id)) {
            TypeId out = a_id;
            out.nullable = result_nullable;
            return out;
        }
        if (class_derives_from(lookup, b_id, a_id)) {
            TypeId out = b_id;
            out.nullable = result_nullable;
            return out;
        }
        return std::nullopt;
    }
    // join: nearest common ancestor by walking each side's own
    // single-inheritance reference-base chain, falling back to the
    // universal `object` base every reference class has.
    std::vector<TypeId> chain_a = ancestor_chain(lookup, a_id);
    std::vector<TypeId> chain_b = ancestor_chain(lookup, b_id);
    for (const TypeId& cand : chain_a) {
        for (const TypeId& other : chain_b) {
            if (same_class_id(cand, other)) {
                TypeId out = cand;
                out.nullable = result_nullable;
                return out;
            }
        }
    }
    // No shared Reference-chain ancestor: a shared interface (`list[T]` and `_Iterable[T]`) still beats `object`.
    for (const TypeId& cand : all_ancestors(lookup, a_id)) {
        for (const TypeId& other : all_ancestors(lookup, b_id)) {
            if (!same_class_id(cand, other) || cand.name == "object") continue;
            TypeId out = cand;
            if (!(cand == other)) {
                // Same generic ancestor, different arguments: combine slot-wise unless that is the pair we started from.
                if (cand == a_id && other == b_id) continue;
                std::optional<TypeId> slot = combine_type_id(cand, other, lookup, true, depth + 1);
                if (!slot.has_value()) continue;
                out = *slot;
            }
            out.nullable = result_nullable;
            return out;
        }
    }
    TypeId out = bare_object_id();
    out.nullable = result_nullable;
    return out;
}

ResolvedType make_resolved(const TypeId& id, const ClassLookup& lookup) {
    ResolvedType out;
    out.id = id;
    out.nullable = id.nullable;
    if (is_numeric_primitive_name(id)) {
        out.category = TypeCategory::Value;
    } else if (const ClassInterface* ci = lookup_class_or_builtin(lookup, id)) {
        out.category = ci->category;
    } else {
        out.category = TypeCategory::Reference;
    }
    return out;
}

}  // namespace

std::optional<ResolvedType> join_types(const ResolvedType& a, const ResolvedType& b, const ClassLookup& lookup) {
    std::optional<TypeId> id = combine_type_id(a.id, b.id, lookup, /*is_join=*/true, 0);
    if (!id.has_value()) return std::nullopt;
    return make_resolved(*id, lookup);
}

std::optional<ResolvedType> meet_types(const ResolvedType& a, const ResolvedType& b, const ClassLookup& lookup) {
    std::optional<TypeId> id = combine_type_id(a.id, b.id, lookup, /*is_join=*/false, 0);
    if (!id.has_value()) return std::nullopt;
    return make_resolved(*id, lookup);
}

namespace {

// Finds `name` by walking `ci`'s own methods, then recursing into its base chain --
// mirrors emit_header.cpp's find_method_recursive (codegen layer, AnnotationContext-keyed)
// closely enough to answer the same question this file needs: sema's own ClassLookup-keyed
// counterpart, used only by generator_view_forwardable below.
const ResolvedFunction* find_method_in_chain(const ClassInterface& ci, const std::string& name,
                                             const ClassLookup& lookup, std::set<std::string>& visited) {
    if (!visited.insert(canonical_type_id(ci.id)).second) return nullptr;
    for (const ResolvedFunction& m : ci.methods) {
        if (m.name == name) return &m;
    }
    for (const ResolvedBase& b : ci.bases) {
        if (const ClassInterface* bci = lookup_class_or_builtin(lookup, b.id)) {
            if (const ResolvedFunction* found = find_method_in_chain(*bci, name, lookup, visited)) return found;
        }
    }
    return nullptr;
}

// A generator-shaped method `m`, declared on `declaring_ci`, is the one generator shape a
// variance view can forward: it must itself hide (override) some base's own same-named
// method whose declared return resolves to the real `_Iterator[T]` interface (builtins.py) --
// exactly the shape emit_header.cpp's generator_hides_base_method/generator_adapter_
// applicable license their own real, Ref-returning virtual adapter override for (emit_
// generator_adapter). A bare generator method with no such base has only the raw coroutine
// (`NatPy::rt::GeneratorImpl<T>`) as its own virtual slot, which has no view-adapter form.
bool generator_view_forwardable(const ClassInterface& declaring_ci, const ResolvedFunction& m,
                                const ClassLookup& lookup) {
    for (const ResolvedBase& b : declaring_ci.bases) {
        const ClassInterface* bci = lookup_class_or_builtin(lookup, b.id);
        if (bci == nullptr) continue;
        std::set<std::string> visited;
        const ResolvedFunction* base_m = find_method_in_chain(*bci, m.name, lookup, visited);
        if (base_m == nullptr) continue;
        return base_m->return_type.id.module == "builtins" && base_m->return_type.id.name == "_Iterator";
    }
    return false;
}

// Whether `m` (declared on `declaring_ci`) is a real virtual-dispatch target at all -- kept in
// lockstep with emit_header.cpp's own view_forwardable_method skip criteria (never __init__/
// __del__ or static/classmethod, which have their own view-forwarding exclusion reasons; the
// @final-or-own-type-params half is the shared is_virtual_for_variance predicate above).
bool is_view_relevant_member(const ResolvedFunction& m) {
    if (m.name == "__init__" || m.name == "__del__") return false;
    if (m.is_static || m.is_classmethod) return false;
    return is_virtual_for_variance(m);
}

}  // namespace

std::optional<std::string> view_ineligibility_reason(const ClassInterface& g, const ClassLookup& lookup) {
    if (g.type_params.empty()) {
        return "'" + g.name + "' is not generic (has no bracketed type parameters), so no variance view can be "
                              "synthesized for it";
    }
    std::set<std::string> visited;
    std::vector<const ClassInterface*> stack{&g};
    while (!stack.empty()) {
        const ClassInterface* ci = stack.back();
        stack.pop_back();
        std::string key = canonical_type_id(ci->id);
        if (!visited.insert(key).second) continue;
        if (!ci->fields.empty()) {
            return "'" + g.name + "' cannot get a variance view: '" + ci->name + "' (" +
                   (ci == &g ? std::string("itself") : std::string("a base of it")) +
                   ") declares an instance field, which forces invariance for any type parameter it exposes";
        }
        if (!ci->cpp_includes.empty()) {
            return "'" + g.name + "' cannot get a variance view: '" + ci->name + "' (" +
                   (ci == &g ? std::string("itself") : std::string("a base of it")) +
                   ") has an opaque @__cpp_include__ base, so a view has no hand-written C++ counterpart to "
                   "subclass";
        }
        if (ci == &g && ci->is_final) {
            return "'" + g.name + "' is @final, so no view subclass can be synthesized for it";
        }
        // Every virtual member `ci` itself declares must be a shape emit_header.cpp's
        // emit_variance_view actually knows how to forward -- kept in lockstep with that
        // file's own view_forwardable_method: `**kwargs` has no view-forwarding shape at all
        // (its per-item conversion would need a dict-keyed rebuild this compiler doesn't yet
        // generate for a view), and a generator method is forwardable only through the real
        // `_Iterator`-returning adapter override, never the raw coroutine slot.
        for (const ResolvedFunction& m : ci->methods) {
            if (m.dispatches) {
                return "'" + g.name + "' cannot get a variance view: '" + ci->name + "." + m.name +
                       "' is a generic method its subclasses override, which a view does not forward";
            }
            if (!is_view_relevant_member(m)) continue;
            for (const ResolvedParam& p : m.params) {
                if (p.kind == natpy::frontend::ParamKind::KwArg) {
                    return "'" + g.name + "' cannot get a variance view: '" + ci->name + "." + m.name + "' (" +
                           (ci == &g ? std::string("declared on it") : std::string("declared on a base of it")) +
                           ") has a `**kwargs` parameter, which a variance view cannot forward";
                }
            }
            if (m.is_generator && !generator_view_forwardable(*ci, m, lookup)) {
                return "'" + g.name + "' cannot get a variance view: '" + ci->name + "." + m.name + "' (" +
                       (ci == &g ? std::string("declared on it") : std::string("declared on a base of it")) +
                       ") is a generator method that doesn't override an `Iterator`-returning base method, so it "
                       "has no view-forwardable adapter slot";
            }
        }
        for (const ResolvedBase& b : ci->bases) {
            if (const ClassInterface* bci = lookup_class_or_builtin(lookup, b.id)) stack.push_back(bci);
        }
    }
    return std::nullopt;
}

}  // namespace natpy::sema
