// module_refs.h -- resolves module-qualified references that do not name a symbol the
// named module declares itself (docs/03-semantics/modules.md §2a, §2b).
//
// Before the import graph is built, references to a module nested under another (`os.path`):
//
// Python reaches a submodule three ways, all handled here:
//   import a.b.c ; a.b.c.f()      the chain `a.b.c` names the module
//   import a     ; a.b.f()        `a.b` is a module (no symbol `b` in `a`)
//   from a import b ; b.f()       `b` is a module, not a symbol of `a`
// The first two rewrite the attribute chain into one `Name` spelling the
// dotted module (`a.b`), which the checker and codegen already resolve like any
// other import binding, and add the import edge when the source did not write it.
// The third turns the symbol import into a module import bound to `b`.
//
// Per module, right before its interface is resolved, `m.X` where `m` only re-exports `X`
// (`os.PathLike`, `typing.Sequence`) is retargeted at the origin module, so the checker and
// codegen see the declaring module's own symbol.
#pragma once

#include <functional>
#include <map>
#include <optional>
#include <set>
#include <string>
#include <utility>

#include "../frontend/outline.h"

namespace natpy::graph {

// `module_exists(m)` is true for a project module or a library-bundle module;
// `defines_symbol(m, name)` is true when module `m` itself declares or
// re-exports `name`, which then wins over a submodule of the same name.
void resolve_submodule_references(std::map<std::string, natpy::frontend::ModuleOutline>& outlines,
                                  const std::function<bool(const std::string&)>& module_exists,
                                  const std::function<bool(const std::string&, const std::string&)>& defines_symbol);

// What a module-qualified `m.name` stands for: the declaring module and name (the origin after
// following a re-export) and the kind of symbol.
struct ModuleSymbolRef {
    enum class Kind { Class, Function, Variable, Other };
    std::string module;
    std::string name;
    Kind kind = Kind::Other;
};

// `resolve_symbol(m, name)` describes `m.name` for a resolved module `m`, or nullopt for an unknown
// module, an undeclared name, a decorator or a compiler intrinsic. Rewrites `outline`'s attribute
// references in place:
//   - a re-exported `m.X` is retargeted at the origin module (`os.PathLike` -> `builtins._PathLike`),
//     imported under the alias `@<module>`, which no source identifier can collide with;
//   - a class used as the base of another attribute (`m.Cls.make`, `m.Color.RED`) and a function
//     used as a value (`f = m.helper`, `apply(os.getcwd)`) become a bare name bound by a
//     synthesized implicit `from <module> import <name> as _q_...`, so they take the same path as
//     the from-imported spelling.
void resolve_module_qualified_references(
    natpy::frontend::ModuleOutline& outline,
    const std::function<std::optional<ModuleSymbolRef>(const std::string&, const std::string&)>& resolve_symbol);

}  // namespace natpy::graph
