// header_deps.cpp -- see header_deps.h.
#include "header_deps.h"

#include <algorithm>
#include <cctype>
#include <iterator>

#include "emit_header.h"
#include "type_mapping.h"

namespace natpy::codegen {

using natpy::ir::TypedNode;
using natpy::sema::ClassInterface;
using natpy::sema::ResolvedFunction;
using natpy::sema::ResolvedInterface;
using natpy::sema::ResolvedType;
using natpy::sema::TypeId;

namespace {

using AllInterfaces = std::map<std::string, ResolvedInterface>;

// Modules whose header every generated header needs whole (the implicit `from builtins import ...`; `str`, `list`
// and the other runtime-backed classes are not ordinary classes).
bool always_full(const std::string& module) { return module == "builtins"; }

// The compiler-provided virtual modules (`cython`, `natpy`) have an interface but no generated header.
bool has_generated_header(const std::string& module) {
    return module != "natpy" && module != "cython" && module.rfind("cython.", 0) != 0;
}

bool is_ident_char(char c) { return std::isalnum(static_cast<unsigned char>(c)) != 0 || c == '_'; }

// `NatPy::a::b` -> "a.b" lookup, so a spelled namespace chain resolves to the module it names (the longest chain that
// is a module wins, a module `a.b` shadowing nothing of module `a`'s). The own module maps to "": a chain into it is no
// mention of its package.
using NamespaceMap = std::map<std::string, std::string>;

NamespaceMap build_namespace_map(const AllInterfaces& all, const std::string& own) {
    NamespaceMap map;
    for (const auto& [name, iface] : all) {
        (void)iface;
        map[module_namespace(name)] = name == own ? std::string() : name;
    }
    return map;
}

// The text with comments, string/character literals and preprocessor lines blanked (newlines kept), so the brace and
// statement tracker below never trips over a `{` inside a string or a `//` comment.
std::string sanitize(const std::string& text) {
    std::string out = text;
    const size_t n = text.size();
    size_t i = 0;
    bool line_start = true;
    auto blank = [&](size_t from, size_t to) {
        for (size_t k = from; k < to && k < n; ++k) {
            if (out[k] != '\n') out[k] = ' ';
        }
    };
    while (i < n) {
        const char c = text[i];
        if (c == '\n') {
            line_start = true;
            ++i;
            continue;
        }
        if (line_start && (c == ' ' || c == '\t')) {
            ++i;
            continue;
        }
        if (line_start && c == '#') {
            size_t j = i;
            while (j < n) {
                if (text[j] == '\n') {
                    if (j > 0 && text[j - 1] == '\\') {
                        ++j;
                        continue;
                    }
                    break;
                }
                ++j;
            }
            blank(i, j);
            i = j;
            continue;
        }
        line_start = false;
        if (c == '/' && i + 1 < n && text[i + 1] == '/') {
            size_t j = text.find('\n', i);
            if (j == std::string::npos) j = n;
            blank(i, j);
            i = j;
            continue;
        }
        if (c == '/' && i + 1 < n && text[i + 1] == '*') {
            size_t j = text.find("*/", i + 2);
            j = (j == std::string::npos) ? n : j + 2;
            blank(i, j);
            i = j;
            continue;
        }
        if (c == '"') {
            if (i > 0 && text[i - 1] == 'R') {  // raw string literal R"delim( ... )delim"
                size_t open = text.find('(', i + 1);
                if (open != std::string::npos) {
                    const std::string close = ")" + text.substr(i + 1, open - i - 1) + "\"";
                    size_t j = text.find(close, open);
                    j = (j == std::string::npos) ? n : j + close.size();
                    blank(i, j);
                    i = j;
                    continue;
                }
            }
            size_t j = i + 1;
            while (j < n && text[j] != '"') {
                if (text[j] == '\\') ++j;
                ++j;
            }
            ++j;
            blank(i, j);
            i = j;
            continue;
        }
        if (c == '\'') {
            if (i > 0 && std::isalnum(static_cast<unsigned char>(text[i - 1])) != 0) {  // digit separator
                ++i;
                continue;
            }
            size_t j = i + 1;
            while (j < n && text[j] != '\'') {
                if (text[j] == '\\') ++j;
                ++j;
            }
            ++j;
            blank(i, j);
            i = j;
            continue;
        }
        ++i;
    }
    return out;
}

bool contains_word(const std::string& s, const std::string& word) {
    size_t pos = 0;
    while ((pos = s.find(word, pos)) != std::string::npos) {
        const bool left = pos == 0 || !is_ident_char(s[pos - 1]);
        const size_t end = pos + word.size();
        const bool right = end >= s.size() || !is_ident_char(s[end]);
        if (left && right) return true;
        pos = end;
    }
    return false;
}

std::string trim(const std::string& s) {
    size_t b = 0;
    size_t e = s.size();
    while (b < e && std::isspace(static_cast<unsigned char>(s[b])) != 0) ++b;
    while (e > b && std::isspace(static_cast<unsigned char>(s[e - 1])) != 0) --e;
    return s.substr(b, e - b);
}

struct ModuleAudit {
    bool all_declaration_only = true;
    std::set<std::string> classes;  // classes spelled (in an accepted form) from this module
};

// One `NatPy::a::b::X` chain found in `clean`: where it starts and ends, the module it resolved to and what follows
// the module's namespace.
struct NamespaceChain {
    size_t begin = 0;
    size_t end = 0;
    std::string module;
    std::vector<std::string> rest;
};

std::vector<NamespaceChain> find_chains(const std::string& clean, size_t from, size_t to, const NamespaceMap& map) {
    std::vector<NamespaceChain> out;
    size_t pos = from;
    static const std::string kPrefix = "NatPy::";
    static const std::string kOpens = "namespace ";
    while ((pos = clean.find(kPrefix, pos)) != std::string::npos && pos < to) {
        if (pos > 0 && (is_ident_char(clean[pos - 1]) || clean[pos - 1] == ':')) {
            pos += kPrefix.size();
            continue;
        }
        std::vector<std::string> parts;
        size_t i = pos + kPrefix.size();
        size_t end = i;
        while (i < clean.size()) {
            size_t j = i;
            while (j < clean.size() && is_ident_char(clean[j])) ++j;
            if (j == i) break;
            parts.push_back(clean.substr(i, j - i));
            end = j;
            if (clean.compare(j, 2, "::") == 0) {
                i = j + 2;
            } else {
                break;
            }
        }
        // The longest prefix of the chain that names a module. The last part is a symbol of it, even one with the name of
        // a submodule, except in `namespace NatPy::m {`.
        const bool opens = pos >= kOpens.size() && clean.compare(pos - kOpens.size(), kOpens.size(), kOpens) == 0;
        for (size_t k = parts.size() + (opens ? 1 : 0); k-- > 1;) {
            std::string ns = "NatPy";
            for (size_t p = 0; p < k; ++p) ns += "::" + parts[p];
            auto it = map.find(ns);
            if (it == map.end()) continue;
            if (it->second.empty()) break;
            NamespaceChain chain;
            chain.begin = pos;
            chain.end = end;
            chain.module = it->second;
            chain.rest.assign(parts.begin() + static_cast<std::ptrdiff_t>(k), parts.end());
            out.push_back(std::move(chain));
            break;
        }
        pos = std::max(end, pos + kPrefix.size());
    }
    return out;
}

class HeaderAuditor {
public:
    HeaderAuditor(const std::string& text, const NamespaceMap& map, const AllInterfaces& all)
        : clean_(sanitize(text)), map_(map), all_(all) {}

