#pragma once

#include <atomic>
#include <cstring>
#include <compare>
#include <cstddef>
#include <cstdint>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "detail/exception_fwd.h"
#include "object.h"
#include "slicing.h"

namespace NatPy {
namespace rt {

class StringStorage;

// A borrowed, non-owning view over a compile-time-constant UTF-8 byte
// sequence plus its precomputed codepoint count. Emitted by codegen for
// every `str` literal (src/codegen/emit_source.cpp's render_str_literal /
// str_literal_view_text), which already knows both `nbytes` and
// `ncodepoints` at compile time (src/codegen/type_mapping.cpp's
// utf8_codepoint_count applied to the compiler-side value) -- so
// constructing one costs nothing at runtime: no allocation, no copy, no
// O(n) decode walk.
//
// Deliberately NOT derived from `object`: it has no vtable and no
// refcount/GC header, and must never be reachable through `Ref<T>`. The GC
// backend's `Ref<T>` has no raw-pointer adopt constructor
// (detail/object_gc.h), and the refcounting backend's `object::release()`
// unconditionally `delete`s `this` (detail/object_refcount.h) -- so a
// static-storage `object` whose refcount reached zero would be undefined
// behavior. Keeping `StaticStr` outside the `object` hierarchy makes that
// failure mode unrepresentable rather than merely avoided by convention.
struct StaticStr {
    const char* bytes;
    size_t nbytes;
    size_t ncodepoints;

    constexpr std::string_view view() const noexcept { return std::string_view(bytes, nbytes); }

    // Implicit on purpose: lets a `StaticStr` literal bind directly to
    // every existing `std::string_view`-taking comparison overload
    // (builtins::str's friend `operator==`/`operator<=>`,
    // natpy_stdlib/builtins.py) with no codegen or stdlib-glue changes
    // needed at those call sites.
    constexpr operator std::string_view() const noexcept { return view(); }

    constexpr bool equals(const StaticStr& other) const noexcept { return view() == other.view(); }
    bool equals(const StringStorage& other) const noexcept;
    constexpr std::strong_ordering compare(const StaticStr& other) const noexcept { return view() <=> other.view(); }
    std::strong_ordering compare(const StringStorage& other) const noexcept;

    // See StringStorage::contains for the byte-substring-search safety
    // argument; it applies identically here since both operands are raw
    // UTF-8 bytes either way.
    constexpr bool contains(const StaticStr& sub) const noexcept { return view().find(sub.view()) != std::string_view::npos; }
    bool contains(const StringStorage& sub) const noexcept;

    friend constexpr bool operator==(const StaticStr& a, const StaticStr& b) noexcept { return a.equals(b); }
    friend constexpr std::strong_ordering operator<=>(const StaticStr& a, const StaticStr& b) noexcept { return a.compare(b); }
};

constexpr size_t utf8_codepoint_length(unsigned char first) noexcept {
    if ((first & 0x80u) == 0) return 1;
    if ((first & 0xE0u) == 0xC0u) return 2;
    if ((first & 0xF0u) == 0xE0u) return 3;
    if ((first & 0xF8u) == 0xF0u) return 4;
    return 1;
}

// Codepoint-aware length/index primitives over a UTF-8 buffer. Each is an
// O(n) decode walk, so a caller needing many offsets into the same buffer
// must walk it once itself rather than calling these in a loop.
constexpr size_t utf8_codepoint_count(std::string_view utf8) {
    size_t count = 0;
    size_t i = 0;
    while (i < utf8.size()) {
        size_t len = utf8_codepoint_length(static_cast<unsigned char>(utf8[i]));
        if (len == 0) break;
        ++count;
        i += len;
    }
    return count;
}

// A string literal as a template argument: `natpy_literal<str, "paid">()` names one `str` per spelling.
template <size_t N>
struct StrLiteral {
    char bytes[N];
    size_t ncodepoints;

