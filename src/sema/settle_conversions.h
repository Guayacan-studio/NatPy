// settle_conversions.h -- the conversions of a display's elements, decided once its type is final
// (docs/04-compiler-internals/conversion-ir.md §3).
#pragma once

#include <functional>
#include <optional>

#include "../ir/typed_ir.h"

namespace natpy::sema {

// Gives each element of every list, set and dict display in `module` its slot -- the display's own element, key or
// value type -- and the `Box` step an `object` slot needs. Runs after the bodies are checked: until then a display
// may still be retargeted to the slot it flows into. `type_of` resolves a type argument.
void settle_display_elements(natpy::ir::TypedModule& module,
                             const std::function<std::optional<ResolvedType>(const TypeId&)>& type_of);

}  // namespace natpy::sema
