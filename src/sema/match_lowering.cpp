#include "match_lowering.h"

#include <algorithm>
#include <memory>
#include <optional>
#include <set>
#include <utility>
#include <vector>

#include "../frontend/ast_build.h"

namespace natpy::sema {

namespace {

using natpy::diagnostics::DiagnosticSink;
using natpy::diagnostics::Severity;
using natpy::diagnostics::SourceSpan;
using natpy::diagnostics::Stage;
using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::frontend::captured_name;
using natpy::frontend::clone_ast_node;
using natpy::frontend::for_each_child;
using natpy::frontend::for_each_child_value;
using natpy::frontend::NameBinding;
using namespace natpy::frontend::ast_build;

constexpr const char* kSubjectPrefix = "__natpy_subject";
constexpr const char* kPlacePrefix = "__natpy_part";
// Between a captured name and the number of its case (rename_captures).
constexpr const char* kCaseSuffix = "__natpy_case";

std::string id_of(const AstNode& n) { return n.string_field("id").value_or(""); }

AstNode with_role(AstNode node, const char* role) {
    node.set_field(kMatchField, AstValue(std::string(role)));
    return node;
}

// `a.b.c`; "" for any other expression.
std::string dotted_text(const AstNode& n) {
    if (n.kind() == "Name") return id_of(n);
    if (n.kind() != "Attribute") return "";
    const std::string base = dotted_text(n.node("value"));
    return base.empty() ? "" : base + "." + n.string_field("attr").value_or("");
}

// Every field that holds a variable's name, wherever `n` holds one.
template <typename Visit>
void for_each_name_field(AstNode& n, Visit&& visit) {
    const std::string& k = n.kind();
    const char* field = k == "Name"                                                               ? "id"
                        : k == "arg"                                                              ? "arg"
                        : k == "MatchMapping"                                                     ? "rest"
                        : k == "FunctionDef" || k == "ExceptHandler" || k == "MatchAs" || k == "MatchStar" ? "name"
                                                                                                  : nullptr;
    if (field != nullptr) {
        if (AstValue& name = n.field(field); name.is_string()) visit(name);
    } else if (k == "Global" || k == "Nonlocal") {
        for (AstValue& name : n.field("names").as_list_mutable()) visit(name);
    }
    for_each_child_value(n, [&](AstValue& c, const std::string&) { for_each_name_field(c.as_node_mutable(), visit); });
}

using NameCounts = std::map<std::string, int>;
NameCounts count_names(AstNode& n) {
    NameCounts counts;
    for_each_name_field(n, [&](const AstValue& name) { ++counts[name.as_string()]; });
    return counts;
}

void collect_captures(const AstNode& pattern, std::set<std::string>& out) {
    if (const std::optional<std::string> name = captured_name(pattern)) out.insert(*name);
    for_each_child(pattern, [&](const AstNode& c) { collect_captures(c, out); });
}

// Python matches these whatever they hold: `x`, `_`, `(p)`, `p | _`.
bool irrefutable(const AstNode& p) {
    if (p.kind() == "MatchAs") {
        const AstNode* inner = p.child("pattern");
        return inner == nullptr || irrefutable(*inner);
    }
    return p.kind() == "MatchOr" && natpy::frontend::any_child(p, irrefutable);
}

bool is_wildcard(const AstNode& p) { return p.kind() == "MatchAs" && p.child("pattern") == nullptr && !captured_name(p); }

// A test of the class alone: `C()`.
bool is_plain_class_test(const AstNode& p) {
    return p.kind() == "MatchClass" && p.list("patterns").empty() && p.list("kwd_patterns").empty();
}

class Lowering {
public:
    Lowering(const natpy::frontend::ModuleOutline& outline, const ResolvedInterface& own,
             const std::map<std::string, ResolvedInterface>& imports, DiagnosticSink& diagnostics)
        : own_(own), imports_(imports), diagnostics_(diagnostics),
          context_(build_symbol_context(outline, build_external_views(imports))) {}

    bool ok = true;

    void visit(AstNode& n) {
        if (n.kind() != "FunctionDef") {
            for_each_child_value(n, [&](AstValue& c, const std::string&) { visit(c.as_node_mutable()); });
            return;
        }
        Scope scope;
        for_each_child(n.node("args"), [&](const AstNode& a) {
            if (a.kind() == "arg") scope.locals.insert(a.string_field("arg").value_or(""));
        });
        for (const AstNode& s : n.nodes("body")) {
            natpy::frontend::visit_name_bindings(s, /*nested=*/false, [&](NameBinding kind, const std::string& name) {
                (kind == NameBinding::Global ? scope.globals : scope.locals).insert(name);
            });
        }
        rename_captures(n);
        scopes_.push_back(std::move(scope));
        block(n.field("body").as_list_mutable());
        scopes_.pop_back();
    }

private:
    struct Scope {
        std::set<std::string> locals;
        std::set<std::string> globals;
    };
    // One value a pattern looks at: how to read it, and whether that is only the read of a local.
    struct Value {
        std::shared_ptr<const AstNode> read;
        bool local = false;