    consteval StrLiteral(const char (&text)[N]) : bytes{}, ncodepoints(utf8_codepoint_count({text, N - 1})) {
        for (size_t i = 0; i < N; ++i) bytes[i] = text[i];
    }
    constexpr StaticStr view() const noexcept { return StaticStr{bytes, N - 1, ncodepoints}; }
};

// A string literal's bytes and codepoint count, with no `str` object.
template <size_t N>
consteval StaticStr natpy_text(const char (&text)[N]) {
    return StaticStr{text, N - 1, utf8_codepoint_count({text, N - 1})};
}

// The `str` (`S`) a literal denotes: built on first use, then shared by every evaluation, since a `str` never changes.
// Never destroyed, so it outlives every thread and exit callback that may still read it.
template <typename S, StrLiteral Text>
const Ref<S>& natpy_literal() {
    // natpy-state: an immutable object; CPython promises nothing about a literal's identity
    static const auto* const value = new Ref<S>(natpy_make_ref<S>(Text.view()));
    return *value;
}

// The same for a text too long to name its instantiation: `text()` gives it, one closure type per literal.
template <typename S, typename Text>
const Ref<S>& natpy_long_literal(Text text) {
    // natpy-state: an immutable object; CPython promises nothing about a literal's identity
    static const auto* const value = new Ref<S>(natpy_make_ref<S>(text()));
    return *value;
}

// The same for a `bytes` literal (`B`).
template <typename B, StrLiteral Data>
const Ref<B>& natpy_bytes_literal() {
    // natpy-state: an immutable object; CPython promises nothing about a literal's identity
    static const auto* const value = [] {
        auto* b = new Ref<B>(natpy_make_ref<B>());
        (*b)->natpy_assign_bytes(reinterpret_cast<const uint8_t*>(Data.bytes), sizeof(Data.bytes) - 1);
        return b;
    }();
    return *value;
}

inline size_t utf8_codepoint_count(const std::string& utf8) {
    return utf8_codepoint_count(std::string_view(utf8));
}

constexpr size_t utf8_codepoint_byte_offset(std::string_view utf8, size_t codepoint_index) {
    size_t count = 0;
    size_t i = 0;
    while (i < utf8.size() && count < codepoint_index) {
        size_t len = utf8_codepoint_length(static_cast<unsigned char>(utf8[i]));
        if (len == 0) break;
        ++count;
        i += len;
    }
    return i;
}

inline size_t utf8_codepoint_byte_offset(const std::string& utf8, size_t codepoint_index) {
    return utf8_codepoint_byte_offset(std::string_view(utf8), codepoint_index);
}

// Decodes the codepoint value of the single UTF-8 sequence at the front of
// `utf8` (its length must already match `utf8_codepoint_length` of the first
// byte -- callers pass a single already-sliced codepoint, e.g. `ord()`'s
// one-codepoint `str` argument, so this never needs to scan for the next
// boundary itself). ord()/chr()'s leaf-intrinsic pair (checker.cpp/
// emit_source.cpp, repr.h's natpy_ord/natpy_chr).
constexpr uint32_t utf8_decode_codepoint(std::string_view utf8) {
    if (utf8.empty()) return 0;
    unsigned char first = static_cast<unsigned char>(utf8[0]);
    size_t len = utf8_codepoint_length(first);
    if (len == 1) return first;
    uint32_t cp = first & (0xFFu >> (len + 1));
    for (size_t i = 1; i < len && i < utf8.size(); ++i) {
        cp = (cp << 6) | (static_cast<unsigned char>(utf8[i]) & 0x3Fu);
    }
    return cp;
}

// Encodes a single codepoint value as UTF-8 bytes -- the inverse of
// `utf8_decode_codepoint` above, standard 1-4-byte UTF-8 encoding.
inline std::string utf8_encode_codepoint(uint32_t cp) {
    std::string out;
    if (cp <= 0x7Fu) {
        out.push_back(static_cast<char>(cp));
    } else if (cp <= 0x7FFu) {
        out.push_back(static_cast<char>(0xC0u | (cp >> 6)));
        out.push_back(static_cast<char>(0x80u | (cp & 0x3Fu)));
    } else if (cp <= 0xFFFFu) {
        out.push_back(static_cast<char>(0xE0u | (cp >> 12)));
        out.push_back(static_cast<char>(0x80u | ((cp >> 6) & 0x3Fu)));
        out.push_back(static_cast<char>(0x80u | (cp & 0x3Fu)));
    } else {
        out.push_back(static_cast<char>(0xF0u | (cp >> 18)));
        out.push_back(static_cast<char>(0x80u | ((cp >> 12) & 0x3Fu)));
        out.push_back(static_cast<char>(0x80u | ((cp >> 6) & 0x3Fu)));
        out.push_back(static_cast<char>(0x80u | (cp & 0x3Fu)));
    }
    return out;
}

// Copies `piece` to `to` and returns the end of the copy. A piece of up to 16 bytes, the usual one when many are
// joined, takes two overlapping moves of a fixed size rather than a call to memcpy.
inline char* natpy_put_bytes(char* to, std::string_view piece) noexcept {
    const char* from = piece.data();
    const size_t n = piece.size();
    if (n > 16) {
        std::memcpy(to, from, n);
    } else if (n >= 8) {
        uint64_t head, tail;
        std::memcpy(&head, from, 8);
        std::memcpy(&tail, from + n - 8, 8);
        std::memcpy(to, &head, 8);
        std::memcpy(to + n - 8, &tail, 8);
    } else if (n >= 4) {
        uint32_t head, tail;
        std::memcpy(&head, from, 4);
        std::memcpy(&tail, from + n - 4, 4);
        std::memcpy(to, &head, 4);
        std::memcpy(to + n - 4, &tail, 4);
    } else if (n != 0) {
        const char first = from[0], middle = from[n / 2], last = from[n - 1];
        to[0] = first;
        to[n / 2] = middle;
        to[n - 1] = last;
    }
    return to + n;
}

// A 64-bit hash of a byte string, eight bytes per step. `str.__hash__` and `bytes.__hash__` share it.
inline size_t natpy_hash_bytes(const void* data, size_t n) noexcept {
    constexpr uint64_t kMul = 0x9fb21c651e98df25ULL;
    const unsigned char* p = static_cast<const unsigned char*>(data);
    uint64_t h = 0x9e3779b97f4a7c15ULL ^ (static_cast<uint64_t>(n) * 0xff51afd7ed558ccdULL);
    while (n >= 8) {
        uint64_t w;
        std::memcpy(&w, p, 8);
        h = (h ^ w) * kMul;
        h ^= h >> 32;
        p += 8;
        n -= 8;
    }
    uint64_t w = 0;
    if (n != 0) std::memcpy(&w, p, n);
    h = (h ^ w) * kMul;
    h ^= h >> 29;
    h *= kMul;
    h ^= h >> 32;
    return static_cast<size_t>(h);
}

class StringStorage : public object {
public:
    NATPY_RT_TYPE_INFO(StringStorage)
    static constexpr uint64_t natpy_type_id = natpy_type_hash("natpy_rt.StringStorage");
    static constexpr bool natpy_primary = true;
    static constexpr const char* natpy_qualname = "StringStorage";
    StringStorage() = default;
    NATPY_RT_API void __natpy_key_function__() override;  // shared-libraries.md I3, defined by the owner
    // By value, so an rvalue caller (a freshly-built slice or concatenation
    // result) moves its buffer in. A `std::string_view` source must spell the
    // materialization explicitly; there is deliberately no `string_view`
    // overload, which would make `StringStorage("literal")` ambiguous.
    explicit StringStorage(std::string utf8)
        : data_(std::move(utf8)), ncodepoints_(utf8_codepoint_count(data_)) {}
    // For a caller that already knows the codepoint count of `utf8` (a slice of this string).
    StringStorage(std::string utf8, size_t ncodepoints) : data_(std::move(utf8)), ncodepoints_(ncodepoints) {}
    // Copies the bytes but takes `ncodepoints` straight from the
    // compile-time-known descriptor instead of recomputing it -- skips the
    // O(n) decode walk the `std::string` constructor above pays.
    explicit StringStorage(StaticStr s) : data_(s.bytes, s.nbytes), ncodepoints_(s.ncodepoints) {}
    StringStorage(const StringStorage& other)
        : object(), data_(other.data_), ncodepoints_(other.ncodepoints_) {}
    StringStorage& operator=(const StringStorage&) = delete;
    ~StringStorage() { delete offsets_.load(std::memory_order_relaxed); }

