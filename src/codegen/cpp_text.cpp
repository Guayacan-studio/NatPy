#include "cpp_text.h"

#include <algorithm>
#include <cctype>
#include <cstring>
#include <map>
#include <optional>
#include <string_view>
#include <utility>
#include <vector>

namespace natpy::codegen {

namespace {

bool is_ident_char(char c) { return std::isalnum(static_cast<unsigned char>(c)) != 0 || c == '_'; }

size_t skip_space(const std::string& code, size_t i) {
    while (std::isspace(static_cast<unsigned char>(code[i])) != 0) ++i;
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
    return keyword == "return" || keyword == "co_return" || keyword == "co_await" || keyword == "co_yield" || keyword == "throw";
}

// Whether the `{` at `i`, which is no lambda's body, starts a list of values: a block follows a `)`, a statement, another
// block's `{` or `else`. The braces inside a list follow its own.
bool opens_initializer(const std::string& code, size_t i) {
    size_t prev = i;
    while (prev > 0 && std::isspace(static_cast<unsigned char>(code[prev - 1]))) --prev;
    if (prev == 0 || std::strchr(");{}", code[prev - 1]) != nullptr) return false;
    return prev < 4 || code.compare(prev - 4, 4, "else") != 0;
}

}  // namespace

std::string shorten_module_names(const std::string& text, const std::set<std::string>& names) {
    static const std::string kRoot = "NatPy::";
    static const std::string_view kOpen = "namespace NatPy::";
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
        if (line.starts_with(kClose)) inside = false;
        directive = line.starts_with("#") || directive;
        size_t at = from;
        while (inside && !directive) {
            const size_t next = code.find(kRoot, at);
            if (next == std::string::npos || next >= end) break;
            size_t name_end = next + kRoot.size();
            while (is_ident_char(code[name_end])) ++name_end;
            const bool qualified = is_ident_char(code[next - 1]) || code[next - 1] == ':';  // after a `namespace` line
            const bool found = !qualified && code.compare(name_end, 2, "::") == 0 &&
                               names.count(code.substr(next + kRoot.size(), name_end - next - kRoot.size())) != 0;
            out.append(text, at, next - at);
            if (!found) out += kRoot;
            at = next + kRoot.size();
        }
        out.append(text, at, end - at);
        if (end < text.size()) out += '\n';
        directive = directive && line.ends_with("\\");
        if (line.starts_with(kOpen)) inside = true;
        from = end + 1;
    }
    return out;
}

