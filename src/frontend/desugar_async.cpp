#include "desugar_async.h"

#include <algorithm>
#include <map>
#include <set>
#include <utility>
#include <vector>

#include "ast_build.h"

namespace natpy::frontend {

namespace {

using natpy::diagnostics::SourceSpan;
using namespace ast_build;

AstNode make_await(AstValue value, const SourceSpan& span) {
    AstNode n("Await", span);
    n.set_field("value", std::move(value));
    return n;
}

AstNode call_method(const std::string& object, const std::string& method, const SourceSpan& span) {
    return make_call(node_val(make_attribute(node_val(make_name(object, "Load", span)), method, "Load", span)), {}, span);
}

// The same node with another kind: everything but the kind is moved.
AstNode as_kind(AstNode& from, const char* kind) {
    AstNode out(kind, from.span());
    for (auto& [name, value] : from.fields_mutable()) out.set_field(name, std::move(value));
    return out;
}

bool contains_kind(const AstNode& n, const std::string& kind) {
    if (n.kind() == kind) return true;
    if (n.kind() == "FunctionDef" || n.kind() == "AsyncFunctionDef" || n.kind() == "Lambda") return false;
    return any_child(n, [&](const AstNode& c) { return contains_kind(c, kind); });
}
bool body_contains(const AstNode& function, const std::string& kind) {
    const NodeRange body = function.nodes("body");
    return std::any_of(body.begin(), body.end(), [&](const AstNode& s) { return contains_kind(s, kind); });
}

// `a.b.c`, or nothing if it is more than names.
std::string dotted(const AstNode& n) {
    if (n.kind() == "Name") return n.string_field("id").value_or("");
    if (n.kind() != "Attribute") return "";
    return dotted(n.node("value")) + "." + n.string_field("attr").value_or("");
}

// `f` of `f`, `typing.f` and `f[...]`.
std::string last_name(const AstNode& n) {
    if (n.kind() == "Name") return n.string_field("id").value_or("");
    if (n.kind() == "Attribute") return n.string_field("attr").value_or("");
    return n.kind() == "Subscript" ? last_name(n.node("value")) : "";
}

// `T` of `AsyncIterator[T]` and of `AsyncGenerator[T, None]`.
AstNode item_of(AstNode& annotation) {
    AstNode& slice = annotation.field("slice").as_node_mutable();
    if (slice.kind() != "Tuple" || slice.list("elts").empty()) return std::move(slice);
    return std::move(slice.field("elts").as_list_mutable().front().as_node_mutable());
}

bool is_await_method(const AstNode& call) {
    return call.kind() == "Call" && call.node("func").kind() == "Attribute" &&
           call.node("func").string_field("attr") == "__await__" && call.list("args").empty();
}

const std::set<std::string> kTyping = {"AsyncContextManager", "AsyncGenerator", "AsyncIterable", "AsyncIterator", "Awaitable",
                                       "Coroutine"};
// Builtins that live in _async.
const std::set<std::string> kBuiltins = {"BaseExceptionGroup", "ExceptionGroup", "StopAsyncIteration", "aiter", "anext"};

class Desugarer {
public:
    bool used = false;
    bool gathers = false;  // it calls asyncio.gather

    Desugarer(const AstNode& module_ast, bool is_library) : is_library_(is_library) {
        for (const AstNode& s : module_ast.nodes("body")) {
            visit_name_bindings(s, /*nested=*/false, [&](NameBinding, const std::string& name) { module_names_.insert(name); });
            if (s.kind() == "ClassDef") module_names_.insert(s.string_field("name").value_or(""));
            if (s.kind() != "Import" && s.kind() != "ImportFrom") continue;
            for (const AstNode& alias : s.nodes("names")) {
                const std::string name = alias.string_field("name").value_or("");
                const std::string bound = alias.string_field("asname").value_or(name);
                used |= (s.kind() == "Import" ? name : s.string_field("module").value_or("")) == "asyncio";
                module_names_.insert(bound);
                const std::string from = s.kind() == "ImportFrom" ? s.string_field("module").value_or("") + "." : "";
                if (from + name == "asyncio") asyncio_modules_.insert(bound);
                if (from + name == "asyncio.gather") gather_names_.insert(bound);
                if (from + name == "typing" || from + name == "collections.abc") typing_modules_.insert(bound);
            }
        }
    }

