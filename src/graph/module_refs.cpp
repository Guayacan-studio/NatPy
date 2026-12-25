#include "module_refs.h"

#include <algorithm>
#include <optional>
#include <type_traits>
#include <vector>

namespace natpy::graph {

namespace {

using natpy::frontend::AstNode;
using natpy::frontend::AstValue;
using natpy::frontend::ImportDecl;
using natpy::frontend::ImportKind;
using natpy::frontend::ImportedSymbol;
using natpy::frontend::ModuleOutline;
using natpy::diagnostics::SourceSpan;

using ExistsFn = std::function<bool(const std::string&)>;
using DefinesFn = std::function<bool(const std::string&, const std::string&)>;

// `from a import b` where `a.b` is a module and `a` declares no `b`: becomes `import a.b as b`.
void convert_from_imports(ModuleOutline& outline, const ExistsFn& module_exists, const DefinesFn& defines_symbol) {
    std::vector<ImportDecl> added;
    for (ImportDecl& imp : outline.imports) {
        if (imp.kind != ImportKind::FromImport) continue;
        std::vector<ImportedSymbol> kept;
        for (ImportedSymbol& sym : imp.symbols) {
            const std::string submodule = imp.module + "." + sym.name;
            if (!module_exists(submodule) || defines_symbol(imp.module, sym.name)) {
                kept.push_back(std::move(sym));
                continue;
            }
            ImportDecl decl;
            decl.kind = ImportKind::Import;
            decl.module = submodule;
            decl.module_alias = sym.alias.value_or(sym.name);
            decl.span = sym.span;
            added.push_back(std::move(decl));
        }
        imp.symbols = std::move(kept);
    }
    // A `from` left with no symbols imported nothing but submodules.
    if (!added.empty()) {
        outline.imports.erase(std::remove_if(outline.imports.begin(), outline.imports.end(),
                                             [](const ImportDecl& i) {
                                                 return i.kind == ImportKind::FromImport && i.symbols.empty();
                                             }),
                              outline.imports.end());
        for (ImportDecl& decl : added) outline.imports.push_back(std::move(decl));
    }
}

class ChainRewriter {
public:
    ChainRewriter(ModuleOutline& outline, const ExistsFn& module_exists, const DefinesFn& defines_symbol)
        : outline_(outline), module_exists_(module_exists), defines_symbol_(defines_symbol) {
        for (const ImportDecl& imp : outline.imports) {
            if (imp.kind != ImportKind::Import) continue;
            if (imp.module_alias.has_value()) {
                bindings_[*imp.module_alias] = imp.module;
            } else {
                const std::string root = imp.module.substr(0, imp.module.find('.'));
                bindings_[root] = root;
            }
        }
    }

    void run() { walk(outline_.ast); }

private:
    // Flattens `a.b.c` into {a, b, c}; empty when the chain is not purely Name/Attribute.
    static std::vector<std::string> flatten(const AstNode& node) {
        std::vector<std::string> names;
        const AstNode* cur = &node;
        while (cur->kind() == "Attribute") {
            names.push_back(cur->string_field("attr").value_or(""));
            cur = &cur->node("value");
        }
        if (cur->kind() != "Name") return {};
        names.push_back(cur->string_field("id").value_or(""));
        std::reverse(names.begin(), names.end());
        return names;
    }

    void add_import(const std::string& module, const std::string& local, const SourceSpan& span) {
        for (const ImportDecl& imp : outline_.imports) {
            if (imp.kind == ImportKind::Import && imp.module == module && imp.module_alias.value_or(imp.module) == local) {
                return;
            }
        }
        ImportDecl decl;
        decl.kind = ImportKind::Import;
        decl.module = module;
        if (local != module) decl.module_alias = local;
        decl.span = span;
        outline_.imports.push_back(std::move(decl));
    }

    // The node spelling `names[0..last]`, some levels below the root of the chain that spells them all.
    static AstNode& spelled(AstNode& chain_root, const std::vector<std::string>& names, size_t last) {
        AstNode* target = &chain_root;
        for (size_t k = 0; k < names.size() - 1 - last; ++k) target = &target->field("value").as_node_mutable();
        return *target;
    }

