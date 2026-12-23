#pragma once

// The Euclidean norm of `math.hypot` / `math.dist` (docs/05-stdlib/modules.md's `math` row): a port of CPython 3.14's
// `vector_norm` (Modules/mathmodule.c), so the result is bit-identical to CPython's. Coordinates are scaled by a power
// of two so no square overflows or underflows, squared and summed in double-double arithmetic (Dekker's error-free
// product through `fma`, Neumaier's compensated sum), rooted, and corrected by one differential step; the result is
// within one ulp of the exact norm and usually correctly rounded.

#include <cfloat>
#include <cmath>
#include <vector>

#include "export.h"

namespace NatPy {
namespace rt {

namespace math_detail {

struct DoubleLength {
    double hi;
    double lo;
};

inline DoubleLength dl_fast_sum(double a, double b) {
    NATPY_RT_ROUND_EACH_OP
    const double x = a + b;
    const double y = (a - x) + b;
    return {x, y};
}

inline DoubleLength dl_mul(double x, double y) {
    NATPY_RT_ROUND_EACH_OP
    const double z = x * y;
    const double zz = std::fma(x, y, -z);
    return {z, zz};
}

}  // namespace math_detail

// `vec` holds finite coordinates, `max` their largest absolute value (positive, finite, `vec.size() >= 2`).
// Subnormal-only inputs are rescaled by `DBL_MIN` and the norm rescaled back, as CPython does.
inline double natpy_rt_vector_norm(std::vector<double>& vec, double max) {
    NATPY_RT_ROUND_EACH_OP
    using math_detail::dl_fast_sum;
    using math_detail::dl_mul;
    using math_detail::DoubleLength;
    if (max == 0.0 || vec.size() <= 1) return max;
    int max_e = 0;
    std::frexp(max, &max_e);
    if (max_e < -1023) {
        for (double& v : vec) v /= DBL_MIN;
        return DBL_MIN * natpy_rt_vector_norm(vec, max / DBL_MIN);
    }
    const double scale = std::ldexp(1.0, -max_e);
    double csum = 1.0;
    double frac1 = 0.0;
    double frac2 = 0.0;
    for (double v : vec) {
        const double x = v * scale;
        DoubleLength pr = dl_mul(x, x);
        DoubleLength sm = dl_fast_sum(csum, pr.hi);
        csum = sm.hi;
        frac1 += pr.lo;
        frac2 += sm.lo;
    }
    double h = std::sqrt(csum - 1.0 + (frac1 + frac2));
    DoubleLength pr = dl_mul(-h, h);
    DoubleLength sm = dl_fast_sum(csum, pr.hi);
    csum = sm.hi;
    frac1 += pr.lo;
    frac2 += sm.lo;
    const double x = csum - 1.0 + (frac1 + frac2);
    h += x / (2.0 * h);
    return h / scale;
}

}  // namespace rt
}  // namespace NatPy