namespace {

// How tightly the operators of a C++ expression bind; codegen writes a space on each side of a binary one.
enum Precedence { kAssignment, kConditional, kOr, kAnd, kBitwise, kEquality, kRelational, kArithmetic, kUnary, kPostfix };

// The loosest operator of `code` (literals blanked) outside brackets, or nullopt for what is no single expression.
std::optional<Precedence> loosest_operator(std::string_view code) {
    if (code.empty() || code.find("...") != std::string_view::npos) return std::nullopt;
    static constexpr std::string_view kOperator = "operator";
    static const std::map<std::string_view, Precedence> kBinary = {
        {"=", kAssignment}, {"?", kConditional}, {":", kConditional}, {"||", kOr},         {"&&", kAnd},
        {"|", kBitwise},    {"^", kBitwise},     {"&", kBitwise},     {"==", kEquality},   {"!=", kEquality},
        {"<", kRelational}, {"<=", kRelational}, {">", kRelational},  {">=", kRelational}, {"<=>", kRelational},
        {"<<", kBitwise},   {">>", kBitwise},    {"+", kArithmetic},  {"-", kArithmetic},  {"*", kArithmetic},
        {"/", kArithmetic}, {"%", kArithmetic},
    };
    Precedence loosest = std::string_view("!-+*&~(").find(code[0]) != std::string_view::npos ? kUnary : kPostfix;
    size_t depth = 0;
    size_t angles = 0;  // of template argument lists: a `<` right after a name
    for (size_t i = 0; i < code.size(); ++i) {
        const char c = code[i];
        if (c == '"') {  // a blanked literal
            i = std::min(code.find('"', i + 1), code.size() - 1);
            continue;
        }
        const char previous = i > 0 ? code[i - 1] : ' ';
        if (c == '(' || c == '[' || c == '{') ++depth;
        if (c == ')' || c == ']' || c == '}') --depth;
        if (depth != 0) continue;
        if (code.substr(i).starts_with(kOperator) && i + kOperator.size() < code.size() &&
            !is_ident_char(code[i + kOperator.size()]) && !is_ident_char(previous)) {
            i = code.find('(', i);  // the symbol of `a->operator<(b)` is part of a name
            if (i == std::string_view::npos) return std::nullopt;
            ++depth;
            continue;
        }
        if (c == '<' && is_ident_char(previous)) ++angles;
        if (c == '>' && angles > 0 && previous != '-') --angles;
        if (angles != 0) continue;
        if (c == ',' || c == ';' || c == '\n') return std::nullopt;
        if (c != ' ') continue;
        size_t end = i + 1;
        while (end < code.size() && code[end] != ' ' && !is_ident_char(code[end]) && code[end] != '(') ++end;
        const auto op = kBinary.find(code.substr(i + 1, end - i - 1));
        if (op == kBinary.end() || end >= code.size() || code[end] != ' ') return std::nullopt;  // `new T`, a lambda, ...
        loosest = std::min(loosest, op->second);
        i = end;
    }
    if (angles != 0) return std::nullopt;
    return loosest;
}

constexpr std::string_view kGlueOpen = "/*__natpy_glue__*/";
constexpr std::string_view kGlueClose = "/*__natpy_glue_end__*/";

}  // namespace

std::string marked_glue(const std::string& raw) { return std::string(kGlueOpen) + raw + std::string(kGlueClose); }

