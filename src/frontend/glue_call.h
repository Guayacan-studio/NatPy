// glue_call.h -- the shape of an `__emit_cpp__` call (docs/04-compiler-internals/cpp-glue.md).
#pragma once

#include <optional>
#include <string>
#include <vector>

#include "ast.h"

namespace natpy::frontend {

struct GlueCall {
    struct Argument {
        std::string name;  // empty for a `**mapping`
        const AstNode* value = nullptr;
    };
    std::string text;
    // The values the C++ reads, by the name it reads each under, in evaluation order. With any, the text reads no
    // other local of the function.
    std::vector<Argument> args;
    // Whether the C++ may store a field of a NatPy object, run code that does, or take or release a lock.
    bool stores = true;
    // Whether it promises that no exception leaves the C++.
    bool nothrow = false;
    // `stores` or `nothrow` given something other than `True` or `False`.
    const AstNode* bad_option = nullptr;
};

// `call` as `__emit_cpp__("text", ...)` or `__emit_cpp__[T]("text", ...)`; nullopt for any other call. The name may be
// shadowed: whoever types the call checks that.
std::optional<GlueCall> glue_call(const AstNode& call);

// The same of a statement, whose value is the call, or of the call itself.
GlueCall glue_of(const AstNode* node);

}  // namespace natpy::frontend
