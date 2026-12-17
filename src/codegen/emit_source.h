// emit_source.h -- S6b: source emission (see
// docs/04-compiler-internals/pipeline.md "S6b -- Source emission" and
// docs/99-codegen-reference/mapping-tables.md).
//
// Renders a module's `<module>.cpp` content from its Typed Module IR (S5's
// output), using the ResolvedInterface for signatures (return types,
// parameter lists, dunder-method shape) the same way emit_header.cpp does.
// Also takes the module's own ModuleOutline and the whole build's resolved
// interfaces: some constructs (a bare `list()`/`dict()` call, a static/
// classmethod call target, a value-vs-reference dispatch decision) need to
// re-classify a type or a name the same way S4's resolver did, and S6 has
// the whole build's interfaces sitting around (driver.cpp threads them
// through already) rather than just the narrower per-import view S4 used.
#pragma once

#include <map>
#include <optional>
#include <set>
#include <stdexcept>
#include <string>

#include "../frontend/outline.h"
#include "../ir/typed_ir.h"
#include "../sema/interface.h"

namespace natpy::codegen {

// A function emitted `noexcept` whose emitted definition may still throw: S5.7 and codegen disagree. The driver
// reports it as an internal compiler error, exit code 4 (noexcept-inference.md §8).
class NoexceptViolation : public std::logic_error {
public:
    using std::logic_error::logic_error;
};

// `emit_line_directives`: emit `#line <n> "<file>.py"` before each statement
// (mapping generated C++ back to the original Python source for debuggers
// and backtraces -- see cli.md's `--no-line-directives`), reset back to the
// generated `.cpp` file at the end of each function/method/constructor body.
// Default true; the driver passes `!config.no_line_directives`.
// `type_descriptor_definitions`: the out-of-line per-class `type` descriptor
// constructors and `s__class__()` bodies produced by emit_header's matching
// `out_cpp_definitions` out-parameter, spliced verbatim into this module's
// namespace ahead of everything else it emits. The two must come from the
// same emit_header call for the same module -- emit_header decides which
// classes get the split (non-generic only), and this text is the other half
// of exactly those declarations.
std::string emit_source(const natpy::ir::TypedModule& typed, const natpy::sema::ResolvedInterface& own_interface,
                         const natpy::frontend::ModuleOutline& outline,
                         const std::map<std::string, natpy::sema::ResolvedInterface>& all_interfaces,
                         bool emit_line_directives = true,
                         const std::string& type_descriptor_definitions = "", bool forward_decl_imports = false);


// The typed IR of one default value (parameter default, dataclass field default, `default_factory` lambda body:
// `typed.default_values[&default_ast]`) as a single C++ expression of `target`'s storage type; nullopt when the
// checker stored none for `default_ast` (a `None` default, or one from another module). `active_type_params` and
// `enum_bounds` are the enclosing generic scope's (AnnotationContext's fields of the same name), so a nested `T`
// in the default's own type renders as the template parameter.
std::optional<std::string> render_typed_default_value(const natpy::ir::TypedModule& typed,
                                                      const natpy::sema::ResolvedInterface& own_interface,
                                                      const natpy::frontend::ModuleOutline& outline,
                                                      const std::map<std::string, natpy::sema::ResolvedInterface>& all_interfaces,
                                                      const natpy::frontend::AstNode& default_ast,
                                                      const natpy::sema::ResolvedType& target,
                                                      const std::set<std::string>& active_type_params,
                                                      const std::map<std::string, natpy::sema::EnumKind>& enum_bounds);

// How a generic method's definition is spliced into the header: whole inside the class body (`InClass`), or, for a
// member of a class template or a member template, as an in-class declaration (`Declaration`, carrying the parameter
// defaults) plus a `C<T>::m` / `C::m` definition written after every class of the module (`OutOfClass`), so its body
// sees each of them complete.
enum class GenericSplice { InClass, Declaration, OutOfClass };

std::string render_generic_definition(const natpy::ir::TypedModule& typed,
                                       const natpy::sema::ResolvedInterface& own_interface,
                                       const natpy::frontend::ModuleOutline& outline,
                                       const std::map<std::string, natpy::sema::ResolvedInterface>& all_interfaces,
                                       const std::string& qname, bool add_override = false,
                                       bool emit_line_directives = true,
                                       GenericSplice splice = GenericSplice::InClass);

// The `@__inline__` definition of the free function or method `qname` (a TypedModule::functions key), spelled
// `inline R f(...) {...}` / `inline R C::m(...) {...}` with every type fully qualified, to be written inside the
// module's namespace in its header (emit_header.h's function_defined_in_header / member_defined_in_header).
std::string render_header_inline_definition(const natpy::ir::TypedModule& typed,
                                            const natpy::sema::ResolvedInterface& own_interface,
                                            const natpy::frontend::ModuleOutline& outline,
                                            const std::map<std::string, natpy::sema::ResolvedInterface>& all_interfaces,
                                            const std::string& qname, bool emit_line_directives = true);

}  // namespace natpy::codegen