    std::map<std::string, ModuleAudit> run() {
        const size_t n = clean_.size();
        std::vector<ScopeKind> stack;
        std::vector<bool> brace_in_parens;
        size_t stmt_start = 0;
        int paren = 0;
        int undeclared_scopes = 0;  // scopes on the stack that are not a namespace or a plain `class` body
        for (size_t i = 0; i < n; ++i) {
            const char c = clean_[i];
            if (c == '(') {
                ++paren;
            } else if (c == ')') {
                if (paren > 0) --paren;
            } else if (c == ';') {
                if (paren == 0) {
                    analyze(stmt_start, i, ';', undeclared_scopes == 0);
                    stmt_start = i + 1;
                }
            } else if (c == '{') {
                if (paren > 0) {  // a lambda or braced initializer inside a parameter list
                    stack.push_back(ScopeKind::Other);
                    brace_in_parens.push_back(true);
                    ++undeclared_scopes;
                    continue;
                }
                analyze(stmt_start, i, '{', false);
                const ScopeKind kind = classify(clean_.substr(stmt_start, i - stmt_start));
                stack.push_back(kind);
                brace_in_parens.push_back(false);
                if (kind == ScopeKind::Other) ++undeclared_scopes;
                stmt_start = i + 1;
            } else if (c == '}') {
                if (stack.empty()) {
                    desynced_ = true;
                    continue;
                }
                if (stack.back() == ScopeKind::Other) --undeclared_scopes;
                const bool in_parens = brace_in_parens.back();
                stack.pop_back();
                brace_in_parens.pop_back();
                if (!in_parens) stmt_start = i + 1;
            }
        }
        if (!stack.empty()) desynced_ = true;
        if (desynced_) {
            for (auto& [m, audit] : result_) audit.all_declaration_only = false;
        }
        return result_;
    }

private:
    enum class ScopeKind { Namespace, Class, Other };