    // The representation-neutral accessors. `data_` itself IS the UTF-8
    // buffer -- there is no separate materialized copy to keep in sync.
    std::string_view bytes() const noexcept { return data_; }
    size_t nbytes() const noexcept { return data_.size(); }
    const char* c_str() const noexcept { return data_.c_str(); }

    // Hash of the bytes, computed on first use: data_ is immutable, so it never goes stale. 0 means "not yet".
    size_t hash() const noexcept {
        size_t h = hash_.load(std::memory_order_relaxed);
        if (h == 0) {
            h = natpy_hash_bytes(data_.data(), data_.size());
            if (h == 0) h = 1;
            hash_.store(h, std::memory_order_relaxed);
        }
        return h;
    }

    std::string utf8() const { return data_; }
    std::string view() const { return data_; }

    // Codepoint count. Cached at construction (`ncodepoints_`) rather than
    // recomputed by a decode walk on every call -- `data_` never mutates
    // after construction, so the cached value can never go stale.
    size_t length() const noexcept { return ncodepoints_; }
    size_t len() const noexcept { return length(); }

    // INVARIANT: ncodepoints_ == data_.size()  <=>  data_ is pure ASCII.
    // Every codepoint occupies at least 1 byte, so ncodepoints_ <= nbytes()
    // always; equality is only possible when every codepoint is exactly 1
    // byte, i.e. every byte is a single-byte (ASCII) codepoint. In that case
    // codepoint index == byte index, which is what the fast paths below
    // exploit to skip decoding entirely.
    bool is_ascii() const noexcept { return ncodepoints_ == data_.size(); }

