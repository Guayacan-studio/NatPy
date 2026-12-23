#include "override_binding.h"

namespace natpy::sema {

using natpy::frontend::ParamKind;

namespace {
bool is_positional(const ResolvedParam& p) {
    return p.kind == ParamKind::PositionalOnly || p.kind == ParamKind::PositionalOrKeyword;
}

std::optional<size_t> index_of_kind(const std::vector<ResolvedParam>& params, ParamKind kind) {
    for (size_t i = 0; i < params.size(); ++i) {
        if (params[i].kind == kind) return i;
    }
    return std::nullopt;
}
}  // namespace

OverrideBinding bind_override(const std::vector<ResolvedParam>& base, const std::vector<ResolvedParam>& own) {
    OverrideBinding out;
    out.params.resize(own.size());
    auto fail = [&](std::string why) {
        if (out.problem.empty()) out.problem = std::move(why);
    };
    std::vector<size_t> base_positional;
    std::vector<size_t> own_positional;
    for (size_t i = 0; i < base.size(); ++i) {
        if (is_positional(base[i])) base_positional.push_back(i);
    }
    for (size_t i = 0; i < own.size(); ++i) {
        if (is_positional(own[i])) own_positional.push_back(i);
    }
    const std::optional<size_t> own_vararg = index_of_kind(own, ParamKind::VarArg);
    const std::optional<size_t> own_kwarg = index_of_kind(own, ParamKind::KwArg);
    const std::optional<size_t> base_kwarg = index_of_kind(base, ParamKind::KwArg);
    out.base_vararg = index_of_kind(base, ParamKind::VarArg);

    std::vector<bool> filled(own.size(), false);
    auto fill = [&](size_t own_index, size_t base_index) {
        filled[own_index] = true;
        out.params[own_index] = {OverrideBinding::Source::Argument, base_index};
        if (base[base_index].has_default && !own[own_index].has_default) {
            fail("requires '" + own[own_index].name + "', which a call may omit there");
        }
    };
    for (size_t i = 0; i < base_positional.size(); ++i) {
        const ResolvedParam& bp = base[base_positional[i]];
        if (i < own_positional.size()) {
            fill(own_positional[i], base_positional[i]);
        } else if (own_vararg.has_value() && !bp.has_default) {
            out.collected.push_back(base_positional[i]);
        } else if (own_vararg.has_value()) {
            // Whether the call gave it is not known in the override, and `*args` would show it.
            fail("collects '" + bp.name + "', which a call may omit there, in '*" + own[*own_vararg].name + "'");
        } else {
            fail("takes no parameter for '" + bp.name + "'");
        }
    }
    for (size_t i = 0; i < base.size(); ++i) {
        if (base[i].kind != ParamKind::KeywordOnly) continue;
        std::optional<size_t> target;
        for (size_t j = 0; j < own.size(); ++j) {
            if (own[j].name == base[i].name && !filled[j] &&
                (own[j].kind == ParamKind::KeywordOnly || own[j].kind == ParamKind::PositionalOrKeyword)) {
                target = j;
            }
        }
        if (target.has_value()) {
            fill(*target, i);
        } else {
            fail("takes no parameter named '" + base[i].name + "'");
        }
    }
    if (out.base_vararg.has_value() && !own_vararg.has_value()) {
        fail("takes no '*" + base[*out.base_vararg].name + "'");
    }
    if (base_kwarg.has_value() && !own_kwarg.has_value()) fail("takes no '**" + base[*base_kwarg].name + "'");
    for (size_t j = 0; j < own.size(); ++j) {
        if (own[j].kind == ParamKind::VarArg) {
            out.params[j].source = OverrideBinding::Source::Collect;
        } else if (own[j].kind == ParamKind::KwArg) {
            out.params[j].source = OverrideBinding::Source::Empty;
            if (base_kwarg.has_value()) out.params[j] = {OverrideBinding::Source::Argument, *base_kwarg};
        } else if (!filled[j]) {
            if (!own[j].has_default) {
                fail("requires a parameter '" + own[j].name + "' that method does not have");
            } else if (out.base_vararg.has_value() && is_positional(own[j])) {
                fail("adds '" + own[j].name + "', which an item of the call's '*" + base[*out.base_vararg].name +
                     "' may fill");
            } else if (base_kwarg.has_value() && own[j].kind != ParamKind::PositionalOnly) {
                fail("adds '" + own[j].name + "', which an entry of the call's '**" + base[*base_kwarg].name +
                     "' may fill");
            }
        }
    }
    return out;
}

}  // namespace natpy::sema