    // `pkg.mod.f` in `pkg.mod` itself, whose own path is `names[0..own]`, is its `f`. Left alone where the bare name
    // could be another: one a function of the module binds, or a store, which no module may do from outside.
    void name_own_symbol(AstNode& chain_root, const std::vector<std::string>& names, size_t own) {
        AstNode& target = spelled(chain_root, names, own + 1);
        const std::string& symbol = names[own + 1];
        if (target.node("ctx").kind() != "Load" || !defines_symbol_(outline_.dotted_name, symbol) || binds_locally(outline_.ast, symbol, false)) return;
        AstNode name("Name", target.span());
        name.set_field("id", AstValue(symbol));
        name.set_field("ctx", AstValue(std::make_unique<AstNode>("Load", target.span())));
        target = std::move(name);
    }

    static bool binds_locally(const AstNode& node, const std::string& name, bool in_function) {
        if (in_function && node.kind() == "Name" && node.string_field("id") == name && node.node("ctx").kind() == "Store") return true;
        if (node.kind() == "arg" && node.string_field("arg") == name) return true;
        if (in_function && node.kind() == "FunctionDef" && node.string_field("name") == name) return true;
        const bool inside = in_function || node.kind() == "FunctionDef";
        for (const auto& [field, value] : node.fields()) {
            if (value.is_node() && binds_locally(value.as_node(), name, inside)) return true;
            if (!value.is_list()) continue;
            for (const AstValue& e : value.as_list()) {
                if (e.is_node() && binds_locally(e.as_node(), name, inside)) return true;
            }
        }
        return false;
    }

    void rewrite_chain(AstNode& chain_root) {
        std::vector<std::string> names = flatten(chain_root);
        if (names.size() < 3) return;  // `x.y` alone never names a submodule of an import-bound name
        auto bound = bindings_.find(names[0]);
        if (bound == bindings_.end()) return;
        // Longest prefix `names[0].names[1]...names[j]` (j >= 1) that is a module. Intermediate packages
        // need not be modules themselves (`shapes.util` in `shapes.util.maths`), but a symbol a module
        // declares under the same name wins over a submodule.
        size_t found = 0;
        std::string module;
        std::string prefix = bound->second;
        for (size_t j = 1; j < names.size() - 1; ++j) {
            if (module_exists_(prefix) && defines_symbol_(prefix, names[j])) break;
            prefix += "." + names[j];
            if (prefix == outline_.dotted_name) {
                name_own_symbol(chain_root, names, j);
                return;
            }
            if (module_exists_(prefix)) {
                found = j;
                module = prefix;
            }
        }
        if (found == 0) return;
        std::string local = names[0];
        for (size_t k = 1; k <= found; ++k) local += "." + names[k];
        AstNode* target = &spelled(chain_root, names, found);
        const SourceSpan span = target->span();
        add_import(module, local, span);
        const AstNode& ctx = target->node("ctx");
        AstNode name("Name", span);
        name.set_field("id", AstValue(local));
        name.set_field("ctx", AstValue(std::make_unique<AstNode>(ctx.kind(), ctx.span())));
        *target = std::move(name);
    }

    void walk(AstNode& node) {
        if (node.kind() == "Attribute") {
            rewrite_chain(node);
            if (!flatten(node).empty()) return;  // a pure chain has nothing else beneath it
        }
        for_each_child_value(node, [&](AstValue& child, const std::string&) { walk(child.as_node_mutable()); });
    }

    ModuleOutline& outline_;
    const ExistsFn& module_exists_;
    const DefinesFn& defines_symbol_;
    std::map<std::string, std::string> bindings_;  // local name -> module it names
};

// Retargets `local.X` at the module that declares `X`, or binds it as a bare name (see the header).
class QualifiedRewriter {
public:
    using ResolveFn = std::function<std::optional<ModuleSymbolRef>(const std::string&, const std::string&)>;

    QualifiedRewriter(ModuleOutline& outline, const ResolveFn& resolve) : outline_(outline), resolve_(resolve) {
        for (const ImportDecl& imp : outline.imports) {
            if (imp.kind != ImportKind::Import) continue;
            bindings_[imp.module_alias.value_or(imp.module)] = imp.module;
            // `import a.b` also binds `a`; the dotted spelling is the local name of `a.b` itself.
            if (!imp.module_alias.has_value()) {
                const std::string root = imp.module.substr(0, imp.module.find('.'));
                bindings_.emplace(root, root);
            }
        }
    }