    void walk(AstNode& n) {
        if (n.kind() == "Module") take_imports(n.field("body").as_list_mutable());
        if (n.kind() == "ClassDef" && !is_library_) add_async_bases(n);
        for (auto& [field, value] : n.fields_mutable()) {
            if (value.is_node()) {
                replace(value);
            } else if (value.is_list()) {
                walk_list(value.as_list_mutable());
            }
        }
    }

private:
    const bool is_library_;  // _async.py itself
    std::set<std::string> module_names_;
    std::set<std::string> typing_modules_;  // how `typing` and `collections.abc` are spelled here
    std::set<std::string> asyncio_modules_;  // and `asyncio`
    std::set<std::string> gather_names_;
    size_t made_ = 0;
    std::vector<std::string> loops_;  // the iterators of the loops around the statement that own theirs

    AstNode library_name(const std::string& name, const SourceSpan& span) const {
        if (is_library_) return make_name(name, "Load", span);
        return make_attribute(node_val(make_name(kAsyncModuleAlias, "Load", span)), name, "Load", span);
    }

    void walk_list(std::vector<AstValue>& items) {
        std::vector<AstValue> out;
        out.reserve(items.size());
        for (AstValue& item : items) {
            if (item.is_node() && item.as_node().kind() == "AsyncFor") {
                lower_for(item.as_node_mutable(), out);
                continue;
            }
            if (item.is_node() && item.as_node().kind() == "Return") {
                for (auto loop = loops_.rbegin(); loop != loops_.rend(); ++loop) out.push_back(node_val(abandon(*loop, item.as_node().span())));
            }
            if (item.is_node()) replace(item);
            out.push_back(std::move(item));
        }
        items = std::move(out);
    }

    void replace(AstValue& at) {
        AstNode& n = at.as_node_mutable();
        const std::string kind = n.kind();
        if (kind == "FunctionDef" && n.string_field("name") == "__await__") lower_await_method(n);
        const bool scope = kind == "AsyncFunctionDef" || kind == "FunctionDef";
        std::vector<std::string> outer;
        if (scope) std::swap(outer, loops_);
        walk(n);
        if (scope) std::swap(outer, loops_);
        if (kind == "AsyncFunctionDef") {
            at = node_val(lower_def(n));
        } else if (kind == "AsyncWith") {
            at = node_val(as_kind(n, "With"));
            at.as_node_mutable().set_field(kIsAsyncField, AstValue(int64_t{1}));
        } else if (kind == "comprehension" && n.int_field("is_async").value_or(0) != 0) {
            // An `Await`, so that the passes see that the clause suspends.
            const SourceSpan span = n.node("iter").span();
            n.field("iter") = node_val(make_await(node_val(items_of(std::move(n.field("iter")))), span));
        } else if (kind == "Attribute" && !is_library_ && kTyping.count(n.string_field("attr").value_or("")) != 0 &&
                   typing_modules_.count(dotted(n.node("value"))) != 0) {
            at = node_val(library_name(n.string_field("attr").value_or(""), n.span()));
            used = true;
        } else if (kind == "Name" && n.node("ctx").kind() == "Load") {
            const std::string id = n.string_field("id").value_or("");
            if (kBuiltins.count(id) != 0 && module_names_.count(id) == 0) {
                at = node_val(library_name(id, n.span()));
                used = true;
            }
        }
        if (kind == "Call") {
            AstNode& call = at.as_node_mutable();
            lower_gather(call);
            // `anext(it, default)`
            AstNode& func = call.field("func").as_node_mutable();
            if (func.kind() == "Attribute" && func.string_field("attr") == "anext" && dotted(func.node("value")) == kAsyncModuleAlias &&
                call.list("args").size() == 2) {
                func.field("attr") = AstValue(std::string("_anext_or"));
            }
        }
        used |= kind == "Await" || kind == "AsyncWith";
    }

