#include "variance.h"

#include <algorithm>
#include <set>
#include <utility>

#include "../frontend/desugar_async.h"

namespace natpy::sema {

bool is_virtual_for_variance(const ResolvedFunction& m) { return !m.is_final && m.type_params.empty(); }

Variance variance_meet(Variance a, Variance b) {
    return a == Variance::Bivariant || a == b ? b : Variance::Invariant;
}

Variance multiply_position(Variance pos, Variance slot_variance) {
    if (pos == Variance::Invariant || slot_variance == Variance::Invariant) return Variance::Invariant;
    if (slot_variance != Variance::Contravariant) return pos;  // Bivariant has no observer: its sign is moot
    return pos == Variance::Covariant ? Variance::Contravariant : Variance::Covariant;
}

namespace {

bool is_fixed_tuple(const TypeId& id) { return id.module.empty() && id.name == "tuple"; }
bool is_var_tuple(const TypeId& id) { return id.module == "builtins" && id.name == "_VarTuple"; }
bool is_callable(const TypeId& id) { return id.module.empty() && id.name == "Callable"; }
bool same_class_id(const TypeId& a, const TypeId& b) { return a.module == b.module && a.name == b.name; }

// Whether argument `i` of `id`, a compiler-native shape with no ClassInterface, is contravariant: a `Callable`'s
// parameters are, its result (the last argument) and a tuple's elements are covariant (mypy's own rule; tuple.md).
bool is_contravariant_slot(const TypeId& id, size_t i) { return is_callable(id) && i + 1 < id.args.size(); }

void walk_type_id(const TypeId& id, const std::string& param_name, Variance pos, Variance& acc, const ClassLookup& lookup,
                  const VarianceWorkingLookup& working_lookup) {
    if (id.is_type_param) {
        if (id.name == param_name) acc = variance_meet(acc, pos);
        return;
    }
    const bool native_shape = is_callable(id) || is_fixed_tuple(id);
    const ClassInterface* nested = native_shape ? nullptr : lookup(id);
    // The fixed point's answer so far comes before the stored variance, which it has not written yet.
    const std::vector<Variance>* working_slots = working_lookup ? working_lookup(id) : nullptr;
    for (size_t i = 0; i < id.args.size(); ++i) {
        Variance slot = Variance::Invariant;  // an opaque class's: the safe one
        if (id.module == natpy::frontend::kAsyncModule && id.name == "_Coroutine") {
            slot = Variance::Covariant;  // an `await` of the method that returns it gives a `T`
        } else if (native_shape) {
            slot = is_contravariant_slot(id, i) ? Variance::Contravariant : Variance::Covariant;
        } else if (working_slots != nullptr) {
            slot = (*working_slots)[i];
        } else if (nested != nullptr) {
            slot = nested->type_params[i].variance;
        }
        if (slot == Variance::Bivariant) continue;  // nothing observes it, as far as this pass knows
        walk_type_id(id.args[i], param_name, multiply_position(pos, slot), acc, lookup, working_lookup);
    }
}

}  // namespace

void walk_type(const ResolvedType& t, const std::string& param_name, Variance root_pos, Variance& acc,
               const ClassLookup& lookup, const VarianceWorkingLookup& working_lookup) {
    walk_type_id(t.id, param_name, root_pos, acc, lookup, working_lookup);
}

namespace {

bool is_numeric_primitive_name(const TypeId& id) {
    return id.module.empty() && (id.name == "int" || id.name == "float" || id.name == "bool");
}

bool is_bare_object(const TypeId& id) {
    return id.module.empty() && id.name == "object";
}

// True iff `from_id` is a value type (a native scalar or a `@value_type`
// class) -- generic-variance.md §4.1's other sound covariant-slot relation
// alongside a reference-type upcast: a value has no subtype relation to any
// reference class (no ClassInterface base chain to walk), but can always be
// soundly boxed into `object`.
bool is_value_type_id(const TypeId& id, const ClassLookup& lookup) {
    if (is_numeric_primitive_name(id)) return true;
    const ClassInterface* ci = lookup(id);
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
    const ClassInterface* ci = lookup(derived);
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

std::optional<TypeId> find_base_instantiation_impl(const ClassLookup& lookup, const TypeId& derived,
                                                    const std::string& base_module, const std::string& base_name,
                                                    std::set<std::string>& visited) {
    if (derived.module == base_module && derived.name == base_name) return derived;
    std::string key = canonical_type_id(derived);
    if (visited.count(key) != 0) return std::nullopt;
    visited.insert(key);
    const ClassInterface* ci = lookup(derived);
    if (ci == nullptr) return std::nullopt;
    for (const ResolvedBase& b : ci->bases) {
        TypeId substituted_base = substitute_type_params(b.id, ci->type_params, derived.args);
        if (std::optional<TypeId> found =
                find_base_instantiation_impl(lookup, substituted_base, base_module, base_name, visited)) {
            return found;
        }
    }
    return std::nullopt;
}

}  // namespace

std::optional<TypeId> erased_enum_value(const ClassLookup& lookup, const TypeId& id) {
    if (id.is_type_param || id.module.empty() || !id.args.empty()) return std::nullopt;
    const ClassInterface* ci = lookup(id);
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
    // `class A(Sink[Sink[A]])` is a `Sink[A]` only if it is one: such a question has no answer, so it is no conversion.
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
                if (via_bound.has_value()) return ConversionPlan{true, via_bound->views_needed};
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
    const bool structural = is_fixed_tuple(from_id) || is_var_tuple(from_id) || is_callable(from_id);
    if (structural && same_class_id(from_id, to_id) && from_id.args.size() == to_id.args.size()) {
        ConversionPlan plan{needs_lift, {}};
        for (size_t i = 0; i < from_id.args.size(); ++i) {
            const TypeId& have = from_id.args[i];
            const TypeId& want = to_id.args[i];
            // The target's own parameter type must reach the source's.
            std::optional<ConversionPlan> slot = is_contravariant_slot(from_id, i)
                                                     ? plan_conversion(want, have, lookup, bound_lookup, depth + 1)
                                                     : plan_conversion(have, want, lookup, bound_lookup, depth + 1);
            if (!slot.has_value()) return std::nullopt;
            plan.needs_runtime_work = plan.needs_runtime_work || slot->needs_runtime_work || have != want;
            merge_views(plan, *slot);
        }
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
    const ClassInterface* iface = lookup(to_id);
    if (!matching.has_value() || iface == nullptr) return std::nullopt;
    if (matching->args.size() != to_id.args.size()) return std::nullopt;  // a bare `list`, whose elements nothing says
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

bool sequence_value_is(const TypeId& have, const TypeId& target, const ClassLookup& lookup) {
    const bool range = !is_fixed_tuple(have);
    if (same_class_id(have, target)) return target.args.empty() || target.args == have.args;
    const std::vector<TypeId> items = range ? std::vector<TypeId>{TypeId{"", "int", {}}} : have.args;
    const TypeId declared{"builtins", range ? "_RangeSequence" : "_VarTuple", {}};
    return find_base_instantiation(lookup, declared, target.module, target.name).has_value() &&
           std::all_of(target.args.begin(), target.args.end(), [&](const TypeId& arg) {
               return std::all_of(items.begin(), items.end(),
                                  [&](const TypeId& item) { return plan_conversion(item, arg, lookup).has_value(); });
           });
}

bool tuple_handle_converts(const TypeId& have, const TypeId& want, const ClassLookup& lookup) {
    if (have.nullable || want.nullable || is_callable(have)) return true;
    const std::optional<TypeId> base = find_base_instantiation(lookup, have, want.module, want.name);
    return base.has_value() && base->args != want.args;
}

std::optional<ConversionPlan> plan_conversion(const ResolvedType& from, const ResolvedType& to,
                                              const ClassLookup& lookup, const TypeParamBoundLookup& bound_lookup) {
    return plan_conversion(from.id, to.id, lookup, bound_lookup);
}

namespace {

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
    TypeId cur = id;
    cur.nullable = false;
    for (;;) {
        chain.push_back(cur);
        const ClassInterface* ci = lookup(cur);
        if (ci == nullptr) return chain;
        auto primary = std::find_if(ci->bases.begin(), ci->bases.end(),
                                    [](const ResolvedBase& b) { return b.category == TypeCategory::Reference; });
        if (primary == ci->bases.end()) return chain;
        cur = substitute_type_params(primary->id, ci->type_params, cur.args);
        cur.nullable = false;
    }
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
        const ClassInterface* ci = lookup(cur);
        if (ci == nullptr) continue;
        for (const ResolvedBase& b : ci->bases) {
            TypeId next = substitute_type_params(b.id, ci->type_params, cur.args);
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
// `searching` holds the pairs of classes whose common ancestor is being looked for: `class A(Cmp[A])` and
// `class B(Cmp[B])` meet in `Cmp` of their own join, which is then `object`.
std::optional<TypeId> combine_type_id(const TypeId& a, const TypeId& b, const ClassLookup& lookup, bool is_join,
                                      std::set<std::pair<std::string, std::string>>& searching) {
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
    const bool same_shape = same_class_id(a_id, b_id) && a_id.args.size() == b_id.args.size();
    const bool structural = is_fixed_tuple(a_id) || is_var_tuple(a_id) || is_callable(a_id);
    const ClassInterface* iface = same_shape && !structural ? lookup(a_id) : nullptr;
    if (same_shape && (structural || iface != nullptr)) {
        TypeId out = a_id;
        out.nullable = result_nullable;
        bool ok = true;
        for (size_t i = 0; i < out.args.size() && ok; ++i) {
            const TypeId& x = a_id.args[i];
            const TypeId& y = b_id.args[i];
            if (x == y) continue;
            const Variance v = iface != nullptr                    ? iface->type_params[i].variance
                               : is_contravariant_slot(a_id, i) ? Variance::Contravariant
                                                                  : Variance::Covariant;
            std::optional<TypeId> slot;
            if (v != Variance::Invariant) {
                slot = combine_type_id(x, y, lookup, v == Variance::Contravariant ? !is_join : is_join, searching);
                // Nothing reads through a phantom slot, so `object` is sound where the operands have no join.
                if (!slot.has_value() && v == Variance::Bivariant && is_join) slot = bare_object_id();
            }
            ok = slot.has_value();
            if (ok) out.args[i] = *slot;
        }
        if (ok) return out;
        // Two instantiations of one class still have a base in common, below; two tuples or callables have none.
        if (structural) return std::nullopt;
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
    // join: the nearest ancestor the primary bases share, then an interface (`list[T]` and `_Iterable[T]`), then `object`.
    TypeId out = bare_object_id();
    const std::pair<std::string, std::string> classes{a_id.module + "." + a_id.name, b_id.module + "." + b_id.name};
    if (searching.insert(classes).second) {
        const auto shared = [&](const std::vector<TypeId>& of_a, const std::vector<TypeId>& of_b) {
            for (const TypeId& cand : of_a) {
                for (const TypeId& other : of_b) {
                    // Two instantiations of one class meet slot by slot; the pair at hand did not, above.
                    if (!same_class_id(cand, other) || (cand == a_id && other == b_id)) continue;
                    out = *combine_type_id(cand, other, lookup, /*is_join=*/true, searching);
                    if (!is_bare_object(out)) return true;
                }
            }
            return false;
        };
        if (!shared(ancestor_chain(lookup, a_id), ancestor_chain(lookup, b_id))) {
            shared(all_ancestors(lookup, a_id), all_ancestors(lookup, b_id));
        }
        searching.erase(classes);
    }
    out.nullable = result_nullable;
    return out;
}

ResolvedType make_resolved(const TypeId& id, const ClassLookup& lookup) {
    ResolvedType out;
    out.id = id;
    out.nullable = id.nullable;
    if (is_numeric_primitive_name(id)) {
        out.category = TypeCategory::Value;
    } else if (const ClassInterface* ci = lookup(id)) {
        out.category = ci->category;
    } else {
        out.category = TypeCategory::Reference;
    }
    return out;
}

}  // namespace

std::optional<ResolvedType> join_types(const ResolvedType& a, const ResolvedType& b, const ClassLookup& lookup) {
    std::set<std::pair<std::string, std::string>> searching;
    std::optional<TypeId> id = combine_type_id(a.id, b.id, lookup, /*is_join=*/true, searching);
    if (!id.has_value()) return std::nullopt;
    return make_resolved(*id, lookup);
}

std::optional<ResolvedType> meet_types(const ResolvedType& a, const ResolvedType& b, const ClassLookup& lookup) {
    std::set<std::pair<std::string, std::string>> searching;
    std::optional<TypeId> id = combine_type_id(a.id, b.id, lookup, /*is_join=*/false, searching);
    if (!id.has_value()) return std::nullopt;
    return make_resolved(*id, lookup);
}

namespace {

// A generator method `m` of `ci` can be forwarded by a variance view when it overrides a method that is no generator: it is
// then reached through the adapter that fills the base's slot (emit_header.cpp's emit_generator_adapter). Any other has
// only the raw coroutine as its virtual slot, which has no view-adapter form.
bool generator_view_forwardable(const ClassInterface& ci, const ResolvedFunction& m, const ClassLookup& lookup) {
    for (const TypeId& id : all_ancestors(lookup, ci.id)) {
        const ClassInterface* ancestor = lookup(id);
        if (ancestor == nullptr) continue;
        for (const ResolvedFunction& slot : ancestor->methods) {
            if (slot.name == m.name && !slot.is_generator) return true;
        }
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
            if (const ClassInterface* bci = lookup(b.id)) stack.push_back(bci);
        }
    }
    return std::nullopt;
}

}  // namespace natpy::sema