    void run() { walk(outline_.ast, "", ""); }

private:
    void add_module_import(const std::string& module, const std::string& local, const SourceSpan& span) {
        for (const ImportDecl& imp : outline_.imports) {
            if (imp.kind == ImportKind::Import && imp.module == module && imp.module_alias.value_or(imp.module) == local) {
                return;
            }
        }
        ImportDecl decl;
        decl.kind = ImportKind::Import;
        decl.module = module;
        decl.module_alias = local;
        decl.span = span;
        outline_.imports.push_back(std::move(decl));
    }

    // `from module import name as local`, flagged implicit so it never joins this module's own surface.
    void add_symbol_import(const std::string& module, const std::string& name, const std::string& local,
                           const SourceSpan& span) {
        for (const ImportDecl& imp : outline_.imports) {
            if (imp.kind != ImportKind::FromImport || !imp.implicit || imp.module != module) continue;
            for (const ImportedSymbol& sym : imp.symbols) {
                if (sym.alias.value_or(sym.name) == local) return;
            }
        }
        ImportDecl decl;
        decl.kind = ImportKind::FromImport;
        decl.module = module;
        decl.implicit = true;
        decl.span = span;
        ImportedSymbol sym;
        sym.name = name;
        sym.alias = local;
        sym.span = span;
        decl.symbols.push_back(std::move(sym));
        outline_.imports.push_back(std::move(decl));
    }

    static AstNode make_name(const std::string& id, const AstNode& like) {
        AstNode name("Name", like.span());
        name.set_field("id", AstValue(id));
        const AstNode& ctx = like.node("ctx");
        name.set_field("ctx", AstValue(std::make_unique<AstNode>(ctx.kind(), ctx.span())));
        return name;
    }

    void rewrite(AstNode& attribute, const std::string& parent_kind, const std::string& field) {
        const AstNode& base = attribute.node("value");
        if (base.kind() != "Name") return;
        auto bound = bindings_.find(base.string_field("id").value_or(""));
        if (bound == bindings_.end()) return;
        const std::string attr = attribute.string_field("attr").value_or("");
        std::optional<ModuleSymbolRef> ref = resolve_(bound->second, attr);
        if (!ref.has_value() || ref->module == outline_.dotted_name) return;
        const bool is_store = attribute.node("ctx").kind() != "Load";
        const bool call_callee = parent_kind == "Call" && field == "func";
        const bool wants_name =
            !is_store && (ref->kind == ModuleSymbolRef::Kind::Class ||
                          (ref->kind == ModuleSymbolRef::Kind::Function && !call_callee && field != "decorator_list"));
        if (wants_name) {
            const std::string local = natpy::frontend::module_reference_name(ref->module, ref->name);
            add_symbol_import(ref->module, ref->name, local, attribute.span());
            attribute = make_name(local, attribute);
            return;
        }
        if (ref->module == bound->second) return;  // declared where it is named
        const std::string local = "@" + ref->module;
        add_module_import(ref->module, local, attribute.span());
        attribute.field("value") = AstValue(std::make_unique<AstNode>(make_name(local, base)));
        attribute.field("attr") = AstValue(ref->name);
    }

    void walk(AstNode& node, const std::string& parent_kind, const std::string& field) {
        if (node.kind() == "Attribute") rewrite(node, parent_kind, field);
        const std::string kind = node.kind();
        for_each_child_value(node, [&](AstValue& child, const std::string& name) { walk(child.as_node_mutable(), kind, name); });
    }

    ModuleOutline& outline_;
    const ResolveFn& resolve_;
    std::map<std::string, std::string> bindings_;  // local name -> module it names
};

}  // namespace

void resolve_module_qualified_references(
    ModuleOutline& outline,
    const std::function<std::optional<ModuleSymbolRef>(const std::string&, const std::string&)>& resolve_symbol) {
    QualifiedRewriter(outline, resolve_symbol).run();
}

void resolve_submodule_references(std::map<std::string, ModuleOutline>& outlines, const ExistsFn& module_exists,
                                  const DefinesFn& defines_symbol) {
    for (auto& [dotted_name, outline] : outlines) {
        (void)dotted_name;
        convert_from_imports(outline, module_exists, defines_symbol);
        ChainRewriter(outline, module_exists, defines_symbol).run();
    }
}

}  // namespace natpy::graph