    // `asyncio.gather(a, b)`. With `return_exceptions=True` it is `_gather_outcomes(_outcome(a), _outcome(b))`, which gives a
    // `list[object | None]`.
    void lower_gather(AstNode& call) {
        const AstNode& func = call.node("func");
        const bool is_gather = func.kind() == "Attribute" ? func.string_field("attr") == "gather" && asyncio_modules_.count(dotted(func.node("value"))) != 0
                                                          : func.kind() == "Name" && gather_names_.count(func.string_field("id").value_or("")) != 0;
        if (!is_gather) return;
        gathers = true;
        const SourceSpan span = func.span();
        const auto function = [&](const std::string& name) {
            return node_val(make_attribute(node_val(make_name(kAsyncioAlias, "Load", span)), name, "Load", span));
        };
        call.field("func") = function("gather");
        std::vector<AstValue>& keywords = call.field("keywords").as_list_mutable();
        const auto at = std::find_if(keywords.begin(), keywords.end(),
                                     [](const AstValue& k) { return k.as_node().string_field("arg") == "return_exceptions"; });
        if (at != keywords.end() && at->as_node().node("value").kind() == "Constant" && at->as_node().node("value").bool_field("value").has_value()) {
            const bool outcomes = *at->as_node().node("value").bool_field("value");
            keywords.erase(at);
            if (outcomes) {
                call.field("func") = function("_gather_outcomes");
                for (AstValue& arg : call.field("args").as_list_mutable()) {
                    const SourceSpan where = arg.as_node().span();
                    const auto outcome_of = [&](AstValue value) { return node_val(make_call(function("_outcome"), node_list(std::move(value)), where)); };
                    if (arg.as_node().kind() != "Starred") {
                        arg = outcome_of(std::move(arg));
                        continue;
                    }
                    const std::string each = "__natpy_awaitable_" + std::to_string(made_++);
                    AstNode clause("comprehension", where);
                    clause.set_field("target", node_val(make_name(each, "Store", where)));
                    clause.set_field("iter", std::move(arg.as_node_mutable().field("value")));
                    clause.set_field("ifs", AstValue(std::vector<AstValue>{}));
                    clause.set_field("is_async", AstValue(int64_t{0}));
                    AstNode list("ListComp", where);
                    list.set_field("elt", outcome_of(node_val(make_name(each, "Load", where))));
                    list.set_field("generators", AstValue(node_list(node_val(std::move(clause)))));
                    arg.as_node_mutable().field("value") = node_val(std::move(list));
                }
                return;
            }
        }
        call.set_field(kGatherField, AstValue(true));
    }

    AstNode class_of(const std::string& name, AstNode arg, const SourceSpan& span) {
        used = true;
        return make_subscript(node_val(library_name(name, span)), node_val(std::move(arg)), span);
    }

    // `typing` and `collections.abc` have no classes for these names: a program that uses none of them would pay for the
    // header behind them. `from typing import Awaitable, Any` takes the first from _async.
    void take_imports(std::vector<AstValue>& stmts) {
        if (is_library_) return;
        for (size_t i = 0; i < stmts.size(); ++i) {
            AstNode& s = stmts[i].as_node_mutable();
            const std::string from = s.kind() == "ImportFrom" ? s.string_field("module").value_or("") : "";
            if (from != "typing" && from != "collections.abc") continue;
            std::vector<AstValue> ours;
            std::vector<AstValue> rest;
            for (AstValue& alias : s.field("names").as_list_mutable()) {
                const bool is_ours = kTyping.count(alias.as_node().string_field("name").value_or("")) != 0;
                (is_ours ? ours : rest).push_back(std::move(alias));
            }
            const bool all = rest.empty();
            s.field("names") = AstValue(std::move(rest));
            if (ours.empty()) continue;
            used = true;
            AstNode import("ImportFrom", s.span());
            import.set_field("module", AstValue(std::string(kAsyncModule)));
            import.set_field("names", AstValue(std::move(ours)));
            import.set_field("level", AstValue(int64_t{0}));
            if (all) {
                stmts[i] = node_val(std::move(import));
            } else {
                stmts.insert(stmts.begin() + static_cast<std::ptrdiff_t>(++i), node_val(std::move(import)));
            }
        }
    }