    // A plain, non-template `class` body or a namespace keeps its member declarations declaration-only; a struct, a
    // union, a template or any block holding a function body does not.
    static ScopeKind classify(const std::string& head_raw) {
        const std::string head = trim(head_raw);
        if (head.rfind("template", 0) == 0) return ScopeKind::Other;
        if (contains_word(head, "enum")) return ScopeKind::Other;
        if (contains_word(head, "namespace")) return ScopeKind::Namespace;
        if (head.find('(') != std::string::npos) return ScopeKind::Other;
        if (contains_word(head, "class") && !contains_word(head, "struct") && !contains_word(head, "union")) {
            return ScopeKind::Class;
        }
        return ScopeKind::Other;
    }

    // Whether a statement ending in `;` and holding no initializer or body can only declare.
    static bool declaration_shaped(const std::string& stmt) {
        std::string s = stmt;
        for (const char* tail : {"= 0", "=0", "= default", "= delete"}) {
            size_t pos;
            while ((pos = s.find(tail)) != std::string::npos) s.erase(pos, std::string(tail).size());
        }
        if (s.find('=') != std::string::npos) return false;
        for (const char* word : {"sizeof", "decltype", "static_assert", "using", "typedef", "return", "requires"}) {
            if (contains_word(s, word)) return false;
        }
        return true;
    }

    void analyze(size_t begin, size_t end, char terminator, bool scope_ok) {
        if (end <= begin) return;
        const std::vector<NamespaceChain> chains = find_chains(clean_, begin, end, map_);
        if (chains.empty()) return;
        const std::string stmt = clean_.substr(begin, end - begin);
        const bool stmt_ok = scope_ok && terminator == ';' && declaration_shaped(stmt);
        for (const NamespaceChain& chain : chains) {
            ModuleAudit& audit = result_[chain.module];
            bool ok = stmt_ok && chain.rest.size() == 1;
            if (ok) {
                auto mit = all_.find(chain.module);
                ok = mit != all_.end() && mit->second.classes.count(chain.rest[0]) != 0;
            }
            if (ok) {
                const bool smart_ptr_arg = chain.end < clean_.size() && clean_[chain.end] == '>' &&
                                           (ends_with_before(chain.begin, "NatPy::rt::Ref<") ||
                                            ends_with_before(chain.begin, "NatPy::rt::NullableRef<"));
                const bool raw_ptr_or_ref = chain.end < clean_.size() && (clean_[chain.end] == '*' || clean_[chain.end] == '&');
                ok = smart_ptr_arg || raw_ptr_or_ref;
            }
            if (ok) {
                audit.classes.insert(chain.rest[0]);
            } else {
                audit.all_declaration_only = false;
            }
        }
    }

    bool ends_with_before(size_t pos, const std::string& suffix) const {
        return pos >= suffix.size() && clean_.compare(pos - suffix.size(), suffix.size(), suffix) == 0;
    }