        AstValue again() const { return AstValue(clone_ast_node(*read)); }
    };
    struct Capture {
        std::string name;
        Value value;
        SourceSpan span;
    };
    // The conditions one pattern makes, in the order they are tested, and the names it binds once all of them held.
    struct Tests {
        std::vector<AstValue> conditions;
        std::vector<Capture> captures;
    };

    const ResolvedInterface& own_;
    const std::map<std::string, ResolvedInterface>& imports_;
    DiagnosticSink& diagnostics_;
    ModuleSymbolContext context_;
    std::vector<Scope> scopes_;
    size_t made_ = 0;
    std::string copy_;    // of the subject of the `match` whose cases are being lowered,
    std::string origin_;  // and what it was read from, where narrowing the copy narrows that too

    void error(const SourceSpan& span, const std::string& message) {
        diagnostics_.emplace_back(Severity::Error, Stage::Check, message, span);
        ok = false;
    }

    std::string fresh(const char* prefix) { return prefix + std::to_string(made_++); }

    static Value local(const std::string& name, const SourceSpan& span) {
        return {std::make_shared<const AstNode>(make_name(name, "Load", span)), true};
    }
    static Value computed(AstNode read) { return {std::make_shared<const AstNode>(std::move(read)), false}; }

    // Whether `name` is a variable of this function or of one around it, which nothing else can bind meanwhile.
    bool is_local(const std::string& name) const {
        for (auto s = scopes_.rbegin(); s != scopes_.rend(); ++s) {
            if (s->globals.count(name) != 0) return false;
            if (s->locals.count(name) != 0) return true;
        }
        return false;
    }

    // ---- classes ----

    const ClassInterface* find_class(const TypeId& id) const {
        const ResolvedInterface* module = id.module == own_.dotted_name ? &own_ : nullptr;
        if (const auto it = imports_.find(id.module); module == nullptr && it != imports_.end()) module = &it->second;
        if (module == nullptr) return nullptr;
        const auto cls = module->classes.find(id.name);
        return cls != module->classes.end() ? &cls->second : nullptr;
    }
    ClassLookup lookup() const {
        return [this](const TypeId& id) { return find_class(id); };
    }

    // The class a pattern names; nullptr for one without an interface: `int`, an exception of the runtime.
    const ClassInterface* named_class(const AstNode& cls) const {
        const std::string name = id_of(cls);
        if (const ClassInterface* own = find_class(TypeId{own_.dotted_name, name, {}})) return own;
        const auto imported = context_.from_import_aliases.find(name);
        if (imported == context_.from_import_aliases.end()) return nullptr;
        return find_class(TypeId{imported->second.first, imported->second.second, {}});
    }

    // The builtin classes whose one positional sub-pattern is given the object itself.
    static bool takes_itself(const AstNode& cls, const ClassInterface* ci) {
        static const std::set<std::string> kNames = {"bool", "bytearray", "bytes", "dict", "float", "frozenset",
                                                     "int", "list", "set", "str", "tuple"};
        return kNames.count(ci != nullptr ? ci->name : id_of(cls)) != 0 && (ci == nullptr || ci->id.module == "builtins");
    }

    // Whether instances of `ci` have a member `name`; yes where a base has no interface to tell.
    bool has_member(const ClassInterface& ci, const std::string& name) const {
        const auto named = [&](const auto& members) {
            return std::any_of(members.begin(), members.end(), [&](const auto& m) { return m.name == name; });
        };
        if (named(ci.fields) || named(ci.properties) || named(ci.methods) || named(ci.class_vars) ||
            named(ci.class_constants) || (ci.enum_kind != EnumKind::None && (name == "name" || name == "value"))) {
            return true;
        }
        return std::any_of(ci.bases.begin(), ci.bases.end(), [&](const ResolvedBase& b) {
            const ClassInterface* base = find_class(b.id);
            return base == nullptr ? !b.id.module.empty() || b.id.name != "object" : has_member(*base, name);
        });
    }

    // ---- captures of one name in several cases ----