    // What a call of `async def f() -> T` gives.
    AstNode lower_def(AstNode& n) {
        used = true;
        AstNode out = as_kind(n, "FunctionDef");
        const SourceSpan& span = out.span();
        out.set_field(kIsAsyncField, AstValue(int64_t{1}));
        auto& fields = out.fields_mutable();
        auto returns = std::find_if(fields.begin(), fields.end(), [](const auto& f) { return f.first == "returns"; });
        if (returns == fields.end()) returns = fields.emplace(fields.end(), "returns", AstValue());
        AstValue& declared = returns->second;
        if (!body_contains(out, "Yield")) {
            AstNode result = declared.is_node() ? std::move(declared.as_node_mutable()) : make_constant(AstValue(), span);
            declared = node_val(class_of("_Coroutine", std::move(result), span));
            return out;
        }
        static const std::set<std::string> kIterators = {"AsyncIterator", "AsyncIterable", "AsyncGenerator"};
        if (declared.is_node() && declared.as_node().kind() == "Subscript" && kIterators.count(last_name(declared.as_node())) != 0) {
            declared = node_val(class_of("_AsyncGenerator", item_of(declared.as_node_mutable()), span));
        }
        return out;  // the checker reports any other annotation
    }

    // `_Pulled(ITER.__aiter__())`, which the checker replaces by ITER itself when that is an async generator.
    AstNode items_of(AstValue iterable) {
        used = true;
        const SourceSpan span = iterable.as_node().span();
        AstNode begin = make_call(node_val(make_attribute(std::move(iterable), "__aiter__", "Load", span)), {}, span);
        AstNode items = make_call(node_val(library_name("_Pulled", span)), node_list(node_val(std::move(begin))), span);
        items.set_field(kAsyncItemsField, AstValue(true));
        return items;
    }

    // `async for TARGET in ITER: BODY else: ORELSE` becomes
    //
    //   __natpy_aiter_N = _Pulled(ITER.__aiter__())
    //   while await __natpy_aiter_N._advance():
    //       TARGET = __natpy_aiter_N._value()
    //       BODY
    //   else: ORELSE
    //   __natpy_aiter_N._abandon()
    //   del __natpy_aiter_N
    //
    // `_advance` is `__anext__` without the exception that ends it (stdlib _async.py), so the end of an async generator
    // raises nothing. Where ITER is a call the loop is the one user of what it gives, which CPython drops, and so closes,
    // as the loop is left: `_abandon`, there and ahead of a `return`.
    void lower_for(AstNode& n, std::vector<AstValue>& out) {
        const SourceSpan span = n.span();
        const std::string it = "__natpy_aiter_" + std::to_string(made_++);
        replace(n.field("iter"));
        replace(n.field("target"));
        const bool sole = n.node("iter").kind() == "Call";
        if (sole) loops_.push_back(it);
        walk_list(n.field("body").as_list_mutable());
        if (sole) loops_.pop_back();
        walk_list(n.field("orelse").as_list_mutable());
        const SourceSpan iter_span = n.node("iter").span();
        AstNode items = items_of(std::move(n.field("iter")));
        if (sole) items.set_field(kSoleUserField, AstValue(true));
        out.push_back(node_val(make_assign(node_val(make_name(it, "Store", span)), node_val(std::move(items)), span)));
        std::vector<AstValue> body;
        body.push_back(node_val(make_assign(std::move(n.field("target")), node_val(call_method(it, "_value", span)), span)));
        for (AstValue& s : n.field("body").as_list_mutable()) body.push_back(std::move(s));
        AstNode loop("While", span);
        loop.set_field("test", node_val(make_await(node_val(call_method(it, "_advance", iter_span)), iter_span)));
        loop.set_field("body", AstValue(std::move(body)));
        loop.set_field("orelse", std::move(n.field("orelse")));
        out.push_back(node_val(std::move(loop)));
        if (sole) out.push_back(node_val(abandon(it, span)));
        AstNode release("Delete", span);
        release.set_field("targets", AstValue(node_list(node_val(make_name(it, "Del", span)))));
        out.push_back(node_val(std::move(release)));
    }