    std::string clean_;
    const NamespaceMap& map_;
    const AllInterfaces& all_;
    std::map<std::string, ModuleAudit> result_;
    bool desynced_ = false;
};

// ---------------------------------------------------------------------------------------------------------------- //
// The type closure shared by both directions: the modules a body of code can need complete.
// ---------------------------------------------------------------------------------------------------------------- //

class TypeClosure {
public:
    TypeClosure(const AnnotationContext& ctx, const std::string& own, const AllInterfaces& all)
        : ctx_(ctx), own_(own), all_(all) {}

    std::set<std::string> modules;

    void type(const TypeId& id, bool with_surface = true) {
        if (id.is_type_param) return;
        if (!id.module.empty() && id.module != own_ && all_.count(id.module) != 0) {
            modules.insert(id.module);
            if (with_surface) surface(id);
        }
        for (const TypeId& a : id.args) type(a, with_surface);
    }

    void resolved(const ResolvedType& t, bool with_surface = true) {
        if (t.is_type_param) return;
        type(t.id, with_surface);
    }

    void function(const ResolvedFunction& f) {
        for (const natpy::sema::ResolvedParam& p : f.params) {
            resolved(p.type, false);
            if (p.variadic_element_type.has_value()) resolved(*p.variadic_element_type, false);
        }
        if (!f.returns_none) resolved(f.return_type, false);
        if (f.element_type.has_value()) resolved(*f.element_type, false);
        for (const ResolvedFunction& ov : f.overloads) function(ov);
    }

    // The signatures a call of any method of the class (or of an ancestor) can name: a parameter or result the call
    // site never spells but still builds or destroys a `Ref` of.
    void surface(const TypeId& id) {
        const std::string key = id.module + ":" + id.name;
        if (!surfaced_.insert(key).second) return;
        const ClassInterface* ci = find_class_interface(id, ctx_);
        if (ci == nullptr) return;
        // `__init__` is only reached by constructing the class (a constructor call names it through its `callee` annotation).
        for (const ResolvedFunction& m : ci->methods) {
            if (m.name != "__init__") function(m);
        }
        for (const natpy::sema::ResolvedBase& b : ci->bases) {
            type(b.id, true);
        }
    }

    // Everything one class declares: the module's own classes need every one of their types complete in the `.cpp`
    // that defines them.
    void whole_class(const ClassInterface& ci) {
        for (const natpy::sema::ResolvedField& f : ci.fields) resolved(f.type, false);
        for (const natpy::sema::ResolvedField& f : ci.class_constants) resolved(f.type, false);
        for (const natpy::sema::ResolvedBase& b : ci.bases) type(b.id, true);
        for (const ResolvedFunction& m : ci.methods) function(m);
        for (const natpy::sema::ResolvedTypeParam& tp : ci.type_params) {
            if (tp.bound.has_value()) resolved(*tp.bound, false);
        }
    }

    void function_by_key(const std::string& key) {
        const size_t sep = key.find("::");
        if (sep == std::string::npos) return;
        auto mit = all_.find(key.substr(0, sep));
        if (mit == all_.end()) return;
        const std::string qname = key.substr(sep + 2);
        const size_t dot = qname.find('.');
        if (dot == std::string::npos) {
            auto fit = mit->second.functions.find(qname);
            if (fit != mit->second.functions.end()) {
                modules.insert(mit->first);
                function(fit->second);
            }
            return;
        }
        auto cit = mit->second.classes.find(qname.substr(0, dot));
        if (cit == mit->second.classes.end()) return;
        for (const ResolvedFunction& m : cit->second.methods) {
            if (m.name == qname.substr(dot + 1)) function(m);
        }
    }

    void chain(const natpy::ir::ConversionChain& conversions) {
        for (const natpy::ir::Conversion& c : conversions.steps()) {
            if (c.to.has_value()) resolved(*c.to);
            if (c.from.has_value()) resolved(*c.from);
        }
    }