    // Gives a name that several cases capture, and that nothing outside those cases mentions, a name of its own in each
    // (pattern-matching.md §8): `case Num(value)` and `case Var(value)` may then bind different types.
    void rename_captures(AstNode& function) {
        std::map<std::string, std::vector<AstNode*>> cases;  // the outermost cases that bind each name
        find_capturing_cases(function, {}, cases);
        std::erase_if(cases, [](const auto& entry) { return entry.second.size() < 2; });
        if (cases.empty()) return;
        const NameCounts all = count_names(function);
        std::map<const AstNode*, NameCounts> inside;
        for (const auto& [name, binders] : cases) {
            for (AstNode* c : binders) {
                if (inside.count(c) == 0) inside.emplace(c, count_names(*c));
            }
        }
        for (const auto& [name, binders] : cases) {
            int mentions = 0;
            for (const AstNode* c : binders) mentions += inside.at(c).at(name);
            if (mentions != all.at(name)) continue;
            for (size_t i = 1; i < binders.size(); ++i) {
                const std::string renamed = name + kCaseSuffix + std::to_string(i + 1);
                for_each_name_field(*binders[i], [&](AstValue& field) {
                    if (field.as_string() == name) field = AstValue(renamed);
                });
            }
        }
    }

    void find_capturing_cases(AstNode& n, const std::set<std::string>& bound,
                              std::map<std::string, std::vector<AstNode*>>& out) {
        std::set<std::string> inner = bound;
        if (n.kind() == "match_case") {
            std::set<std::string> captures;
            collect_captures(n.node("pattern"), captures);
            for (const std::string& name : captures) {
                if (inner.insert(name).second) out[name].push_back(&n);
            }
        }
        for_each_child_value(n, [&](AstValue& c, const std::string&) {
            AstNode& child = c.as_node_mutable();
            if (child.kind() != "FunctionDef" && child.kind() != "Lambda") find_capturing_cases(child, inner, out);
        });
    }

    // ---- what CPython rejects after parsing ----

    void check_pattern(const AstNode& p, std::set<std::string>& bound) {
        const std::string& k = p.kind();
        if (k == "MatchOr") {
            check_alternatives(p, bound);
            return;
        }
        if (k == "MatchClass") {
            std::set<std::string> seen;
            const std::vector<AstValue>& attrs = p.list("kwd_attrs");
            for (size_t i = 0; i < attrs.size(); ++i) {
                if (seen.insert(attrs[i].as_string()).second) continue;
                error(p.list("kwd_patterns")[i].as_node().span(),
                      "attribute name repeated in class pattern: '" + attrs[i].as_string() + "'");
            }
        } else if (k == "MatchMapping") {
            const std::vector<AstValue>& keys = p.list("keys");
            for (size_t i = 0; i < keys.size(); ++i) {
                if (std::find(keys.begin(), keys.begin() + static_cast<std::ptrdiff_t>(i), keys[i]) ==
                    keys.begin() + static_cast<std::ptrdiff_t>(i)) {
                    continue;
                }
                error(keys[i].as_node().span(), "mapping pattern checks a duplicate key");
            }
        } else if (k == "MatchSequence") {
            int stars = 0;
            for (const AstNode& e : p.nodes("patterns")) {
                if (e.kind() == "MatchStar" && ++stars == 2) error(e.span(), "multiple starred names in a sequence pattern");
            }
        }
        for_each_child(p, [&](const AstNode& c) { check_pattern(c, bound); });
        if (const std::optional<std::string> name = captured_name(p); name.has_value() && !bound.insert(*name).second) {
            error(p.span(), "multiple assignments to name '" + *name + "' in pattern");
        }
    }

    void check_alternatives(const AstNode& p, std::set<std::string>& bound) {
        std::set<std::string> first;
        const std::vector<AstValue>& alternatives = p.list("patterns");
        for (size_t i = 0; i < alternatives.size(); ++i) {
            const AstNode& alternative = alternatives[i].as_node();
            std::set<std::string> captures;
            collect_captures(alternative, captures);
            if (i == 0) first = captures;
            if (captures != first) error(alternative.span(), "alternative patterns bind different names");
            if (i + 1 < alternatives.size()) check_last(alternative, "remaining alternatives");
            std::set<std::string> with_rest = bound;
            check_pattern(alternative, with_rest);
        }
        bound.insert(first.begin(), first.end());
    }

    // `p` matches everything, so nothing after it can run.
    void check_last(const AstNode& p, const std::string& rest) {
        if (!irrefutable(p)) return;
        if (const AstNode* inner = p.child("pattern")) return check_last(*inner, rest);
        if (p.kind() == "MatchOr") return check_last(p.list("patterns").back().as_node(), rest);  // the others are reported already
        const std::optional<std::string> name = captured_name(p);
        error(p.span(), (name.has_value() ? "name capture '" + *name + "'" : std::string("wildcard")) + " makes " + rest +
                            " unreachable");
    }

    // ---- patterns ----

    AstNode builtin_name(const std::string& name, const SourceSpan& span) const {
        AstNode n = make_name(name, "Load", span);
        n.set_field(kMatchBuiltinField, AstValue(true));
        return n;
    }

    void test(Tests& tests, AstNode condition, const char* role) const {
        if (!origin_.empty()) {
            condition.set_field(kMatchCopyField, AstValue(copy_));
            condition.set_field(kMatchOriginField, AstValue(origin_));
        }
        tests.conditions.push_back(node_val(with_role(std::move(condition), role)));
    }

