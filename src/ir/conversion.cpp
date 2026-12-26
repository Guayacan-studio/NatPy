#include "conversion.h"

#include <iterator>

namespace natpy::ir {

const char* conversion_name(ConversionKind kind) {
    static constexpr const char* kNames[] = {  // in the order of the enum
        "unbox", "unwrap",          "from-object", "downcast",    "tuple",        "variance", "number",
        "box",   "upcast", "nullable-upcast", "exact-cast", "none-result", "none-to-slot",
    };
    static_assert(std::size(kNames) == static_cast<size_t>(ConversionKind::NoneToSlot) + 1);
    return kNames[static_cast<size_t>(kind)];
}

}  // namespace natpy::ir
