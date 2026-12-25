#include "noexcept_check.h"

#include <cctype>
#include <set>
#include <string_view>
#include <vector>

#include "cpp_text.h"

namespace natpy::codegen {

namespace {

bool is_ident_char(char c) { return std::isalnum(static_cast<unsigned char>(c)) != 0 || c == '_'; }

// The index just past the group opened at `i` (`open` == code[i]), nested groups included.
size_t skip_group(const std::string& code, size_t i, char open, char close) {
    int depth = 0;
    for (; i < code.size(); ++i) {
        if (code[i] == open) ++depth;
        if (code[i] == close && --depth == 0) return i + 1;
    }
    return code.size();
}

size_t skip_space(const std::string& code, size_t i) {
    while (i < code.size() && std::isspace(static_cast<unsigned char>(code[i])) != 0) ++i;
    return i;
}

// A `catch` clause of a `try` statement: its body's braces, `[open, close)`.
struct Handler {
    size_t open;
    size_t close;
};

// The `try` statement whose keyword ends at `i`: the index past its block, the index past its last clause, and
// each clause body. Adds to `captured` each variable a clause stores what the block threw in -- the in-flight
// `std::exception_ptr` (a `finally`), the carrier's or the translated exception (an `except` dispatch): re-raising it
// later throws only what the block threw.
size_t parse_try_statement(const std::string& code, size_t i, std::vector<Handler>& handlers,
                           std::set<std::string>& captured) {
    i = skip_space(code, i);
    if (i >= code.size() || code[i] != '{') return i;
    i = skip_group(code, i, '{', '}');
    for (;;) {
        size_t k = skip_space(code, i);
        if (code.compare(k, 5, "catch") != 0 || (k + 5 < code.size() && is_ident_char(code[k + 5]))) return i;
        k = skip_space(code, k + 5);
        if (k >= code.size() || code[k] != '(') return i;
        k = skip_space(code, skip_group(code, k, '(', ')'));
        if (k >= code.size() || code[k] != '{') return i;
        i = skip_group(code, k, '{', '}');
        handlers.push_back({k, i});
        static const std::string stores[] = {"= std::current_exception()", "= std::move(__natpy_thrown.exc)",
                                             "= NatPy::rt::natpy_translate_foreign()"};
        for (const std::string& store : stores) {
            for (size_t at = code.find(store, k); at != std::string::npos && at < i; at = code.find(store, at + 1)) {
                size_t e = at;
                while (e > k && std::isspace(static_cast<unsigned char>(code[e - 1])) != 0) --e;
                size_t b = e;
                while (b > k && is_ident_char(code[b - 1])) --b;
                if (b < e) captured.insert(code.substr(b, e - b));
            }
        }
    }
}

// When the `[` at `i` opens a lambda, its body's braces `[open, close)`; nullopt for a subscript.
std::optional<Handler> lambda_body(const std::string& code, size_t i) {
    size_t k = skip_space(code, skip_group(code, i, '[', ']'));
    if (k < code.size() && code[k] == '(') k = skip_group(code, k, '(', ')');
    // Specifiers and a trailing return type (`mutable`, `noexcept`, `-> Ref<T>`) up to the body.
    while (k < code.size() && (is_ident_char(code[k]) || std::isspace(static_cast<unsigned char>(code[k])) != 0 ||
                               std::string_view(":<>*&,-").find(code[k]) != std::string_view::npos)) {
        ++k;
    }
    if (k >= code.size() || code[k] != '{') return std::nullopt;
    return Handler{k, skip_group(code, k, '{', '}')};
}

// Whether `arg`, a call argument, is a numeric literal that is nonzero (`nonzero`) or, otherwise, not negative.
bool literal_rules_out_raise(std::string_view arg, bool nonzero) {
    auto trim = [](std::string_view v) {
        while (!v.empty() && (std::isspace(static_cast<unsigned char>(v.front())) != 0 || v.front() == '(')) {
            v.remove_prefix(1);
        }
        while (!v.empty() && (std::isspace(static_cast<unsigned char>(v.back())) != 0 || v.back() == ')')) {
            v.remove_suffix(1);
        }
        return v;
    };
    // Codegen spells a literal operand `INT64_C(2)` or `static_cast<double>(2.0)`, possibly negated.
    auto unwrap = [&](std::string_view v) {
        for (;;) {
            v = trim(v);
            if (v.starts_with("static_cast<")) {
                size_t close = v.find('>');
                if (close == std::string_view::npos) return v;
                v = v.substr(close + 1);
            } else if (v.starts_with("INT64_C") || v.starts_with("UINT64_C")) {
                v = v.substr(v.find('C') + 1);
            } else {
                return v;
            }
        }
    };
    arg = unwrap(arg);
    bool negative = !arg.empty() && arg.front() == '-';
    if (negative) arg = unwrap(arg.substr(1));
    if (arg.empty() || (std::isdigit(static_cast<unsigned char>(arg.front())) == 0 && arg.front() != '.')) {
        return false;
    }
    bool any_nonzero = false;
    for (char c : arg) {
        if (c == 'e' || c == 'E') break;
        if (c >= '1' && c <= '9') any_nonzero = true;
        if (!is_ident_char(c) && c != '.') return false;
    }
    return nonzero ? any_nonzero : !negative;
}

struct ScanMode {
    bool skip_lambdas;  // a lambda body runs when the closure is called; an immediately invoked one runs here
    bool glue;          // also reject the checked accessors and conversions hand-written glue might call
};

// The scan both entry points share, over `[i, end)` of `code` (literals already blanked). Inside a `catch` body
// (`in_handler`) a bare `throw;` rethrows what the skipped block threw, which S5.7 judged. Runtime helpers are
// recognized only `rt::`-qualified, so a user function of the same name is not one.
std::optional<std::string> scan(const std::string& code, size_t i, size_t end, ScanMode mode, bool in_handler,
                                std::set<std::string>& captured) {
    static const std::set<std::string_view> divisions = {
        "natpy_ifloordiv", "natpy_ffloordiv", "natpy_truediv",      "natpy_imod",     "natpy_fmod",
        "natpy_native_ifloordiv", "natpy_native_imod", "natpy_arith_floordiv", "natpy_arith_mod"};
    static const std::set<std::string_view> shifts = {"natpy_native_shl", "natpy_native_shr", "natpy_arith_shl",
                                                      "natpy_arith_shr"};
    static const std::set<std::string_view> raising = {"natpy_native_index", "natpy_raise", "natpy_raise_new",
                                                          "natpy_raise_lit", "natpy_raise_built", "natpy_raise_from"};
    static const std::set<std::string_view> glue_calls = {
        "natpy_unbox", "natpy_cast_object", "natpy_normalize_and_check_index", "stoi", "stol", "stoll", "stoul",
        "stoull", "stof", "stod", "stold"};
    static const std::set<std::string_view> glue_members = {"at", "value", "unwrap"};
    while (i < end) {
        if (code[i] == '[') {
            std::optional<Handler> body = lambda_body(code, i);
            if (!body.has_value()) {
                ++i;
                continue;
            }
            size_t after = skip_space(code, body->close);
            if (!mode.skip_lambdas || (after < end && code[after] == '(')) {
                if (auto v = scan(code, body->open + 1, body->close - 1, mode, false, captured)) return v;
            }
            i = body->close;
            continue;
        }
        if (!is_ident_char(code[i]) || std::isdigit(static_cast<unsigned char>(code[i])) != 0 ||
            (i > 0 && is_ident_char(code[i - 1]))) {
            ++i;
            continue;
        }
        size_t j = i;
        while (j < end && is_ident_char(code[j])) ++j;
        std::string_view id(code.data() + i, j - i);
        const bool runtime = i >= 4 && code.compare(i - 4, 4, "rt::") == 0;
        if (id == "try") {
            std::vector<Handler> handlers;
            i = parse_try_statement(code, j, handlers, captured);
            for (const Handler& h : handlers) {
                if (auto v = scan(code, h.open + 1, h.close - 1, mode, true, captured)) return v;
            }
            continue;
        }
        // Re-raising what a skipped block threw (a `finally`'s rethrow, an `except` dispatch's bare `raise` or miss).
        if (id == "rethrow_exception" || (runtime && id == "natpy_reraise")) {
            size_t k = skip_space(code, j);
            size_t close = k < end && code[k] == '(' ? skip_group(code, k, '(', ')') : k;
            std::string arg = close > k + 1 ? code.substr(k + 1, close - k - 2) : std::string();
            arg = arg.substr(0, arg.find(','));
            arg.erase(0, arg.find_first_not_of(" \t\n"));
            arg.erase(arg.find_last_not_of(" \t\n") + 1);
            if (captured.count(arg) == 0) return std::string(id);
            i = close;
            continue;
        }
        if (id == "throw") {
            if (!(in_handler && skip_space(code, j) < end && code[skip_space(code, j)] == ';')) return std::string(id);
        }
        if (runtime && (id.starts_with("natpy_throw_") || raising.count(id) != 0)) return std::string(id);
        if (mode.glue) {
            const bool member = i > 0 && (code[i - 1] == '.' || (i > 1 && code[i - 2] == '-' && code[i - 1] == '>'));
            size_t k = skip_space(code, j);
            if (k < end && code[k] == '<') k = skip_space(code, skip_group(code, k, '<', '>'));
            const bool called = k < end && code[k] == '(';
            if (called && ((member && glue_members.count(id) != 0) || (!member && glue_calls.count(id) != 0))) {
                return member ? "." + std::string(id) + "()" : std::string(id);
            }
        }
        const bool division = runtime && divisions.count(id) != 0;
        if (division || (runtime && shifts.count(id) != 0)) {
            size_t k = skip_space(code, j);
            if (k < end && code[k] == '<') k = skip_space(code, skip_group(code, k, '<', '>'));
            if (k >= end || code[k] != '(') return std::string(id);
            size_t close = skip_group(code, k, '(', ')');
            // The divisor or count is the last top-level argument.
            size_t last = k + 1;
            int depth = 0;
            for (size_t p = k + 1; p + 1 < close; ++p) {
                char c = code[p];
                if (c == '(' || c == '[' || c == '{') ++depth;
                if (c == ')' || c == ']' || c == '}') --depth;
                if (c == ',' && depth == 0) last = p + 1;
            }
            if (!literal_rules_out_raise(std::string_view(code).substr(last, close - 1 - last), division)) {
                return std::string(id);
            }
        }
        i = j;
    }
    return std::nullopt;
}

}  // namespace

std::optional<std::string> noexcept_definition_violation(const std::string& definition) {
    const std::string code = blank_comments_and_literals(definition);
    // The body starts at the definition's first `{`; the signature before it carries no code.
    size_t i = code.find('{');
    if (i == std::string::npos) return std::nullopt;
    std::set<std::string> captured;
    return scan(code, i + 1, code.size(), ScanMode{/*skip_lambdas=*/true, /*glue=*/false}, false, captured);
}

std::optional<std::string> noexcept_glue_violation(const std::string& glue) {
    const std::string code = blank_comments_and_literals(glue);
    std::set<std::string> captured;
    return scan(code, 0, code.size(), ScanMode{/*skip_lambdas=*/false, /*glue=*/true}, false, captured);
}

}  // namespace natpy::codegen