    // `name := value`, a condition that always holds.
    void bind(Tests& tests, const std::string& name, AstValue value, const char* role, const SourceSpan& span) const {
        AstNode walrus("NamedExpr", span);
        walrus.set_field("target", node_val(make_name(name, "Store", span)));
        walrus.set_field("value", std::move(value));
        test(tests, std::move(walrus), role);
    }

    // `value` in a local that the pattern can read as often as it likes.
    Value hold(Tests& tests, const Value& value, const SourceSpan& span) {
        if (value.local) return value;
        return hold_anew(tests, value, span);
    }
    Value hold_anew(Tests& tests, const Value& value, const SourceSpan& span) {
        const std::string name = fresh(kPlacePrefix);
        bind(tests, name, value.again(), match_role::kPlace, span);
        return local(name, span);
    }

    // Adds what `p` tests of `value`, and what it binds.
    void pattern(const AstNode& p, const Value& value, Tests& tests) {
        const std::string& k = p.kind();
        if (k == "MatchValue") {
            test(tests, make_compare(value.again(), "Eq", AstValue(clone_ast_node(p.node("value"))), p.span()),
                 match_role::kValue);
        } else if (k == "MatchSingleton") {
            const AstValue& literal = *p.get("value");
            AstNode constant = make_constant(literal.is_null() ? AstValue() : AstValue(literal.as_bool()), p.span());
            test(tests, make_compare(value.again(), "Is", node_val(std::move(constant)), p.span()),
                 match_role::kSingleton);
        } else if (k == "MatchAs") {
            as_pattern(p, value, tests);
        } else if (k == "MatchOr") {
            or_pattern(p, value, tests);
        } else if (k == "MatchClass") {
            class_pattern(p, value, tests, /*captured=*/false);
        } else if (k == "MatchSequence") {
            sequence_pattern(p, value, tests);
        } else {
            mapping_pattern(p, value, tests);
        }
    }

    void as_pattern(const AstNode& p, const Value& value, Tests& tests) {
        const std::optional<std::string> name = captured_name(p);
        const AstNode* inner = p.child("pattern");
        if (inner == nullptr) {
            if (name.has_value()) tests.captures.push_back({*name, value, p.span()});
            return;
        }
        Value held = hold(tests, value, p.span());
        if (inner->kind() == "MatchClass") {
            held = class_pattern(*inner, held, tests, /*captured=*/true);
        } else {
            pattern(*inner, held, tests);
        }
        tests.captures.push_back({*name, held, p.span()});
    }

    void or_pattern(const AstNode& p, const Value& value, Tests& tests) {
        const std::vector<AstValue>& alternatives = p.list("patterns");
        const Value held = hold(tests, value, p.span());
        if (std::all_of(alternatives.begin(), alternatives.end(),
                        [](const AstValue& a) { return is_plain_class_test(a.as_node()); })) {
            AstNode classes("Tuple", p.span());
            std::vector<AstValue> named;
            for (const AstValue& a : alternatives) named.push_back(AstValue(clone_ast_node(a.as_node().node("cls"))));
            classes.set_field("elts", AstValue(std::move(named)));
            classes.set_field("ctx", node_val(AstNode("Load", p.span())));
            test_class(tests, held, node_val(std::move(classes)), p.span());
            return;
        }
        std::vector<AstValue> any;
        for (const AstValue& a : alternatives) {
            Tests one;
            pattern(a.as_node(), held, one);
            bind_captures(one);
            if (one.conditions.empty()) return;  // `... | _`: the last one, and it takes everything
            any.push_back(all_of(std::move(one.conditions), a.as_node().span()));
        }
        tests.conditions.push_back(node_val(make_boolop("Or", std::move(any), p.span())));
    }

    static AstValue all_of(std::vector<AstValue> conditions, const SourceSpan& span) {
        if (conditions.size() == 1) return std::move(conditions[0]);
        return node_val(make_boolop("And", std::move(conditions), span));
    }

    // Binds what `tests` captured as part of its condition, for the conditions that follow.
    void bind_captures(Tests& tests) const {
        for (const Capture& c : std::exchange(tests.captures, {})) {
            bind(tests, c.name, c.value.again(), match_role::kCapture, c.span);
        }
    }

    void test_class(Tests& tests, const Value& value, AstValue cls, const SourceSpan& span) {
        test(tests, make_call(node_val(builtin_name("isinstance", span)), node_list(value.again(), std::move(cls)), span),
             match_role::kClass);
    }