    void node(const TypedNode& n) {
        if (n.type.has_value()) resolved(*n.type);
        const natpy::ir::TypedAnnotations& a = n.annotations;
        for (const std::optional<ResolvedType>* t :
             {&a.narrowed_from, &a.callee_narrowed_from,
              &a.iteration_element_type, &a.literal_native_type,
              &a.tuple_display_target, &a.unpacked_from, &a.cython_type_arg}) {
            if (t->has_value()) resolved(**t);
        }
        chain(a.conversions);
        if (a.join.has_value()) chain(a.join->conversions);
        for (const natpy::ir::TypedAnnotations::ComparePair& pair : a.compare_pairs) {
            for (const natpy::ir::Flow* flow : {&pair.left, &pair.right}) {
                chain(flow->conversions);
                if (flow->slot.has_value()) resolved(*flow->slot);
            }
            if (pair.result.has_value()) resolved(*pair.result);
        }
        for (const std::optional<TypeId>* t : {&a.enum_class_builtin_type, &a.static_call_class, &a.class_type_alias_access}) {
            if (t->has_value()) type(**t);
        }
        if (a.call_binding.has_value()) {
            if (a.call_binding->vararg_concrete_element_type.has_value()) {
                resolved(*a.call_binding->vararg_concrete_element_type);
            }
            if (a.call_binding->kwarg_concrete_value_type.has_value()) {
                resolved(*a.call_binding->kwarg_concrete_value_type);
            }
        }
        if (a.explicit_call_type_args.has_value()) {
            for (const ResolvedType& t : *a.explicit_call_type_args) resolved(t);
        }
        if (a.callee.has_value()) function_by_key(a.callee->key);
        for (const TypedNode& c : n.children) node(c);
    }

    void body(const natpy::ir::TypedFunctionBody& b) { node(b.body); }

private:
    const AnnotationContext& ctx_;
    const std::string& own_;
    const AllInterfaces& all_;
    std::set<std::string> surfaced_;
};

bool has_keyword_only(const ResolvedFunction& f) {
    for (const natpy::sema::ResolvedParam& p : f.params) {
        if (p.kind == natpy::frontend::ParamKind::KeywordOnly) return true;
    }
    return false;
}

bool has_ancestor_dataclass(const ClassInterface& ci, const AnnotationContext& ctx, int budget = 32) {
    if (budget == 0) return false;
    for (const natpy::sema::ResolvedBase& b : ci.bases) {
        const ClassInterface* base = find_class_interface(b.id, ctx);
        if (base == nullptr) continue;
        if (base->dataclass.present || has_ancestor_dataclass(*base, ctx, budget - 1)) return true;
    }
    return false;
}

// ---------------------------------------------------------------------------------------------------------------- //
// The structural plan.
// ---------------------------------------------------------------------------------------------------------------- //

class Planner {
public:
    Planner(const ResolvedInterface& iface, const natpy::frontend::ModuleOutline& outline,
            const natpy::ir::TypedModule& typed, const AllInterfaces& all)
        : iface_(iface), typed_(typed),
          ctx_{&outline, &iface, &all, {}, nullptr, nullptr, true},
          closure_(ctx_, iface.dotted_name, all) {}

    HeaderDepsPlan run() {
        plan_.enabled = true;
        for (const auto& [name, vtype] : iface_.variables) {
            (void)name;
            top(vtype, true);
        }
        for (const auto& [name, fn] : iface_.functions) {
            (void)name;
            const bool header_body = !fn.type_params.empty() || fn.is_inline;
            signature(fn, header_body);
            if (header_body) {
                if (auto it = typed_.functions.find(fn.name); it != typed_.functions.end()) closure_.body(it->second);
                for (const ResolvedFunction& ov : fn.overloads) {
                    auto it = typed_.functions.find(natpy::sema::overload_body_key(fn.name, ov.overload_index));
                    if (it != typed_.functions.end()) closure_.body(it->second);
                }
            }
        }
        for (const auto& [name, ci] : iface_.classes) {
            (void)name;
            plan_class(ci);
        }
        // Compound parameter and field defaults are rendered into the header text.
        for (const auto& [ast, def] : typed_.default_values) {
            (void)ast;
            closure_.node(def.value);
        }
        for (const std::string& m : closure_.modules) plan_.forced_full.insert(m);
        return std::move(plan_);
    }

private:
    // Every module `id` mentions, at any depth, must be complete.
    void any(const TypeId& id) {
        if (id.is_type_param) return;
        if (!id.module.empty() && id.module != iface_.dotted_name) plan_.forced_full.insert(id.module);
        for (const TypeId& a : id.args) any(a);
    }
    void any(const ResolvedType& t) {
        if (t.is_type_param || t.is_none_marker) return;
        any(t.id);
    }