    // Byte offset of codepoint `index`; an index of length() or more is the end of the buffer. O(1) for
    // ASCII text; otherwise a walk of fewer than kOffsetStride codepoints from a checkpoint once the string is
    // long enough to be worth indexing (offset_index()), and a walk from the front below that.
    size_t byte_offset(size_t index) const noexcept {
        if (index >= ncodepoints_) return data_.size();
        if (is_ascii()) return index;
        const std::vector<uint32_t>* checkpoints = offset_index();
        if (checkpoints == nullptr) return utf8_codepoint_byte_offset(data_, index);
        size_t block = index / kOffsetStride;
        size_t off = (*checkpoints)[block];
        for (size_t left = index - block * kOffsetStride; left != 0; --left) {
            off += utf8_codepoint_length(static_cast<unsigned char>(data_[off]));
        }
        return off;
    }

    StringStorage getitem_storage(int64_t index) const {
        size_t n = length();
        size_t safe_idx = natpy_normalize_and_check_index(index, n, "string index out of range");
        if (is_ascii()) {
            return StringStorage(data_.substr(safe_idx, 1), 1);
        }
        size_t off = byte_offset(safe_idx);
        size_t cp_len = utf8_codepoint_length(static_cast<unsigned char>(data_[off]));
        return StringStorage(data_.substr(off, cp_len), 1);
    }

    StringStorage getitem_storage(const Slice& slice) const {
        if (is_ascii()) {
            // Codepoint index == byte index (see is_ascii()'s invariant), so
            // the slice can be resolved directly against `data_` -- no span
            // table, no decode walk, no extra allocation beyond the result.
            NormalizedRange r = natpy_normalize_slice(slice, static_cast<int64_t>(data_.size()));
            if (r.step == 1) {
                if (r.length <= 0) return StringStorage(std::string(), 0);
                return StringStorage(data_.substr(static_cast<size_t>(r.start), static_cast<size_t>(r.length)),
                                     static_cast<size_t>(r.length));
            }
            std::string out;
            out.reserve(static_cast<size_t>(r.length));
            int64_t curr = r.start;
            for (int64_t k = 0; k < r.length; ++k) {
                out.push_back(data_[static_cast<size_t>(curr)]);
                curr += r.step;
            }
            return StringStorage(std::move(out));
        }

        // A contiguous slice of non-ASCII text is the bytes between two codepoint offsets: no walk of the
        // whole string, and the result's codepoint count is the slice's length.
        NormalizedRange cr = natpy_normalize_slice(slice, static_cast<int64_t>(ncodepoints_));
        if (cr.step == 1) {
            if (cr.length <= 0) return StringStorage(std::string(), 0);
            size_t from = byte_offset(static_cast<size_t>(cr.start));
            size_t to = byte_offset(static_cast<size_t>(cr.start + cr.length));
            return StringStorage(data_.substr(from, to - from), static_cast<size_t>(cr.length));
        }

        // One decode pass to collect every codepoint's (byte_offset, length),
        // so an arbitrary (possibly negative-step) slice indexes into this
        // table in O(1) per element instead of re-walking `data_` from the
        // front for every element.
        std::vector<std::pair<size_t, size_t>> spans;
        size_t i = 0;
        while (i < data_.size()) {
            size_t cp_len = utf8_codepoint_length(static_cast<unsigned char>(data_[i]));
            spans.emplace_back(i, cp_len);
            i += cp_len;
        }
        NormalizedRange r = natpy_normalize_slice(slice, static_cast<int64_t>(spans.size()));
        std::string out;
        // Reserve for 2 bytes/codepoint rather than the worst-case 4: this
        // path is only reached for non-ASCII text (ASCII is fast-pathed
        // above), whose dominant real-world composition -- Latin-1
        // supplement, Cyrillic, Greek, etc. -- is 2-byte codepoints mixed
        // with occasional wider ones. A string weighted toward 3/4-byte
        // codepoints (e.g. heavy emoji) still produces a correct result; it
        // just falls back to std::string's normal amortized growth instead
        // of reserving enough up front. Never wrong, just not maximally
        // pre-sized for that rarer case.
        out.reserve(static_cast<size_t>(r.length) * 2);
        int64_t curr = r.start;
        for (int64_t k = 0; k < r.length; ++k) {
            const auto& [off, cp_len] = spans[static_cast<size_t>(curr)];
            out.append(data_, off, cp_len);
            curr += r.step;
        }
        return StringStorage(std::move(out), static_cast<size_t>(r.length > 0 ? r.length : 0));
    }

