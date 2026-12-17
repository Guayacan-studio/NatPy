// pep.cpp -- see pep.h.

#include "pep.h"

#include <algorithm>
#include <limits>
#include <tuple>

namespace natpy::package {

namespace {

bool is_digit(char c) { return c >= '0' && c <= '9'; }
bool is_lower_alpha(char c) { return c >= 'a' && c <= 'z'; }
bool is_ascii_alnum(char c) {
    return is_digit(c) || is_lower_alpha(c) || (c >= 'A' && c <= 'Z');
}
bool is_space(char c) { return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f' || c == '\v'; }
bool is_version_separator(char c) { return c == '-' || c == '_' || c == '.'; }

std::string lower_ascii(std::string_view text) {
    std::string out(text);
    for (char& c : out) {
        if (c >= 'A' && c <= 'Z') c = static_cast<char>(c - 'A' + 'a');
    }
    return out;
}

std::string_view trim(std::string_view text) {
    while (!text.empty() && is_space(text.front())) text.remove_prefix(1);
    while (!text.empty() && is_space(text.back())) text.remove_suffix(1);
    return text;
}

// A position in a string being scanned. `overflow` records a number too large for 64 bits.
struct Cursor {
    std::string_view text;
    std::size_t pos = 0;
    bool overflow = false;

    bool at_end() const { return pos >= text.size(); }
    char peek(std::size_t ahead = 0) const { return pos + ahead < text.size() ? text[pos + ahead] : '\0'; }

    bool consume(char c) {
        if (!at_end() && text[pos] == c) {
            ++pos;
            return true;
        }
        return false;
    }

    bool consume_word(std::string_view word) {
        if (text.substr(pos, word.size()) == word) {
            pos += word.size();
            return true;
        }
        return false;
    }

    void skip_separator() {
        if (!at_end() && is_version_separator(text[pos])) ++pos;
    }

    // One or more digits as a number; false (and nothing consumed) when no digit is next.
    bool number(std::uint64_t& out) {
        if (!is_digit(peek())) return false;
        std::uint64_t value = 0;
        while (is_digit(peek())) {
            const std::uint64_t digit = static_cast<std::uint64_t>(text[pos] - '0');
            if (value > (std::numeric_limits<std::uint64_t>::max() - digit) / 10) overflow = true;
            value = value * 10 + digit;
            ++pos;
        }
        out = value;
        return true;
    }

    // An optional separator followed by a number; the separator is only consumed together with the number.
    std::uint64_t optional_number() {
        Cursor ahead = *this;
        ahead.skip_separator();
        std::uint64_t value = 0;
        if (ahead.number(value)) {
            *this = ahead;
            return value;
        }
        return 0;
    }
};

std::string without_leading_zeros(const std::string& digits) {
    std::size_t first = 0;
    while (first + 1 < digits.size() && digits[first] == '0') ++first;
    return digits.substr(first);
}

bool all_digits(const std::string& text) {
    return !text.empty() && std::all_of(text.begin(), text.end(), is_digit);
}

bool is_lower_hex(char c) { return is_digit(c) || (c >= 'a' && c <= 'f'); }

// git abbreviates an object name to at least 4 hexadecimal digits and, by default, to 7 or more.
constexpr std::size_t kMinimumHashLength = 4;
constexpr std::size_t kDefaultHashLength = 7;
constexpr std::size_t kFullHashLength = 40;

// `git describe --always` prints just the abbreviated commit hash when no tag is reachable.
bool is_abbreviated_hash(const std::string& text, std::size_t minimum_length) {
    return text.size() >= minimum_length && text.size() <= kFullHashLength &&
           std::all_of(text.begin(), text.end(), is_lower_hex);
}

// -1, 0 or 1 like strcmp.
template <typename T>
int three_way(const T& a, const T& b) {
    return a < b ? -1 : (b < a ? 1 : 0);
}

// PEP 440 sorts "no pre-release" and "no dev release" at opposite ends of the pre-release/dev range, which the
// comparison below models with a rank in front of the value: -1 sorts before every value, 0 holds a value, 1 after.
struct RankedNumber {
    int rank = 0;
    std::uint64_t value = 0;
};

int compare_ranked(const RankedNumber& a, const RankedNumber& b) {
    if (a.rank != b.rank) return a.rank < b.rank ? -1 : 1;
    return three_way(a.value, b.value);
}

// A local version segment: numeric segments sort after alphabetic ones, numerically; alphabetic ones as text.
int compare_local_segment(const std::string& a, const std::string& b) {
    const bool a_numeric = all_digits(a);
    const bool b_numeric = all_digits(b);
    if (a_numeric != b_numeric) return a_numeric ? 1 : -1;
    if (a_numeric) {
        const std::string a_digits = without_leading_zeros(a);
        const std::string b_digits = without_leading_zeros(b);
        if (a_digits.size() != b_digits.size()) return a_digits.size() < b_digits.size() ? -1 : 1;
        return three_way(a_digits, b_digits);
    }
    return three_way(a, b);
}

std::size_t significant_release_size(const std::vector<std::uint64_t>& release) {
    std::size_t size = release.size();
    while (size > 0 && release[size - 1] == 0) --size;
    return size;
}

const char* pre_release_text(PreReleaseKind kind) {
    switch (kind) {
        case PreReleaseKind::Alpha:
            return "a";
        case PreReleaseKind::Beta:
            return "b";
        case PreReleaseKind::ReleaseCandidate:
            return "rc";
    }
    return "";
}

}  // namespace

// ---------------------------------------------------------------------------------------------------------------
// Names
// ---------------------------------------------------------------------------------------------------------------

std::string normalize_name(std::string_view name) {
    std::string out;
    out.reserve(name.size());
    bool in_separator_run = false;
    for (const char c : name) {
        if (c == '-' || c == '_' || c == '.') {
            if (!in_separator_run) out += '-';
            in_separator_run = true;
            continue;
        }
        in_separator_run = false;
        out += (c >= 'A' && c <= 'Z') ? static_cast<char>(c - 'A' + 'a') : c;
    }
    return out;
}

bool is_valid_project_name(std::string_view name) {
    if (name.empty() || !is_ascii_alnum(name.front()) || !is_ascii_alnum(name.back())) return false;
    for (const char c : name) {
        if (!is_ascii_alnum(c) && c != '-' && c != '_' && c != '.') return false;
    }
    return true;
}

std::string wheel_escape(std::string_view name) {
    std::string out = normalize_name(name);
    for (char& c : out) {
        if (c == '-') c = '_';
    }
    return out;
}

// ---------------------------------------------------------------------------------------------------------------
// Versions
// ---------------------------------------------------------------------------------------------------------------

std::optional<Version> parse_version(std::string_view text, std::string* error) {
    const auto fail = [&](const std::string& why) -> std::optional<Version> {
        if (error != nullptr) *error = "invalid PEP 440 version '" + std::string(text) + "': " + why;
        return std::nullopt;
    };

    const std::string lowered = lower_ascii(trim(text));
    Cursor c{lowered};
    c.consume('v');

    Version version;
    version.release.clear();

    // [N!]
    {
        Cursor ahead = c;
        std::uint64_t epoch = 0;
        if (ahead.number(epoch) && ahead.consume('!')) {
            version.epoch = epoch;
            c = ahead;
        }
    }

    // N(.N)*
    {
        std::uint64_t part = 0;
        if (!c.number(part)) return fail("a version starts with a number");
        version.release.push_back(part);
        while (c.peek() == '.' && is_digit(c.peek(1))) {
            c.consume('.');
            c.number(part);
            version.release.push_back(part);
        }
    }

    // {a|b|rc}N, with the spellings alpha, beta, c, pre and preview
    {
        Cursor ahead = c;
        ahead.skip_separator();
        struct Spelling {
            std::string_view word;
            PreReleaseKind kind;
        };
        static const Spelling spellings[] = {
            {"alpha", PreReleaseKind::Alpha},     {"a", PreReleaseKind::Alpha},
            {"beta", PreReleaseKind::Beta},       {"b", PreReleaseKind::Beta},
            {"preview", PreReleaseKind::ReleaseCandidate}, {"pre", PreReleaseKind::ReleaseCandidate},
            {"c", PreReleaseKind::ReleaseCandidate},       {"rc", PreReleaseKind::ReleaseCandidate},
        };
        for (const Spelling& spelling : spellings) {
            if (!ahead.consume_word(spelling.word)) continue;
            PreRelease pre;
            pre.kind = spelling.kind;
            pre.number = ahead.optional_number();
            version.pre = pre;
            c = ahead;
            break;
        }
    }

    // .postN, with the spellings -N, rev and r
    {
        Cursor ahead = c;
        bool matched = false;
        std::uint64_t number = 0;
        if (ahead.peek() == '-' && is_digit(ahead.peek(1))) {
            ahead.consume('-');
            ahead.number(number);
            matched = true;
        } else {
            ahead.skip_separator();
            if (ahead.consume_word("post") || ahead.consume_word("rev") || ahead.consume_word("r")) {
                number = ahead.optional_number();
                matched = true;
            }
        }
        if (matched) {
            version.post = number;
            c = ahead;
        }
    }

    // .devN
    {
        Cursor ahead = c;
        ahead.skip_separator();
        if (ahead.consume_word("dev")) {
            version.dev = ahead.optional_number();
            c = ahead;
        }
    }

    // +local
    if (c.consume('+')) {
        bool segment_open = true;  // a segment must follow the '+' and every separator
        std::string segment;
        while (!c.at_end()) {
            const char ch = c.peek();
            if (is_lower_alpha(ch) || is_digit(ch)) {
                segment += ch;
                segment_open = false;
                c.consume(ch);
            } else if (is_version_separator(ch) && !segment.empty()) {
                version.local.push_back(all_digits(segment) ? without_leading_zeros(segment) : segment);
                segment.clear();
                segment_open = true;
                c.consume(ch);
            } else {
                break;
            }
        }
        if (!segment.empty()) version.local.push_back(all_digits(segment) ? without_leading_zeros(segment) : segment);
        if (segment_open) return fail("the local version after '+' is empty or ends with a separator");
    }

    if (!c.at_end()) return fail("unexpected '" + std::string(1, c.peek()) + "'");
    if (c.overflow) return fail("a number does not fit in 64 bits");
    return version;
}

std::string to_string(const Version& version) {
    std::string out;
    if (version.epoch != 0) out += std::to_string(version.epoch) + "!";
    for (std::size_t i = 0; i < version.release.size(); ++i) {
        if (i != 0) out += '.';
        out += std::to_string(version.release[i]);
    }
    if (version.pre.has_value()) {
        out += pre_release_text(version.pre->kind);
        out += std::to_string(version.pre->number);
    }
    if (version.post.has_value()) out += ".post" + std::to_string(*version.post);
    if (version.dev.has_value()) out += ".dev" + std::to_string(*version.dev);
    if (!version.local.empty()) {
        out += '+';
        for (std::size_t i = 0; i < version.local.size(); ++i) {
            if (i != 0) out += '.';
            out += version.local[i];
        }
    }
    return out;
}

int compare_versions(const Version& a, const Version& b) {
    if (a.epoch != b.epoch) return a.epoch < b.epoch ? -1 : 1;

    // Trailing zeros of the release are insignificant (1.0 == 1.0.0); a release that is a prefix of the other
    // sorts first.
    const std::size_t a_size = significant_release_size(a.release);
    const std::size_t b_size = significant_release_size(b.release);
    for (std::size_t i = 0; i < std::min(a_size, b_size); ++i) {
        if (a.release[i] != b.release[i]) return a.release[i] < b.release[i] ? -1 : 1;
    }
    if (a_size != b_size) return a_size < b_size ? -1 : 1;

    // A bare dev release of a final sorts before its pre-releases (1.0.dev1 < 1.0a1); no pre-release at all sorts
    // after every pre-release (1.0rc1 < 1.0).
    const auto pre_key = [](const Version& v) {
        if (v.pre.has_value()) {
            return std::make_tuple(0, static_cast<int>(v.pre->kind), v.pre->number);
        }
        const int rank = (!v.post.has_value() && v.dev.has_value()) ? -1 : 1;
        return std::make_tuple(rank, 0, std::uint64_t{0});
    };
    if (const auto a_pre = pre_key(a), b_pre = pre_key(b); a_pre != b_pre) return a_pre < b_pre ? -1 : 1;

    const auto post_key = [](const Version& v) {
        return v.post.has_value() ? RankedNumber{0, *v.post} : RankedNumber{-1, 0};
    };
    if (const int cmp = compare_ranked(post_key(a), post_key(b)); cmp != 0) return cmp;

    const auto dev_key = [](const Version& v) {
        return v.dev.has_value() ? RankedNumber{0, *v.dev} : RankedNumber{1, 0};
    };
    if (const int cmp = compare_ranked(dev_key(a), dev_key(b)); cmp != 0) return cmp;

    // No local segment sorts before any local segment; otherwise segment by segment, a longer label after its prefix.
    if (a.local.empty() != b.local.empty()) return a.local.empty() ? -1 : 1;
    for (std::size_t i = 0; i < std::min(a.local.size(), b.local.size()); ++i) {
        if (const int cmp = compare_local_segment(a.local[i], b.local[i]); cmp != 0) return cmp;
    }
    if (a.local.size() != b.local.size()) return a.local.size() < b.local.size() ? -1 : 1;
    return 0;
}

std::optional<std::string> version_from_git_describe(std::string_view describe, std::string* error) {
    const auto fail = [&](const std::string& why) -> std::optional<std::string> {
        if (error != nullptr) *error = why;
        return std::nullopt;
    };

    std::string text(trim(describe));
    bool dirty = false;
    constexpr std::string_view dirty_suffix = "-dirty";
    if (text.size() >= dirty_suffix.size() &&
        text.compare(text.size() - dirty_suffix.size(), dirty_suffix.size(), dirty_suffix) == 0) {
        dirty = true;
        text.resize(text.size() - dirty_suffix.size());
    }

    Version version;
    if (text == "unknown") {
        version.release = {0};
        version.local = {"unknown"};
    } else if (is_abbreviated_hash(text, kDefaultHashLength)) {
        // Checked before the tag rules: an abbreviated hash made only of decimal digits would otherwise parse as
        // a (huge, public) version number.
        version.release = {0};
        version.local = {"g" + text};
    } else {
        // `<tag>-<N>-g<hash>`: the tag may itself contain '-', so the suffix is taken from the right.
        std::string tag = text;
        std::uint64_t commits = 0;
        std::string hash;
        const std::size_t g = text.rfind("-g");
        if (g != std::string::npos && g > 0 && g + 2 < text.size() &&
            std::all_of(text.begin() + static_cast<std::ptrdiff_t>(g) + 2, text.end(), is_lower_hex)) {
            const std::size_t dash = text.rfind('-', g - 1);
            if (dash != std::string::npos && g - dash > 1 &&
                std::all_of(text.begin() + static_cast<std::ptrdiff_t>(dash) + 1,
                            text.begin() + static_cast<std::ptrdiff_t>(g), is_digit)) {
                Cursor digits{std::string_view(text).substr(dash + 1, g - dash - 1)};
                digits.number(commits);
                if (digits.overflow) return fail("the commit count in '" + text + "' is too large");
                hash = text.substr(g + 2);
                tag = text.substr(0, dash);
            }
        }

        std::string tag_text = tag;
        if (!tag_text.empty() && (tag_text.front() == 'v' || tag_text.front() == 'V')) tag_text.erase(0, 1);
        std::string parse_error;
        std::optional<Version> parsed = parse_version(tag_text, &parse_error);
        if (!parsed.has_value()) {
            // A shorter abbreviation (`--abbrev=4`) that is not a version either.
            const bool bare_hash = hash.empty() && is_abbreviated_hash(text, kMinimumHashLength);
            if (!bare_hash) {
                return fail("the tag '" + tag + "' of '" + std::string(describe) + "' is not a PEP 440 version (" +
                            parse_error + ")");
            }
            version.release = {0};
            version.local = {"g" + text};
        } else {
            version = *parsed;
            if (commits > 0) {
                if (version.post.has_value() || version.dev.has_value()) {
                    version.local.push_back("d" + std::to_string(commits));
                } else {
                    version.post = commits;
                }
                version.local.push_back("g" + hash);
            }
        }
    }
    if (dirty) version.local.push_back("dirty");
    return to_string(version);
}

std::optional<std::string> release_tag_mismatch(std::string_view version, std::string_view tag) {
    const std::string shown_tag = "'" + std::string(tag) + "'";
    const std::string shown_version = "version '" + std::string(version) + "'";

    std::string error;
    const std::optional<std::string> tag_version = version_from_git_describe(tag, &error);
    if (!tag_version.has_value()) {
        return "the release tag " + shown_tag + " is not a PEP 440 version: " + error;
    }
    const std::optional<Version> wanted = parse_version(*tag_version);
    if (!wanted.has_value() || !wanted->is_public() || wanted->post.has_value()) {
        return "the release tag " + shown_tag + " is not a release: it maps to '" + *tag_version +
               "', which has a local or post-release segment (is it a commit past a tag, or dirty?)";
    }

    const std::optional<Version> actual = parse_version(version, &error);
    if (!actual.has_value()) return shown_version + " is not a PEP 440 version: " + error;
    if (actual->is_public() && compare_versions(*actual, *wanted) == 0) return std::nullopt;

    std::vector<std::string> reasons;
    std::uint64_t commits = 0;
    bool described = false;
    bool dirty = false;
    for (const std::string& segment : actual->local) {
        if (segment == "dirty") dirty = true;
        if (segment.size() > 1 && segment[0] == 'g') described = true;
        if (segment.size() > 1 && segment[0] == 'd' &&
            std::all_of(segment.begin() + 1, segment.end(), is_digit)) {
            Cursor digits{std::string_view(segment).substr(1)};
            digits.number(commits);
        }
    }
    if (described && commits == 0 && actual->post.has_value()) commits = *actual->post;
    if (actual->release == std::vector<std::uint64_t>{0} && described && !actual->post.has_value()) {
        reasons.push_back("no tag is reachable from this commit (fetch the tags)");
    } else if (commits > 0) {
        reasons.push_back(std::to_string(commits) + (commits == 1 ? " commit" : " commits") + " past the tag");
    }
    if (dirty) reasons.push_back("dirty working tree");
    if (reasons.empty()) {
        reasons.push_back(actual->is_public() ? "it is a different version" : "it has a local version segment");
    }

    std::string message = shown_version + " is not the release " + shown_tag + ": ";
    for (std::size_t i = 0; i < reasons.size(); ++i) {
        if (i != 0) message += ", ";
        message += reasons[i];
    }
    return message;
}

// ---------------------------------------------------------------------------------------------------------------
// Requirements
// ---------------------------------------------------------------------------------------------------------------

namespace {

bool balanced_marker(std::string_view marker) {
    int depth = 0;
    char quote = '\0';
    for (const char c : marker) {
        if (quote != '\0') {
            if (c == quote) quote = '\0';
        } else if (c == '"' || c == '\'') {
            quote = c;
        } else if (c == '(') {
            ++depth;
        } else if (c == ')') {
            if (--depth < 0) return false;
        }
    }
    return depth == 0 && quote == '\0';
}

// `>=2,<3` (whitespace removed) from `>= 2, < 3`; nullopt when a clause is not `<operator><version>`.
std::optional<std::string> normalize_specifier(std::string_view text) {
    static const std::string_view operators[] = {"===", "==", "!=", "<=", ">=", "~=", "<", ">"};
    std::string out;
    std::size_t start = 0;
    while (start <= text.size()) {
        std::size_t end = text.find(',', start);
        if (end == std::string_view::npos) end = text.size();
        std::string_view clause = trim(text.substr(start, end - start));
        std::string_view matched_operator;
        for (const std::string_view op : operators) {
            if (clause.substr(0, op.size()) == op) {
                matched_operator = op;
                break;
            }
        }
        if (matched_operator.empty()) return std::nullopt;
        std::string_view version = trim(clause.substr(matched_operator.size()));
        if (version.empty()) return std::nullopt;
        for (const char c : version) {
            if (!is_ascii_alnum(c) && c != '.' && c != '*' && c != '+' && c != '!' && c != '_' && c != '-') {
                return std::nullopt;
            }
        }
        if (!out.empty()) out += ',';
        out += matched_operator;
        out += version;
        start = end + 1;
    }
    return out;
}

}  // namespace

std::optional<Requirement> parse_requirement(std::string_view text, std::string* error) {
    const auto fail = [&](const std::string& why) -> std::optional<Requirement> {
        if (error != nullptr) *error = "invalid requirement '" + std::string(text) + "': " + why;
        return std::nullopt;
    };

    Requirement requirement;
    std::string_view rest = trim(text);
    const std::size_t semicolon = rest.find(';');
    if (semicolon != std::string_view::npos) {
        requirement.marker = std::string(trim(rest.substr(semicolon + 1)));
        rest = trim(rest.substr(0, semicolon));
        if (requirement.marker.empty()) return fail("the marker after ';' is empty");
        if (!balanced_marker(requirement.marker)) return fail("the marker has unbalanced quotes or parentheses");
    }

    std::size_t name_end = 0;
    while (name_end < rest.size() && (is_ascii_alnum(rest[name_end]) || rest[name_end] == '-' ||
                                      rest[name_end] == '_' || rest[name_end] == '.')) {
        ++name_end;
    }
    requirement.name = std::string(rest.substr(0, name_end));
    if (!is_valid_project_name(requirement.name)) return fail("it does not start with a project name");
    rest = trim(rest.substr(name_end));

    if (!rest.empty() && rest.front() == '[') {
        const std::size_t close = rest.find(']');
        if (close == std::string_view::npos) return fail("the extras list is not closed");
        std::string_view extras = rest.substr(1, close - 1);
        std::size_t start = 0;
        while (start <= extras.size() && !trim(extras).empty()) {
            std::size_t end = extras.find(',', start);
            if (end == std::string_view::npos) end = extras.size();
            const std::string_view extra = trim(extras.substr(start, end - start));
            if (!is_valid_project_name(extra)) return fail("'" + std::string(extra) + "' is not an extra name");
            requirement.extras.emplace_back(extra);
            start = end + 1;
        }
        rest = trim(rest.substr(close + 1));
    }

    if (!rest.empty() && rest.front() == '@') return fail("URL requirements are not supported");

    if (!rest.empty() && rest.front() == '(') {
        if (rest.back() != ')') return fail("the version specifier's parenthesis is not closed");
        rest = trim(rest.substr(1, rest.size() - 2));
    }
    if (!rest.empty()) {
        std::optional<std::string> specifier = normalize_specifier(rest);
        if (!specifier.has_value()) return fail("'" + std::string(rest) + "' is not a version specifier");
        requirement.specifier = std::move(*specifier);
    }
    return requirement;
}

std::string format_requirement(const Requirement& requirement) {
    std::string out = requirement.name;
    if (!requirement.extras.empty()) {
        out += '[';
        for (std::size_t i = 0; i < requirement.extras.size(); ++i) {
            if (i != 0) out += ',';
            out += requirement.extras[i];
        }
        out += ']';
    }
    out += requirement.specifier;
    if (!requirement.marker.empty()) out += "; " + requirement.marker;
    return out;
}

Requirement add_extra(Requirement requirement, std::string_view extra) {
    const std::string wanted = normalize_extra(extra);
    for (const std::string& existing : requirement.extras) {
        if (normalize_extra(existing) == wanted) return requirement;
    }
    requirement.extras.emplace_back(extra);
    return requirement;
}

Requirement marker_and_extra(Requirement requirement, std::string_view extra) {
    const std::string clause = "extra == \"" + std::string(extra) + "\"";
    requirement.marker = requirement.marker.empty() ? clause : "(" + requirement.marker + ") and " + clause;
    return requirement;
}

}  // namespace natpy::package