    bool forwardable_class(const ClassInterface& ci) const {
        if (!ci.type_params.empty() || ci.is_value_type || ci.enum_kind != natpy::sema::EnumKind::None) return false;
        if (ci.dataclass.present || !ci.emit_cpp.empty() || !ci.cpp_includes.empty()) return false;
        if (ci.id.module == "builtins") return false;
        return !is_exception_derived_class(ci, ctx_);
    }

    // The class a top-level direct (`Ref<X>`/`NullableRef<X>`) reference names, when forward-declarable.
    const ClassInterface* direct_candidate(const ResolvedType& t) const {
        if (t.is_type_param || t.is_none_marker || t.is_generator) return nullptr;
        const TypeId& id = t.id;
        if (id.is_type_param || id.module.empty() || id.module == iface_.dotted_name || !id.args.empty()) return nullptr;
        if (always_full(id.module)) return nullptr;
        const ClassInterface* ci = find_class_interface(id, ctx_);
        return (ci != nullptr && forwardable_class(*ci)) ? ci : nullptr;
    }

    // A type at a position where a `Ref<X>` is declared without being instantiated (when `site_ok`).
    // Returns true when it is a forward-declarable direct reference.
    bool top(const ResolvedType& t, bool site_ok) {
        if (t.is_type_param || t.is_none_marker) return false;
        if (t.is_generator) {
            any(t.id);
            return false;
        }
        const TypeId& id = t.id;
        if (id.module.empty() || id.module == iface_.dotted_name) {
            for (const TypeId& a : id.args) any(a);
            return false;
        }
        if (const ClassInterface* ci = direct_candidate(t); ci != nullptr && site_ok) {
            plan_.candidates[id.module].insert(ci->name);
            return true;
        }
        any(id);
        return false;
    }

    void signature(const ResolvedFunction& f, bool header_body) {
        if (!f.overloads.empty()) {
            for (const ResolvedFunction& ov : f.overloads) signature(ov, header_body);
            return;
        }
        const bool plain = !header_body && f.type_params.empty() && !f.is_inline && !f.is_generator &&
                           !has_keyword_only(f);
        for (const natpy::sema::ResolvedParam& p : f.params) {
            const bool site_ok = plain && !p.has_default && !p.variadic_element_type.has_value() &&
                                 p.kind != natpy::frontend::ParamKind::VarArg && p.kind != natpy::frontend::ParamKind::KwArg;
            top(p.type, site_ok);
            if (p.variadic_element_type.has_value()) any(*p.variadic_element_type);
        }
        if (!f.returns_none) top(f.return_type, plain);
        if (f.element_type.has_value()) any(*f.element_type);
    }

    // True when the header text spells a body for (or an inline member of) this class.
    bool inline_class(const ClassInterface& ci) const {
        if (!ci.type_params.empty() || ci.is_value_type || ci.enum_kind != natpy::sema::EnumKind::None) return true;
        if (ci.dataclass.present || !ci.emit_cpp.empty() || !ci.cpp_includes.empty() || !ci.class_constants.empty()) {
            return true;
        }
        if (is_exception_derived_class(ci, ctx_) || has_ancestor_dataclass(ci, ctx_)) return true;
        if (!natpy::sema::inherited_choices(ci, [this](const TypeId& id) { return find_class_interface(id, ctx_); }).empty()) {
            return true;
        }
        for (const ResolvedFunction& m : ci.methods) {
            if (m.is_inline || !m.type_params.empty() || m.is_generator || is_glue_dunder(m.name)) return true;
            if (generator_hides_base_method(ci, m, ctx_)) return true;
            if (const CovariantSlot slot = covariant_slot(ci, m, ctx_, iface_.dotted_name);
                slot.depth > 0 || !slot.forwards.empty()) {
                return true;
            }
            for (const ResolvedFunction& ov : m.overloads) {
                if (ov.is_inline || !ov.type_params.empty() || ov.is_generator) return true;
            }
        }
        return false;
    }

