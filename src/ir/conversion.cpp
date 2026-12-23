#include "conversion.h"

namespace natpy::ir {

const char* conversion_name(ConversionKind kind) {
    switch (kind) {
        case ConversionKind::Unbox: return "unbox";
        case ConversionKind::Tuple: return "tuple";
        case ConversionKind::Variance: return "variance";
        case ConversionKind::Box: return "box";
        case ConversionKind::NullableUpcast: return "nullable-upcast";
        case ConversionKind::ExactCast: return "exact-cast";
        case ConversionKind::NoneResult: return "none-result";
        case ConversionKind::NoneToSlot: return "none-to-slot";
    }
    return "?";
}

}  // namespace natpy::ir