    // Returns the value read as an instance of the class, when the pattern reads it again or it is `captured`.
    Value class_pattern(const AstNode& p, const Value& value, Tests& tests, bool captured) {
        const AstNode& cls = p.node("cls");
        const ClassInterface* ci = named_class(cls);
        const Value held = hold(tests, value, p.span());
        test_class(tests, held, AstValue(clone_ast_node(cls)), p.span());

        std::vector<std::pair<std::string, const AstNode*>> attributes;  // "": the object itself
        name_positional_patterns(p, cls, ci, attributes);
        const std::vector<AstValue>& names = p.list("kwd_attrs");
        for (size_t i = 0; i < names.size(); ++i) {
            const AstNode& sub = p.list("kwd_patterns")[i].as_node();
            const std::string& name = names[i].as_string();
            const auto by_position = attributes.begin() + static_cast<std::ptrdiff_t>(attributes.size() - i);
            if (std::any_of(attributes.begin(), by_position, [&](const auto& a) { return a.first == name; })) {
                error(sub.span(), "class pattern for '" + id_of(cls) + "' tests the attribute '" + name +
                                      "' twice, by position and by name");
            }
            attributes.emplace_back(name, &sub);
        }
        for (const auto& [name, sub] : attributes) {
            if (ci == nullptr || name.empty() || has_member(*ci, name)) continue;
            error(sub->span(), "'" + ci->name + "' object has no attribute '" + name + "', which this pattern tests");
        }

        const bool reads = std::any_of(attributes.begin(), attributes.end(), [](const auto& a) { return !is_wildcard(*a.second); });
        // A value type is read where it is, instead of copied.
        if ((!reads && !captured) || ci == nullptr || ci->category == TypeCategory::Value) return test_attributes(attributes, held, tests);
        return test_attributes(attributes, hold_anew(tests, held, p.span()), tests);
    }

    Value test_attributes(const std::vector<std::pair<std::string, const AstNode*>>& attributes, const Value& object,
                          Tests& tests) {
        for (const auto& [name, sub] : attributes) {
            if (is_wildcard(*sub)) continue;
            const SourceSpan& span = sub->span();
            pattern(*sub, name.empty() ? object : computed(make_attribute(object.again(), name, "Load", span)), tests);
        }
        return object;
    }

    void name_positional_patterns(const AstNode& p, const AstNode& cls, const ClassInterface* ci,
                                  std::vector<std::pair<std::string, const AstNode*>>& out) {
        const std::vector<AstValue>& positional = p.list("patterns");
        if (positional.empty()) return;
        std::vector<std::string> names;
        if (takes_itself(cls, ci)) {
            names.emplace_back();
        } else if (ci != nullptr) {
            const std::optional<std::vector<std::string>> declared = class_match_args(*ci, lookup());
            if (!declared.has_value()) {
                error(positional[0].as_node().span(),
                      "'" + ci->name + "' takes no positional sub-patterns: it is no dataclass and declares no '__match_args__' -- "
                      "name the attributes, e.g. '" + ci->name + "(x=...)' (pattern-matching.md §6)");
                return;
            }
            names = *declared;
        }
        if (positional.size() > names.size()) {
            error(positional[names.size()].as_node().span(),
                  "'" + id_of(cls) + "' accepts " + std::to_string(names.size()) + " positional sub-pattern" +
                      (names.size() == 1 ? "" : "s") + " (" + std::to_string(positional.size()) + " given)");
            return;
        }
        for (size_t i = 0; i < positional.size(); ++i) out.emplace_back(names[i], &positional[i].as_node());
    }

    AstNode length_test(const Value& value, const char* op, size_t n, const SourceSpan& span) const {
        AstNode length = make_call(node_val(builtin_name("len", span)), node_list(value.again()), span);
        return make_compare(node_val(std::move(length)), op, node_val(make_constant(AstValue(static_cast<int64_t>(n)), span)), span);
    }

    static AstNode index(size_t i, bool from_end, const SourceSpan& span) {
        AstNode n = make_constant(AstValue(static_cast<int64_t>(i)), span);
        return from_end ? make_unary("USub", node_val(std::move(n)), span) : std::move(n);
    }

    void test_present(Tests& tests, const Value& value, const SourceSpan& span) const {
        test(tests, make_compare(value.again(), "IsNot", node_val(make_constant(AstValue(), span)), span), match_role::kPresent);
    }