    void plan_class(const ClassInterface& ci) {
        if (inline_class(ci)) {
            for (const natpy::sema::ResolvedBase& b : ci.bases) any(b.id);
            for (const natpy::sema::ResolvedField& f : ci.fields) any(f.type);
            for (const natpy::sema::ResolvedField& f : ci.class_constants) any(f.type);
            for (const ResolvedFunction& m : ci.methods) {
                signature(m, true);
                // A forwarder converts between its slot's types and the method's.
                for (const InheritedSlot& slot : covariant_slot(ci, m, ctx_, iface_.dotted_name).forwards) {
                    signature(slot.method, true);
                }
            }
            for (const natpy::sema::ResolvedTypeParam& tp : ci.type_params) {
                if (tp.bound.has_value()) any(*tp.bound);
                if (tp.default_value.has_value()) any(*tp.default_value);
                for (const ResolvedType& c : tp.constraints) any(c);
            }
            const std::string prefix = ci.name + ".";
            for (const auto& [key, body] : typed_.functions) {
                if (key.compare(0, prefix.size(), prefix) == 0) closure_.body(body);
            }
            return;
        }
        for (const natpy::sema::ResolvedBase& b : ci.bases) any(b.id);
        bool needs_out_of_line = false;
        for (const natpy::sema::ResolvedField& f : ci.fields) {
            if (top(f.type, !f.has_default && !f.has_default_factory)) needs_out_of_line = true;
        }
        for (const ResolvedFunction& m : ci.methods) signature(m, false);
        if (needs_out_of_line) plan_.out_of_line.insert(ci.name);
    }

