#include "cpp_text.h"

#include <cctype>
#include <string_view>
#include <utility>
#include <vector>

namespace natpy::codegen {

namespace {

bool is_ident_char(char c) { return std::isalnum(static_cast<unsigned char>(c)) != 0 || c == '_'; }

size_t skip_space(const std::string& code, size_t i) {
    while (i < code.size() && std::isspace(static_cast<unsigned char>(code[i])) != 0) ++i;
    return i;
}

// Whether the identifier ending just before `i` is a string/character literal encoding prefix.
bool literal_prefix_before(const std::string& s, size_t i) {
    size_t b = i;
    while (b > 0 && is_ident_char(s[b - 1])) --b;
    std::string_view p(s.data() + b, i - b);
    return p.empty() || p == "u8" || p == "u" || p == "U" || p == "L";
}

// Whether the `[` at `i` of `code` (literals blanked) introduces a lambda rather than subscripting, sizing an array,
// naming `operator[]` or opening a structured binding: an introducer never follows an operand -- `)`, `]`, a
// literal, or an identifier other than an expression-introducing keyword.
bool opens_lambda(const std::string& code, size_t i) {
    size_t prev = i;
    while (prev > 0 && std::isspace(static_cast<unsigned char>(code[prev - 1])) != 0) --prev;
    if (prev == 0) return true;
    const char p = code[prev - 1];
    if (p == ')' || p == ']' || p == '"' || p == '\'') return false;
    if (!is_ident_char(p)) return true;
    size_t word = prev;
    while (word > 0 && is_ident_char(code[word - 1])) --word;
    const std::string_view keyword(code.data() + word, prev - word);
    return keyword == "return" || keyword == "co_return" || keyword == "co_yield" || keyword == "throw";
}

}  // namespace

std::string shorten_module_names(const std::string& text, const std::set<std::string>& names) {
    static const std::string kRoot = "NatPy::";
    static const std::string_view kOpen = "namespace NatPy {";
    static const std::string_view kClose = "}  // namespace NatPy";
    const std::string code = blank_comments_and_literals(text);
    std::string out;
    out.reserve(text.size());
    bool inside = false;
    bool directive = false;  // of a preprocessor directive, or one it continues on
    for (size_t from = 0; from < text.size();) {
        const size_t end = std::min(text.find('\n', from), text.size());
        const std::string_view line(text.data() + from, end - from);
        if (line.empty() && out.ends_with("\n\n")) {  // one blank line separates as well as several
            from = end + 1;
            continue;
        }
        if (line == kOpen) inside = true;
        if (line.starts_with(kClose)) inside = false;
        directive = line.starts_with("#") || directive;
        size_t at = from;
        while (inside && !directive) {
            const size_t next = code.find(kRoot, at);
            if (next == std::string::npos || next >= end) break;
            size_t name_end = next + kRoot.size();
            while (name_end < end && is_ident_char(code[name_end])) ++name_end;
            const bool qualified = next > 0 && (is_ident_char(code[next - 1]) || code[next - 1] == ':');
            const bool found = !qualified && code.compare(name_end, 2, "::") == 0 &&
                               names.count(code.substr(next + kRoot.size(), name_end - next - kRoot.size())) != 0;
            out.append(text, at, next - at);
            if (!found) out += kRoot;
            at = next + kRoot.size();
        }
        out.append(text, at, end - at);
        if (end < text.size()) out += '\n';
        directive = directive && line.ends_with("\\");
        from = end + 1;
    }
    return out;
}

std::string blank_comments_and_literals(std::string code) {
    const size_t n = code.size();
    auto blank = [&](size_t from, size_t to) {
        for (size_t k = from; k < to && k < n; ++k) {
            if (code[k] != '\n') code[k] = ' ';
        }
    };
    size_t i = 0;
    while (i < n) {
        char c = code[i];
        char next = i + 1 < n ? code[i + 1] : '\0';
        if (c == '/' && next == '/') {
            size_t e = code.find('\n', i);
            e = e == std::string::npos ? n : e;
            blank(i, e);
            i = e;
        } else if (c == '/' && next == '*') {
            size_t e = code.find("*/", i + 2);
            e = e == std::string::npos ? n : e + 2;
            blank(i, e);
            i = e;
        } else if (c == 'R' && next == '"' && literal_prefix_before(code, i)) {
            size_t open = code.find('(', i + 2);
            if (open == std::string::npos) return code;
            std::string close = ")" + code.substr(i + 2, open - i - 2) + "\"";
            size_t e = code.find(close, open + 1);
            e = e == std::string::npos ? n : e + close.size();
            blank(i + 2, e - 1);
            i = e;
        } else if (c == '"' || (c == '\'' && (i == 0 || !is_ident_char(code[i - 1]) || literal_prefix_before(code, i)))) {
            size_t k = i + 1;
            while (k < n && code[k] != c) k += code[k] == '\\' ? 2 : 1;
            blank(i + 1, k);
            i = k + 1;
        } else {
            ++i;
        }
    }
    return code;
}

std::string strip_capture_default(std::string text) {
    const std::string code = blank_comments_and_literals(text);
    // A lambda's body is the first `{` after its introducer at the introducer's own `(`/`[` nesting; a brace in its
    // capture list or parameter list is deeper.
    std::vector<size_t> pending;    // per introducer whose body has not opened yet, the nesting it stands at
    std::vector<bool> braces;       // per open `{`, whether it opened a lambda body
    std::vector<std::pair<size_t, size_t>> erased;  // [from, to) ranges of `text` to drop, in order
    size_t nesting = 0;
    size_t lambda_depth = 0;
    for (size_t i = 0; i < code.size(); ++i) {
        const char c = code[i];
        if (c == '[' && opens_lambda(code, i)) {
            pending.push_back(nesting);
            const size_t first = skip_space(code, i + 1);
            if (lambda_depth == 0 && first < code.size() && (code[first] == '&' || code[first] == '=')) {
                const size_t after = skip_space(code, first + 1);
                if (after < code.size() && code[after] == ']') {
                    erased.emplace_back(i + 1, after);  // `[&]` -> `[]`
                } else if (after < code.size() && code[after] == ',') {
                    erased.emplace_back(i + 1, skip_space(code, after + 1));  // `[=, x = e]` -> `[x = e]`
                }
            }
        }
        if (c == '(' || c == '[') {
            ++nesting;
        } else if ((c == ')' || c == ']') && nesting > 0) {
            --nesting;
        } else if (c == '{') {
            const bool body = !pending.empty() && pending.back() == nesting;
            if (body) {
                pending.pop_back();
                ++lambda_depth;
            }
            braces.push_back(body);
        } else if (c == '}' && !braces.empty()) {
            if (braces.back()) --lambda_depth;
            braces.pop_back();
        }
    }
    for (auto it = erased.rbegin(); it != erased.rend(); ++it) text.erase(it->first, it->second - it->first);
    return text;
}

bool retarget_this(std::string& text, const std::string& handle) {
    static const std::string kSelfRef = "NatPy::rt::natpy_self_ref(this)";
    const std::string code = blank_comments_and_literals(text);
    std::string out;
    size_t copied = 0;
    for (size_t i = code.find("this"); i != std::string::npos; i = code.find("this", i + 4)) {
        const size_t end = i + 4;
        if ((i != 0 && is_ident_char(code[i - 1])) || (end < code.size() && is_ident_char(code[end]))) continue;
        const size_t call = kSelfRef.size() - 5;  // up to and including the `(` of `natpy_self_ref(`
        if (i >= copied + call && code.compare(i - call, kSelfRef.size(), kSelfRef) == 0) {
            out.append(text, copied, i - call - copied).append(handle);
            copied = end + 1;
        } else {
            out.append(text, copied, i - copied).append(handle);
            if (code.compare(end, 2, "->") != 0) out += ".operator->()";
            copied = end;
        }
    }
    if (copied == 0) return false;
    out.append(text, copied, std::string::npos);
    text = std::move(out);
    return true;
}

std::string with_this(const std::string& text, const std::string& object) {
    const std::string code = blank_comments_and_literals(text);
    std::string out;
    size_t copied = 0;
    for (size_t i = code.find("this"); i != std::string::npos; i = code.find("this", i + 4)) {
        const size_t end = i + 4;
        if ((i != 0 && is_ident_char(code[i - 1])) || (end < code.size() && is_ident_char(code[end]))) continue;
        const bool whole = i >= copied + 2 && code.compare(i - 2, 2, "(*") == 0 && code.compare(end, 1, ")") == 0;
        const bool member = code.compare(end, 2, "->") == 0;
        out.append(text, copied, i - copied - (whole ? 2 : 0)).append(whole || member ? "" : "&").append(object).append(member ? "." : "");
        copied = end + (whole ? 1 : member ? 2 : 0);
    }
    return out.append(text, copied, std::string::npos);
}

bool is_name_path(const std::string& text) {
    static const std::string kGet = "std::get<";
    static const std::string kValue = ".value()";
    if (text.size() > kValue.size() && text.compare(text.size() - kValue.size(), kValue.size(), kValue) == 0) {
        return is_name_path(text.substr(0, text.size() - kValue.size()));
    }
    if (text.rfind(kGet, 0) == 0 && text.back() == ')') {
        size_t i = kGet.size();
        while (i < text.size() && std::isdigit(static_cast<unsigned char>(text[i])) != 0) ++i;
        if (text.compare(i, 2, ">(") != 0) return false;
        return is_name_path(text.substr(i + 2, text.size() - i - 3));
    }
    for (size_t i = 0; i < text.size(); ++i) {
        const bool arrow = text[i] == '-' && i + 1 < text.size() && text[i + 1] == '>';
        if (arrow) ++i;
        if (!arrow && !is_ident_char(text[i]) && text[i] != '.' && text[i] != ':') return false;
    }
    return !text.empty() && std::isdigit(static_cast<unsigned char>(text[0])) == 0;
}

}  // namespace natpy::codegen