    void sequence_pattern(const AstNode& p, const Value& value, Tests& tests) {
        const std::vector<AstValue>& items = p.list("patterns");
        const auto star = std::find_if(items.begin(), items.end(), [](const AstValue& v) { return v.as_node().kind() == "MatchStar"; });
        const bool open = star != items.end();
        const size_t before = static_cast<size_t>(star - items.begin());
        const size_t fixed = items.size() - (open ? 1 : 0);
        const Value held = hold(tests, value, p.span());
        test_present(tests, held, p.span());
        test(tests, length_test(held, open ? "GtE" : "Eq", fixed, p.span()), match_role::kLength);
        for (size_t i = 0; i < items.size(); ++i) {
            const AstNode& item = items[i].as_node();
            const SourceSpan& span = item.span();
            if (item.kind() == "MatchStar") {
                if (!captured_name(item)) continue;
                AstNode slice("Slice", span);
                slice.set_field("lower", i == 0 ? AstValue() : node_val(index(i, false, span)));
                slice.set_field("upper", i == fixed ? AstValue() : node_val(index(fixed - i, true, span)));
                slice.set_field("step", AstValue());
                AstNode middle = make_subscript(held.again(), node_val(std::move(slice)), span);
                tests.captures.push_back(
                    {*captured_name(item),
                     computed(make_call(node_val(builtin_name("list", span)), node_list(node_val(std::move(middle))), span)), span});
            } else if (!is_wildcard(item)) {
                const bool from_end = i > before;
                AstNode at = index(from_end ? items.size() - i : i, from_end, span);
                pattern(item, computed(with_role(make_subscript(held.again(), node_val(std::move(at)), span), match_role::kElement)),
                        tests);
            }
        }
    }

    void mapping_pattern(const AstNode& p, const Value& value, Tests& tests) {
        const std::vector<AstValue>& keys = p.list("keys");
        const Value held = hold(tests, value, p.span());
        test_present(tests, held, p.span());
        test(tests, length_test(held, "GtE", 0, p.span()), match_role::kMapping);
        for (size_t i = 0; i < keys.size(); ++i) {
            const AstNode& key = keys[i].as_node();
            const AstNode& sub = p.list("patterns")[i].as_node();
            test(tests, make_compare(AstValue(clone_ast_node(key)), "In", held.again(), key.span()), match_role::kKey);
            if (is_wildcard(sub)) continue;
            // Held at once, so that the search for the key finds the value too.
            AstNode item = with_role(make_subscript(held.again(), AstValue(clone_ast_node(key)), sub.span()), match_role::kItem);
            pattern(sub, hold_anew(tests, computed(std::move(item)), sub.span()), tests);
        }
        if (const std::optional<std::string> rest = captured_name(p)) {
            tests.captures.push_back({*rest, computed(rest_of_mapping(keys, held, p.span())), p.span()});
        }
    }

    // `{k: v for k, v in subject.items() if k != key ...}`
    AstNode rest_of_mapping(const std::vector<AstValue>& keys, const Value& mapping, const SourceSpan& span) {
        const std::string k = fresh(kPlacePrefix);
        const std::string v = fresh(kPlacePrefix);
        AstNode target("Tuple", span);
        target.set_field("elts", AstValue(node_list(node_val(make_name(k, "Store", span)), node_val(make_name(v, "Store", span)))));
        target.set_field("ctx", node_val(AstNode("Store", span)));
        std::vector<AstValue> others;
        for (const AstValue& key : keys) {
            others.push_back(node_val(make_compare(node_val(make_name(k, "Load", span)), "NotEq",
                                                   AstValue(clone_ast_node(key.as_node())), span)));
        }
        AstNode clause("comprehension", span);
        clause.set_field("target", node_val(std::move(target)));
        clause.set_field("iter", node_val(make_call(node_val(make_attribute(mapping.again(), "items", "Load", span)), {}, span)));
        clause.set_field("ifs", AstValue(std::move(others)));
        clause.set_field("is_async", AstValue(int64_t{0}));
        AstNode rest("DictComp", span);
        rest.set_field("key", node_val(make_name(k, "Load", span)));
        rest.set_field("value", node_val(make_name(v, "Load", span)));
        rest.set_field("generators", AstValue(node_list(node_val(std::move(clause)))));
        return rest;
    }

    // ---- statements ----

    void block(std::vector<AstValue>& stmts) {
        std::vector<AstValue> out;
        for (AstValue& value : stmts) {
            AstNode& stmt = value.as_node_mutable();
            if (stmt.kind() == "Match") {
                match_statement(stmt, out);
                continue;
            }
            blocks_of(stmt);
            out.push_back(std::move(value));
        }
        stmts = std::move(out);
    }

    // Every list of statements in `n`, and the functions defined in it.
    void blocks_of(AstNode& n) {
        if (n.kind() == "FunctionDef") {
            visit(n);
            return;
        }
        for (auto& [field, value] : n.fields_mutable()) {
            if (!value.is_list()) continue;
            if (field == "body" || field == "orelse" || field == "finalbody") {
                block(value.as_list_mutable());
            } else if (field == "handlers") {
                for (AstValue& h : value.as_list_mutable()) blocks_of(h.as_node_mutable());
            }
        }
    }

    // What the cases test: one value, or each element of a tuple display, which is then never built.
    struct Subject {
        Value whole;
        std::vector<Value> elements;
        bool split = false;
        std::string origin;
    };