    // Byte-substring search. Safe against false positives from misaligned
    // matches: UTF-8 continuation bytes (0x80-0xBF) never appear as the
    // first byte of a valid sequence, so a byte-for-byte match of a complete
    // encoded codepoint sequence can only ever land on a codepoint boundary.
    bool contains(const StringStorage& sub) const noexcept {
        return data_.find(sub.data_) != std::string::npos;
    }
    bool contains(const StaticStr& sub) const noexcept {
        return data_.find(sub.view()) != std::string_view::npos;
    }

    // Content-equality/ordering primitives. Every comparison in
    // builtins::str's friend operators routes through these rather than
    // reaching into data_ directly, so the choice of backing stays local to
    // this header. `std::string_view` is the only literal-comparison form:
    // codegen emits a bare narrow string literal, which decays to
    // `const char*` and binds here directly.
    bool equals(const StringStorage& other) const noexcept {
        return data_ == other.data_;
    }
    bool equals(std::string_view other) const noexcept {
        return data_ == other;
    }
    bool equals(const StaticStr& other) const noexcept {
        return data_ == other.view();
    }
    // UTF-8 byte-lexicographic order is order-isomorphic to codepoint order
    // (every continuation byte is numerically greater than every lead byte
    // of a shorter sequence, and multi-byte sequences sort by their leading
    // byte first), so comparing the raw bytes gives exactly the same result
    // as comparing decoded codepoints would.
    std::strong_ordering compare(const StringStorage& other) const noexcept {
        return data_ <=> other.data_;
    }
    std::strong_ordering compare(std::string_view other) const noexcept {
        return std::string_view(data_) <=> other;
    }
    std::strong_ordering compare(const StaticStr& other) const noexcept {
        return std::string_view(data_) <=> other.view();
    }

private:
    // Checkpoints of byte_offset(): one byte offset per kOffsetStride codepoints, so a lookup walks fewer than
    // kOffsetStride codepoints. Built on first use for a non-ASCII string of at least kOffsetIndexMinCodepoints
    // codepoints (shorter ones are walked from the front), and published once through a compare-exchange:
    // strings are shared across threads and `data_` never changes, so every thread builds the same table.
    static constexpr size_t kOffsetStride = 64;
    static constexpr size_t kOffsetIndexMinCodepoints = 256;

    const std::vector<uint32_t>* offset_index() const noexcept {
        if (ncodepoints_ < kOffsetIndexMinCodepoints || data_.size() > UINT32_MAX) return nullptr;
        const std::vector<uint32_t>* built = offsets_.load(std::memory_order_acquire);
        if (built != nullptr) return built;
        auto* fresh = new std::vector<uint32_t>();
        fresh->reserve(ncodepoints_ / kOffsetStride + 1);
        size_t off = 0;
        for (size_t cp = 0; off < data_.size(); ++cp) {
            if (cp % kOffsetStride == 0) fresh->push_back(static_cast<uint32_t>(off));
            off += utf8_codepoint_length(static_cast<unsigned char>(data_[off]));
        }
        const std::vector<uint32_t>* expected = nullptr;
        if (offsets_.compare_exchange_strong(expected, fresh, std::memory_order_acq_rel)) return fresh;
        delete fresh;
        return expected;
    }

    std::string data_;
    // Codepoint count of data_, computed once at construction. See length()
    // and is_ascii(); data_ is immutable after construction so this can
    // never go stale.
    size_t ncodepoints_ = 0;
    mutable std::atomic<const std::vector<uint32_t>*> offsets_{nullptr};
    mutable std::atomic<size_t> hash_{0};
};

// Out-of-line: these mirror StringStorage's own StaticStr-facing overloads
// above (by symmetry, so either operand order works) and can only be
// defined once StringStorage is a complete type.
inline bool StaticStr::equals(const StringStorage& other) const noexcept { return other.equals(*this); }
inline std::strong_ordering StaticStr::compare(const StringStorage& other) const noexcept {
    return 0 <=> other.compare(*this);
}
inline bool StaticStr::contains(const StringStorage& sub) const noexcept { return view().find(sub.bytes()) != std::string_view::npos; }

} // namespace rt

namespace builtins {
class str;
}

// `"paid"_s`: natpy_literal<str, "paid">(), as generated code writes a `str` literal.
template <rt::StrLiteral Text>
const rt::Ref<builtins::str>& operator""_s() {
    return rt::natpy_literal<builtins::str, Text>();
}
} // namespace NatPy