    static AstNode abandon(const std::string& iterator, const SourceSpan& span) {
        AstNode s("Expr", span);
        s.set_field("value", node_val(call_method(iterator, "_abandon", span)));
        return s;
    }

    // ---- classes ----

    static const AstNode* method_named(const AstNode& cls, const std::string& name) {
        for (const AstNode& s : cls.nodes("body")) {
            if ((s.kind() == "FunctionDef" || s.kind() == "AsyncFunctionDef") && s.string_field("name") == name) return &s;
        }
        return nullptr;
    }

    // `T` of `-> Name[T]`, or of `-> Name[_, _, T]`.
    static const AstNode* declared_arg(const AstNode& method, const std::set<std::string>& names) {
        const AstNode* returns = method.child("returns");
        if (returns == nullptr || returns->kind() != "Subscript" || names.count(last_name(*returns)) == 0) return nullptr;
        const AstNode& slice = returns->node("slice");
        if (slice.kind() != "Tuple") return &slice;
        if (slice.list("elts").empty()) return nullptr;
        return &slice.list("elts")[last_name(*returns) == "AsyncGenerator" ? 0 : slice.list("elts").size() - 1].as_node();
    }

    // CPython finds these methods by name; here `await` and `async for` go through the class that declares them, so a class
    // that has them and names no such base is given it.
    void add_async_bases(AstNode& cls) {
        static const std::set<std::string> kNames = {"Awaitable", "AsyncIterator", "AsyncIterable", "AsyncGenerator", "Coroutine"};
        for (const AstNode& b : cls.nodes("bases")) {
            if (kNames.count(last_name(b)) != 0) return;
        }
        const SourceSpan span = cls.span();
        const auto derive = [&](const std::string& base, const AstNode* arg) {
            if (arg == nullptr) return;
            cls.field("bases").as_list_mutable().push_back(node_val(class_of(base, std::move(*clone_ast_node(*arg)), span)));
        };
        if (const AstNode* m = method_named(cls, "__await__")) derive("Awaitable", declared_arg(*m, {"Generator", "Iterator"}));
        if (const AstNode* m = method_named(cls, "__anext__")) {
            derive("AsyncIterator", m->kind() == "AsyncFunctionDef" ? m->child("returns")
                                                                     : declared_arg(*m, {"Awaitable", "Coroutine"}));
        } else if (const AstNode* iter = method_named(cls, "__aiter__")) {
            derive("AsyncIterable", declared_arg(*iter, {"AsyncIterator", "AsyncGenerator"}));
        }
    }

    // `def __await__(self) -> Generator[Any, None, T]`: an awaitable's own steps. What such a generator does is delegate to
    // other awaitables, so it is the `async def` that awaits them: `yield from x.__await__()` and `return x.__await__()`
    // are `await x`, and a bare `yield` is one turn of the loop.
    void lower_await_method(AstNode& n) {
        const AstNode* result = declared_arg(n, {"Generator", "Iterator"});
        if (result == nullptr) return;  // the checker reports the override
        const bool generator = body_contains(n, "Yield") || body_contains(n, "YieldFrom");
        for (AstValue& s : n.field("body").as_list_mutable()) lower_await_steps(s, generator);
        AstNode returns = std::move(*clone_ast_node(*result));
        n.field("returns") = node_val(std::move(returns));
        n = as_kind(n, "AsyncFunctionDef");
        n = lower_def(n);
    }