    // Whether the elements of a tuple display with `size` of them serve `p` without the tuple.
    static bool takes_elements(const AstNode& p, size_t size) {
        if (is_wildcard(p)) return true;
        if (p.kind() == "MatchOr") {
            const std::vector<AstValue>& alternatives = p.list("patterns");
            return std::all_of(alternatives.begin(), alternatives.end(),
                               [&](const AstValue& a) { return takes_elements(a.as_node(), size); });
        }
        if (p.kind() != "MatchSequence" || p.list("patterns").size() != size) return false;
        return !natpy::frontend::any_child(p, [](const AstNode& e) { return e.kind() == "MatchStar"; });
    }

    void element_patterns(const AstNode& p, const std::vector<Value>& elements, Tests& tests) {
        if (p.kind() == "MatchOr") {
            std::vector<AstValue> any;
            for (const AstNode& a : p.nodes("patterns")) {
                Tests one;
                element_patterns(a, elements, one);
                bind_captures(one);
                if (one.conditions.empty()) return;  // `(_, _)`: the last one, and it takes everything
                any.push_back(all_of(std::move(one.conditions), a.span()));
            }
            tests.conditions.push_back(node_val(make_boolop("Or", std::move(any), p.span())));
            return;
        }
        const std::vector<AstValue>& items = p.list("patterns");  // none in a wildcard
        for (size_t i = 0; i < items.size(); ++i) pattern(items[i].as_node(), elements[i], tests);
    }

    // `expr` as a value the cases can read again and again: a local that no case binds, else a copy made before them.
    Value subject_value(AstValue expr, const std::set<std::string>& bound, std::vector<AstValue>& out) {
        const SourceSpan span = expr.as_node().span();
        const std::string name = id_of(expr.as_node());
        if (!name.empty() && is_local(name) && bound.count(name) == 0) return local(name, span);
        const std::string copy = fresh(kSubjectPrefix);
        out.push_back(node_val(with_role(make_assign(node_val(make_name(copy, "Store", span)), std::move(expr), span), match_role::kSubject)));
        return local(copy, span);
    }

    Subject subject_of(AstNode& match, std::vector<AstValue>& out) {
        std::set<std::string> bound;
        const std::vector<AstValue>& cases = match.list("cases");
        for (const AstValue& c : cases) {
            collect_captures(c.as_node().node("pattern"), bound);
            if (const AstNode* guard = c.as_node().child("guard")) {
                natpy::frontend::visit_name_bindings(*guard, /*nested=*/false,
                                                     [&](NameBinding, const std::string& name) { bound.insert(name); });
            }
        }
        AstValue& expr = match.field("subject");
        Subject subject;
        if (expr.as_node().kind() == "Tuple") {
            std::vector<AstValue>& elements = expr.as_node_mutable().field("elts").as_list_mutable();
            const auto starred = [](const AstValue& e) { return e.as_node().kind() == "Starred"; };
            subject.split = !elements.empty() && std::none_of(elements.begin(), elements.end(), starred) &&
                            std::all_of(cases.begin(), cases.end(), [&](const AstValue& c) {
                                return takes_elements(c.as_node().node("pattern"), elements.size());
                            });
            if (subject.split) {
                // A name that a later element binds is read before that.
                for (const AstValue& e : elements) {
                    natpy::frontend::visit_name_bindings(e.as_node(), /*nested=*/false,
                                                         [&](NameBinding, const std::string& name) { bound.insert(name); });
                }
                for (AstValue& e : elements) subject.elements.push_back(subject_value(std::move(e), bound, out));
                return subject;
            }
        }
        subject.origin = dotted_text(expr.as_node());
        subject.whole = subject_value(std::move(expr), bound, out);
        if (id_of(*subject.whole.read) == subject.origin) subject.origin.clear();
        return subject;
    }

    static bool take_anything(const std::vector<AstValue>& patterns) {
        return std::all_of(patterns.begin(), patterns.end(), [](const AstValue& p) {
            return p.as_node().kind() == "MatchStar" || irrefutable(p.as_node());
        });
    }

    // The values that `p` takes whole; false when it takes others, or only some of the objects it looks at.
    static bool covers(const AstNode& p, std::string& out) {
        if (p.kind() == "MatchSingleton") {
            const AstValue& value = *p.get("value");
            out += value.is_null() ? "None " : value.as_bool() ? "True " : "False ";
            return true;
        }
        if (p.kind() == "MatchValue") {
            const std::string name = dotted_text(p.node("value"));
            out += name + " ";
            return !name.empty();
        }
        if (p.kind() == "MatchAs" && p.child("pattern") != nullptr) return covers(p.node("pattern"), out);
        if (p.kind() == "MatchClass") {
            out += "class:" + dotted_text(p.node("cls")) + " ";
            return take_anything(p.list("patterns")) && take_anything(p.list("kwd_patterns"));
        }
        if (p.kind() == "MatchSequence") {
            const std::vector<AstValue>& items = p.list("patterns");
            const auto starred = [](const AstValue& e) { return e.as_node().kind() == "MatchStar"; };
            const bool open = std::any_of(items.begin(), items.end(), starred);
            out += "items:" + std::to_string(items.size() - (open ? 1 : 0)) + (open ? "+ " : " ");
            return take_anything(items);
        }
        if (p.kind() == "MatchMapping") {
            out += "mapping ";
            return p.list("keys").empty();
        }
        if (p.kind() != "MatchOr") return false;
        const std::vector<AstValue>& alternatives = p.list("patterns");
        return std::all_of(alternatives.begin(), alternatives.end(), [&](const AstValue& a) { return covers(a.as_node(), out); });
    }