    const ResolvedInterface& iface_;
    const natpy::ir::TypedModule& typed_;
    AnnotationContext ctx_;
    TypeClosure closure_;
    HeaderDepsPlan plan_;
};

std::vector<std::string> distinct_import_modules(const natpy::frontend::ModuleOutline& outline) {
    std::vector<std::string> out;
    for (const natpy::frontend::ImportDecl& imp : outline.imports) {
        if (std::find(out.begin(), out.end(), imp.module) == out.end()) out.push_back(imp.module);
    }
    return out;
}

}  // namespace

HeaderDepsPlan plan_header_deps(const ResolvedInterface& iface, const natpy::frontend::ModuleOutline& outline,
                                 const natpy::ir::TypedModule& typed, const AllInterfaces& all_interfaces,
                                 bool enabled) {
    if (!enabled) return HeaderDepsPlan{};
    return Planner(iface, outline, typed, all_interfaces).run();
}

HeaderIncludes finalize_header_includes(const HeaderDepsPlan& plan, const std::string& header_body,
                                         const ResolvedInterface& iface, const natpy::frontend::ModuleOutline& outline,
                                         const AllInterfaces& all_interfaces) {
    HeaderIncludes result;
    const std::vector<std::string> imports = distinct_import_modules(outline);
    if (!plan.enabled) {
        result.full_modules = imports;
        return result;
    }
    const NamespaceMap map = build_namespace_map(all_interfaces, iface.dotted_name);
    const std::map<std::string, ModuleAudit> audit = HeaderAuditor(header_body, map, all_interfaces).run();

    std::set<std::string> full(plan.forced_full.begin(), plan.forced_full.end());
    full.erase(iface.dotted_name);
    for (auto it = full.begin(); it != full.end();) {
        it = has_generated_header(*it) ? std::next(it) : full.erase(it);
    }
    const bool pair_honored = std::includes(plan.out_of_line_emitted.begin(), plan.out_of_line_emitted.end(),
                                            plan.out_of_line.begin(), plan.out_of_line.end());
    for (const auto& [module, a] : audit) {
        auto cand = plan.candidates.find(module);
        const bool forwardable = pair_honored && a.all_declaration_only && cand != plan.candidates.end() &&
                                 plan.forced_full.count(module) == 0 && !always_full(module) &&
                                 std::includes(cand->second.begin(), cand->second.end(), a.classes.begin(), a.classes.end());
        if (forwardable) {
            if (!a.classes.empty()) result.forward_declared[module] = a.classes;
        } else if (has_generated_header(module)) {
            full.insert(module);
        }
    }
    for (const std::string& m : imports) {
        if (always_full(m)) full.insert(m);
    }
    for (const std::string& m : imports) {
        if (full.erase(m) != 0) result.full_modules.push_back(m);
    }
    result.full_modules.insert(result.full_modules.end(), full.begin(), full.end());
    return result;
}

std::string render_header_includes(const HeaderIncludes& includes) {
    std::string out;
    for (const std::string& m : includes.full_modules) out += "#include \"" + module_header_relpath(m) + "\"\n";
    for (const auto& [module, classes] : includes.forward_declared) {
        out += namespace_open(module);
        for (const std::string& c : classes) out += "class " + c + ";\n";
        out += namespace_close(module);
    }
    return out;
}

std::vector<std::string> plan_source_includes(const natpy::ir::TypedModule& typed, const ResolvedInterface& iface,
                                               const natpy::frontend::ModuleOutline& outline,
                                               const AllInterfaces& all_interfaces, const std::string& source_body,
                                               bool enabled) {
    if (!enabled) return {};
    AnnotationContext ctx{&outline, &iface, &all_interfaces, {}, nullptr, nullptr, true};
    const std::string& own = iface.dotted_name;
    TypeClosure closure(ctx, own, all_interfaces);

    // What the module's own declarations (defined in this .cpp) name.
    for (const auto& [name, v] : iface.variables) {
        (void)name;
        closure.resolved(v, false);
    }
    for (const auto& [name, fn] : iface.functions) {
        (void)name;
        closure.function(fn);
    }
    for (const auto& [name, ci] : iface.classes) {
        (void)name;
        closure.whole_class(ci);
    }
    closure.node(typed.top_level);
    for (const auto& [key, body] : typed.functions) {
        (void)key;
        closure.body(body);
    }
    for (const auto& [ast, def] : typed.default_values) {
        (void)ast;
        closure.node(def.value);
    }
    // What the module's imports hand it: a call of an imported function may need any type of its signature.
    for (const natpy::frontend::ImportDecl& imp : outline.imports) {
        auto mit = all_interfaces.find(imp.module);
        if (mit == all_interfaces.end()) continue;
        const ResolvedInterface& target = mit->second;
        if (imp.kind == natpy::frontend::ImportKind::FromImport) {
            for (const natpy::frontend::ImportedSymbol& s : imp.symbols) {
                const ResolvedInterface* owner = &target;
                std::string name = s.name;
                auto sit = target.symbol_table.find(s.name);
                if (sit != target.symbol_table.end() && sit->second.module != target.dotted_name) {
                    auto oit = all_interfaces.find(sit->second.module);
                    if (oit != all_interfaces.end()) {
                        owner = &oit->second;
                        name = sit->second.name;
                    }
                }
                if (auto fit = owner->functions.find(name); fit != owner->functions.end()) {
                    closure.modules.insert(owner->dotted_name);
                    closure.function(fit->second);
                } else if (auto cit = owner->classes.find(name); cit != owner->classes.end()) {
                    closure.type(cit->second.id);
                } else if (auto vit = owner->variables.find(name); vit != owner->variables.end()) {
                    closure.resolved(vit->second);
                }
            }
        } else {
            for (const auto& [fname, fn] : target.functions) {
                (void)fname;
                closure.function(fn);
            }
            for (const auto& [vname, v] : target.variables) {
                (void)vname;
                closure.resolved(v, false);
            }
        }
    }

    std::set<std::string> modules = closure.modules;
    for (const natpy::frontend::ImportDecl& imp : outline.imports) modules.insert(imp.module);
    const NamespaceMap map = build_namespace_map(all_interfaces, own);
    const std::string clean = sanitize(source_body);
    for (const NamespaceChain& chain : find_chains(clean, 0, clean.size(), map)) modules.insert(chain.module);

    modules.erase(own);
    modules.erase("builtins");  // always in the module's own header
    std::vector<std::string> out;
    for (const std::string& m : modules) {
        if (all_interfaces.count(m) != 0 && has_generated_header(m)) out.push_back(m);
    }
    return out;
}

std::string render_source_includes(const std::vector<std::string>& modules) {
    std::string out;
    for (const std::string& m : modules) out += "#include \"" + module_header_relpath(m) + "\"\n";
    return out;
}

}  // namespace natpy::codegen
