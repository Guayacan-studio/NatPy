#pragma once

// Text rendering of an in-flight or held exception for `traceback.py` (docs/05-stdlib/modules.md's `traceback` row).
// NatPy keeps no frames, so a rendered exception is the "Type: message" line CPython prints last, preceded by the
// `cause` / `context` chain with CPython's connecting sentences. `natpy_rt_current_exception_text` reads the exception
// being handled (natpy_handled_exception), which a handler body -- and every function it calls -- sees.

#include <cstdio>
#include <string>
#include <string_view>
#include <vector>

#include "exceptions.h"

namespace NatPy {
namespace rt {

// "Type: message", "Type" when the message is empty; the module is spelled out unless it is `builtins`.
inline std::string natpy_rt_exception_line(Exception& e) {
    Ref<type> cls = e.__class__();
    std::string name(cls->__name__);
    const std::string module(cls->__module__);
    if (!module.empty() && module != "builtins" && module != "__main__") name = module + "." + name;
    const std::string msg = e.natpy_dynamic_str_utf8();
    if (!msg.empty()) name += ": " + msg;
    return name;
}

inline void natpy_rt_format_exception_into(Exception& e, bool chain, std::vector<const Exception*>& seen,
                                           std::string& out) {
    seen.push_back(&e);
    auto already = [&](const Exception* p) {
        for (const Exception* s : seen) {
            if (s == p) return true;
        }
        return false;
    };
    if (chain) {
        if (!e.cause.is_none() && !already(e.cause.operator->())) {
            natpy_rt_format_exception_into(*e.cause.operator->(), chain, seen, out);
            out += "\nThe above exception was the direct cause of the following exception:\n\n";
        } else if (!e.suppress_context && !e.context.is_none() && !already(e.context.operator->())) {
            natpy_rt_format_exception_into(*e.context.operator->(), chain, seen, out);
            out += "\nDuring handling of the above exception, another exception occurred:\n\n";
        }
    }
    out += natpy_rt_exception_line(e);
    out += "\n";
}

inline std::string natpy_rt_format_exception(Exception& e, bool chain) {
    std::vector<const Exception*> seen;
    std::string out;
    natpy_rt_format_exception_into(e, chain, seen, out);
    return out;
}

// The handled exception rendered like `natpy_rt_format_exception`, or CPython's `NoneType: None` when none is.
inline std::string natpy_rt_current_exception_text(bool chain) {
    Exception* e = natpy_handled_exception();
    if (e == nullptr) return "NoneType: None\n";
    return natpy_rt_format_exception(*e, chain);
}

// An exception escaping the program -- a binary's `main`, a library's C entry point -- reported on stderr the way
// CPython reports it, without frames, after `prefix`. Called from inside a catch handler.
inline void natpy_rt_report_uncaught(const char* prefix) noexcept {
    try {
        Ref<Exception> e = natpy_translate_foreign();
        std::string text = natpy_rt_format_exception(*e, true);
        std::fprintf(stderr, "%s%s", prefix, text.c_str());
    } catch (...) {
        std::fprintf(stderr, "%san exception escaped\n", prefix);
    }
}

}  // namespace rt
}  // namespace NatPy