    void match_statement(AstNode& match, std::vector<AstValue>& out) {
        std::vector<AstValue>& cases = match.field("cases").as_list_mutable();
        for (size_t i = 0; i < cases.size(); ++i) {
            const AstNode& c = cases[i].as_node();
            std::set<std::string> bound;
            check_pattern(c.node("pattern"), bound);
            if (i + 1 < cases.size() && c.child("guard") == nullptr) check_last(c.node("pattern"), "remaining patterns");
        }
        const Subject subject = subject_of(match, out);
        std::vector<AstValue> rest;  // what runs when no case so far matched
        for (size_t i = cases.size(); i-- > 0;) rest = case_statements(cases[i].as_node_mutable(), subject, i == 0, std::move(rest));
        std::move(rest.begin(), rest.end(), std::back_inserter(out));
    }

    std::vector<AstValue> case_statements(AstNode& c, const Subject& subject, bool first, std::vector<AstValue> rest) {
        const AstNode& p = c.node("pattern");
        const SourceSpan span = p.span();
        Tests tests;
        origin_ = subject.origin;
        copy_ = origin_.empty() ? "" : id_of(*subject.whole.read);
        if (subject.split) {
            element_patterns(p, subject.elements, tests);
        } else {
            pattern(p, subject.whole, tests);
        }
        const bool guarded = c.child("guard") != nullptr;
        if (guarded) {
            bind_captures(tests);
            tests.conditions.push_back(std::move(c.field("guard")));
        }
        std::vector<AstValue> body;
        for (const Capture& capture : tests.captures) {
            body.push_back(node_val(with_role(make_assign(node_val(make_name(capture.name, "Store", capture.span)),
                                                          capture.value.again(), capture.span),
                                              match_role::kCapture)));
        }
        std::vector<AstValue>& written = c.field("body").as_list_mutable();
        block(written);
        std::move(written.begin(), written.end(), std::back_inserter(body));
        if (tests.conditions.empty()) return body;

        AstNode branch = make_if(all_of(std::move(tests.conditions), span), std::move(body), std::move(rest), span);
        branch.set_field(kMatchCaseField, AstValue(subject.split ? std::string() : id_of(*subject.whole.read)));
        if (first) branch.set_field(kMatchFirstField, AstValue(true));
        std::string covered;
        if (!guarded && covers(p, covered)) branch.set_field(kMatchCoversField, AstValue(covered));
        return node_list(node_val(std::move(branch)));
    }
};

}  // namespace

bool is_pattern_place(const std::string& name) { return name.starts_with(kPlacePrefix) || name.starts_with(kSubjectPrefix); }

namespace {

bool holds_match(const AstNode& n) { return n.kind() == "Match" || natpy::frontend::any_child(n, holds_match); }

}  // namespace

std::string match_role_of(const AstNode& node) { return node.string_field(kMatchField).value_or(""); }

bool binds_in_pattern(const AstNode& node) {
    const std::string role = match_role_of(node);
    return role == match_role::kPlace || role == match_role::kCapture;
}

bool read_in_range(const AstNode& subscript, const std::optional<ResolvedType>& base) {
    return match_role_of(subscript) == match_role::kElement && base.has_value() && base->id.module == "builtins" &&
           (base->id.name == "list" || base->id.name == "_VarTuple");
}

bool lower_match_statements(natpy::frontend::ModuleOutline& outline, const ResolvedInterface& own,
                            const std::map<std::string, ResolvedInterface>& imports, DiagnosticSink& diagnostics) {
    if (!holds_match(outline.ast)) return true;
    Lowering lowering(outline, own, imports, diagnostics);
    lowering.visit(outline.ast);
    return lowering.ok;
}

void restore_captured_names(std::string& message) {
    const std::string suffix = kCaseSuffix;
    for (size_t at = message.find(suffix); at != std::string::npos; at = message.find(suffix, at)) {
        size_t end = at + suffix.size();
        while (end < message.size() && message[end] >= '0' && message[end] <= '9') ++end;
        message.erase(at, end - at);
    }
}

}  // namespace natpy::sema
