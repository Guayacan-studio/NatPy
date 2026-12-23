#include "conversion.h"

namespace natpy::ir {

const char* conversion_name(ConversionKind kind) {
    switch (kind) {
        case ConversionKind::Unbox: return "unbox";
        case ConversionKind::Unwrap: return "unwrap";
        case ConversionKind::FromObject: return "from-object";
        case ConversionKind::Downcast: return "downcast";
        case ConversionKind::Tuple: return "tuple";
        case ConversionKind::Variance: return "variance";
        case ConversionKind::Number: return "number";
        case ConversionKind::Box: return "box";
        case ConversionKind::Upcast: return "upcast";
        case ConversionKind::NullableUpcast: return "nullable-upcast";
        case ConversionKind::ExactCast: return "exact-cast";
        case ConversionKind::NoneResult: return "none-result";
        case ConversionKind::NoneToSlot: return "none-to-slot";
    }
    return "?";
}

}  // namespace natpy::ir