    void lower_await_steps(AstValue& at, bool generator) {
        AstNode& n = at.as_node_mutable();
        const SourceSpan span = n.span();
        if (n.kind() == "FunctionDef" || n.kind() == "Lambda") return;
        for_each_child_value(n, [&](AstValue& c, const std::string&) { lower_await_steps(c, generator); });
        if (n.kind() == "YieldFrom") {
            AstNode& from = n.field("value").as_node_mutable();
            AstValue awaited = is_await_method(from) ? std::move(from.field("func").as_node_mutable().field("value"))
                                                     : std::move(n.field("value"));
            at = node_val(make_await(std::move(awaited), span));
        } else if (n.kind() == "Yield" && (n.child("value") == nullptr || is_none_literal(n.node("value")))) {
            at = node_val(make_await(node_val(make_call(node_val(library_name("_turn", span)), {}, span)), span));
        } else if (n.kind() == "Return" && !generator && n.child("value") != nullptr && is_await_method(n.node("value"))) {
            AstNode& call = n.field("value").as_node_mutable();
            n.field("value") = node_val(make_await(std::move(call.field("func").as_node_mutable().field("value")), span));
        }
    }
};

bool names_type(const AstNode& type, const std::string& name) {
    return last_name(type) == name || (type.kind() == "Tuple" && any_child(type, [&](const AstNode& t) { return names_type(t, name); }));
}

// `except Exception` lets a CancelledError pass where async is in use (async.md §11).
void mark_handlers(AstNode& n) {
    if (const AstNode* type = n.kind() == "ExceptHandler" ? n.child("type") : nullptr;
        type != nullptr && names_type(*type, "Exception") && !names_type(*type, "BaseException") &&
        !names_type(*type, "CancelledError")) {
        n.set_field(kPassesCancelField, AstValue(true));
    }
    for_each_child_value(n, [](AstValue& c, const std::string&) { mark_handlers(c.as_node_mutable()); });
}

bool names_anywhere(const AstNode& n, const std::string& id) {
    return (n.kind() == "Name" && n.string_field("id") == id) || any_child(n, [&](const AstNode& c) { return names_anywhere(c, id); });
}

// `Generator` is the annotation of `__await__` alone, which took it along: no module has it.
void drop_generator_import(AstNode& module_ast) {
    if (names_anywhere(module_ast, "Generator")) return;
    std::vector<AstValue>& stmts = module_ast.field("body").as_list_mutable();
    for (AstValue& s : stmts) {
        const std::string from = s.as_node().kind() == "ImportFrom" ? s.as_node().string_field("module").value_or("") : "";
        if (from != "typing" && from != "collections.abc") continue;
        std::vector<AstValue>& names = s.as_node_mutable().field("names").as_list_mutable();
        names.erase(std::remove_if(names.begin(), names.end(),
                                   [](const AstValue& a) { return a.as_node().string_field("name") == "Generator"; }),
                    names.end());
    }
    stmts.erase(std::remove_if(stmts.begin(), stmts.end(),
                               [](const AstValue& s) {
                                   return s.as_node().kind() == "ImportFrom" && s.as_node().list("names").empty();
                               }),
                stmts.end());
}

}  // namespace

bool desugar_async(AstNode& module_ast, const std::string& module) {
    const bool is_library = module == kAsyncModule;
    Desugarer desugarer(module_ast, is_library);
    desugarer.walk(module_ast);
    if (is_library || desugarer.used) mark_handlers(module_ast);
    if (is_library || !desugarer.used) return false;
    drop_generator_import(module_ast);
    std::vector<AstValue>& stmts = module_ast.field("body").as_list_mutable();
    const SourceSpan span = stmts.front().as_node().span();
    AstNode alias("alias", span);
    alias.set_field("name", AstValue(std::string(kAsyncModule)));
    alias.set_field("asname", AstValue(std::string(kAsyncModuleAlias)));
    AstNode import("Import", span);
    import.set_field("names", AstValue(node_list(node_val(std::move(alias)))));
    // After the docstring and the `from __future__` imports, which stay first.
    auto at = stmts.begin();
    while (at != stmts.end() && (at->as_node().kind() == "Expr" ||
                                 (at->as_node().kind() == "ImportFrom" && at->as_node().string_field("module") == "__future__"))) {
        ++at;
    }
    if (desugarer.gathers) {
        AstNode asyncio("alias", span);
        asyncio.set_field("name", AstValue(std::string("asyncio")));
        asyncio.set_field("asname", AstValue(std::string(kAsyncioAlias)));
        import.field("names").as_list_mutable().push_back(node_val(std::move(asyncio)));
    }
    stmts.insert(at, node_val(std::move(import)));
    return true;
}

}  // namespace natpy::frontend