std::string drop_redundant_parens(const std::string& marked) {
    std::string text;
    text.reserve(marked.size());
    std::vector<std::pair<size_t, size_t>> glue;  // [begin, end) in `text`, in order
    for (size_t from = 0;;) {
        const size_t begin = marked.find(kGlueOpen, from);
        const size_t end = begin == std::string::npos ? begin : marked.find(kGlueClose, begin);
        text.append(marked, from, begin == std::string::npos ? std::string::npos : begin - from);
        if (begin == std::string::npos) break;
        const size_t raw = begin + kGlueOpen.size();
        glue.emplace_back(text.size(), text.size() + end - raw);
        text.append(marked, raw, end - raw);
        from = end + kGlueClose.size();
    }
    // The first glue ending after `i`.
    auto glue_after = [&](size_t i) {
        return std::upper_bound(glue.begin(), glue.end(), i, [](size_t at, const auto& g) { return at < g.second; });
    };
    auto in_glue = [&](size_t i) {
        const auto g = glue_after(i);
        return g != glue.end() && g->first <= i;
    };
    const std::string code = blank_comments_and_literals(text);
    std::vector<size_t> close_of(code.size(), 0);
    std::vector<size_t> open;
    for (size_t i = 0; i < code.size(); ++i) {
        if ((code[i] == '(' || code[i] == ')') && in_glue(i)) continue;
        if (code[i] == '(') open.push_back(i);
        if (code[i] == ')' && !open.empty()) {
            close_of[open.back()] = i;
            open.pop_back();
        }
    }
    std::vector<bool> dropped(code.size(), false);
    // What stands before `i`: a bracket, a separator, or an operator or keyword that takes an operand there.
    auto before = [&](size_t i) -> std::string_view {
        while (i > 0 && (dropped[i - 1] || code[i - 1] == '\n')) --i;
        if (i == 0) return {};
        if (code[i - 1] != ' ') {  // `operator==(x)` and `operator!(x)` are names
            const bool token = code[i - 1] == '(' || code[i - 1] == '{' ||
                               (code[i - 1] == '!' && (i == 1 || !is_ident_char(code[i - 2])));
            return token ? std::string_view(code).substr(i - 1, 1) : std::string_view{};
        }
        const size_t end = i - 1;
        size_t begin = end;
        while (begin > 0 && code[begin - 1] != ' ' && code[begin - 1] != '\n') --begin;
        return std::string_view(code).substr(begin, end - begin);
    };
    size_t line = 0;
    for (size_t i = 0; i < code.size(); ++i) {
        if (code[i] == '\n') line = i + 1;
        if (code[line] == '#' || code[i] != '(' || close_of[i] == 0) continue;
        const size_t end = close_of[i];
        const std::string_view inner = std::string_view(code).substr(i + 1, end - i - 1);
        const std::string_view left = before(i);
        const char next = end + 1 < code.size() ? code[end + 1] : '\0';
        const std::string_view after = std::string_view(code).substr(end + 1, 4);
        const bool opens = left == "(" || left == "{" || left == "=" || left == "return" || left == "co_return" ||
                           left == "co_yield" || left.ends_with(",");
        const bool logical = left == "&&" || left == "||";
        const bool branch = left == "?" || left == ":";
        if (!opens && !logical && !branch && left != "!") continue;
        if (const auto g = glue_after(i); g != glue.end() && g->first < end) {
            // `return (<glue>);` needs no parentheses, whatever the glue is.
            if (left == "return" && next == ';') dropped[i] = dropped[end] = true;
            continue;
        }
        const std::optional<Precedence> binds = loosest_operator(inner);
        if (!binds.has_value() || *binds == kAssignment) continue;
        bool redundant = false;
        if (next == '.' || after.starts_with("->")) {
            redundant = *binds == kPostfix;
        } else if (left == "!") {
            redundant = *binds == kPostfix;
        } else {
            const bool ends = next == ')' || next == ',' || next == ';' || next == '}';
            const bool joined = after.starts_with(" && ") || after.starts_with(" || ");
            const bool chosen = after.starts_with(" ? ") || after.starts_with(" : ");
            if (!ends && !joined && !chosen) continue;
            const Precedence needed = logical || joined ? kEquality : branch || chosen ? kOr : kConditional;
            redundant = *binds >= needed;
            // `T x((U(y)))` without the inner pair would declare a function.
            if (left == "(" && next == ')' && *binds == kPostfix) redundant = false;
        }
        if (redundant) dropped[i] = dropped[end] = true;
    }
    std::string out;
    out.reserve(text.size());
    for (size_t i = 0; i < text.size(); ++i) {
        if (!dropped[i]) out += text[i];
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

std::string blank_all_but_code(const std::string& code) {
    std::string out = blank_comments_and_literals(code);
    bool directive = false;  // of a preprocessor directive, or one it continues on
    for (size_t from = 0; from < out.size();) {
        const size_t end = std::min(out.find('\n', from), out.size());
        const std::string_view line(out.data() + from, end - from);
        directive = directive || line.substr(std::min(line.find_first_not_of(" \t"), line.size())).starts_with("#");
        const bool continues = line.ends_with("\\");
        if (directive) std::fill(out.begin() + static_cast<std::ptrdiff_t>(from), out.begin() + static_cast<std::ptrdiff_t>(end), ' ');
        directive = directive && continues;
        from = end + 1;
    }
    return out;
}

std::string escape_line_directive_path(const std::string& path) {
    std::string out;
    out.reserve(path.size());
    for (char c : path) {
        if (c == '\\' || c == '"') out += '\\';
        out += c;
    }
    return out;
}

const char* const kLineDirectiveResetSentinel = "/*__natpy_line_reset__*/\n";

std::string resolve_line_directive_resets(const std::string& content, const std::string& generated_filename) {
    const std::string_view sentinel(kLineDirectiveResetSentinel, std::char_traits<char>::length(kLineDirectiveResetSentinel) - 1);
    const std::string generated = "\"" + escape_line_directive_path(generated_filename) + "\"";
    std::string out;
    out.reserve(content.size());
    size_t own_line = 1;  // of the next line of `out`
    // Where the compiler takes the next line of `out` to be, and where it belongs.
    std::string file = generated;
    size_t line = 1;
    std::string wanted_file = file;
    size_t wanted_line = 1;
    bool resets = false;
    for (size_t from = 0; from < content.size();) {
        const size_t end = std::min(content.find('\n', from), content.size());
        const std::string_view text(content.data() + from, end - from);
        from = end + 1;
        if (text == sentinel) {
            resets = true;
            continue;
        }
        if (text.starts_with("#line ")) {
            const size_t name = text.find('"');
            if (name != std::string_view::npos) {
                wanted_line = std::stoull(std::string(text.substr(6, name - 7)));
                wanted_file = text.substr(name);
                resets = false;
                continue;
            }
        }
        if (resets) {
            wanted_file = generated;
            wanted_line = own_line;
        }
        if (wanted_file != file || wanted_line != line) {
            if (resets) ++wanted_line;  // the directive takes a line itself
            out += "#line " + std::to_string(wanted_line) + (wanted_file != file ? " " + wanted_file : "") + "\n";
            ++own_line;
            file = wanted_file;
            line = wanted_line;
        }
        resets = false;
        out += text;
        if (end < content.size()) out += '\n';
        ++own_line;
        // The lines after a statement's first one belong to it until the next directive.
        wanted_line = ++line;
    }
    return out;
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
            if (lambda_depth == 0 && (code[first] == '&' || code[first] == '=')) {
                const size_t after = skip_space(code, first + 1);
                if (code[after] == ']') {
                    erased.emplace_back(i + 1, after);  // `[&]` -> `[]`
                } else if (code[after] == ',') {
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

bool awaits_out_of_place(const std::string& text) {
    static const std::string kAwait = "co_await ";
    if (text.find(kAwait) == std::string::npos) return false;
    const std::string code = blank_comments_and_literals(text);
    std::vector<std::pair<size_t, size_t>> pending;  // as in strip_capture_default, with where the introducer starts
    std::vector<bool> misplaced{false};              // per open `{`, whether a `co_await` directly in it is
    size_t nesting = 0;
    for (size_t i = 0; i < code.size(); ++i) {
        const char c = code[i];
        if (c == '[' && opens_lambda(code, i)) pending.emplace_back(i, nesting);
        if (c == '(' || c == '[') {
            ++nesting;
        } else if (c == ')' || c == ']') {
            --nesting;
        } else if (c == '{') {
            const bool body = !pending.empty() && pending.back().second == nesting;
            if (!body) {
                misplaced.push_back(misplaced.back() || opens_initializer(code, i));
                continue;
            }
            const size_t start = pending.back().first;
            pending.pop_back();
            misplaced.push_back(code.substr(start, i - start).find("-> NatPy::rt::CoroutineImpl<") == std::string::npos);
        } else if (c == '}') {
            misplaced.pop_back();
        } else if (misplaced.back() && code.compare(i, kAwait.size(), kAwait) == 0) {
            return true;
        }
    }
    return false;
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
            if (code.compare(end, 2, "->") != 0) out += ".get()";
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
        if ((i != 0 && is_ident_char(code[i - 1])) || is_ident_char(code[end])) continue;
        const bool value = i != 0 && code[i - 1] == '*';
        // `(*this)` in parentheses of its own, not those of a call.
        const bool grouped = value && i > 1 && code[i - 2] == '(' && code[end] == ')' &&
                             (i == 2 || (!is_ident_char(code[i - 3]) &&
                                         std::string_view(")]}>").find(code[i - 3]) == std::string_view::npos));
        const bool member = code.compare(end, 2, "->") == 0;
        out.append(text, copied, i - copied - (grouped ? 2 : value ? 1 : 0));
        if (!value && !member) out += '&';
        out += object;
        if (member) out += '.';
        copied = end + (grouped ? 1 : member ? 2 : 0);
    }
    return out.append(text, copied, std::string::npos);
}

}  // namespace natpy::codegen
