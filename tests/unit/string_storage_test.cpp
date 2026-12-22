// Unit tests of StringStorage::byte_offset / the lazily built checkpoint table (runtime/include/natpy_rt/string.h):
// the 255/256-codepoint threshold, the checkpoint stride, mixed 1- to 4-byte codepoints, invalid and truncated
// UTF-8, slices, and concurrent first access; and the JSON string writer over the same text (json_native.h). Checked through test_check.h (always on).

#include <algorithm>
#include <cstdint>
#include <string>
#include <string_view>
#include <thread>
#include <vector>

#include "natpy_rt/json_native.h"
#include "natpy_rt/natpy.h"
#include "test_check.h"

using namespace NatPy::rt;

namespace {

// Codepoints of 1, 2, 3 and 4 bytes, cycled.
const char* const kPieces[] = {"a", "\xC3\xA9", "\xE2\x82\xAC", "\xF0\x9F\x98\x80"};

std::string cycled(size_t codepoints, bool ascii_only = false) {
    std::string out;
    for (size_t i = 0; i < codepoints; ++i) out += ascii_only ? kPieces[0] : kPieces[i % 4];
    return out;
}

// Reference byte offsets of every codepoint start, by the rule StringStorage's own count uses.
std::vector<size_t> reference_offsets(const std::string& s) {
    std::vector<size_t> offsets;
    size_t i = 0;
    while (i < s.size()) {
        offsets.push_back(i);
        i += utf8_codepoint_length(static_cast<unsigned char>(s[i]));
    }
    return offsets;
}

// Every codepoint index 0..length() maps to the reference offset, and every single-codepoint read and a
// sample of contiguous slices equal the reference bytes.
void check_against_reference(const std::string& text) {
    Ref<StringStorage> storage = natpy_make_ref<StringStorage>(text);
    const std::vector<size_t> offsets = reference_offsets(text);
    NATPY_REQUIRE(storage->length() == offsets.size());
    for (size_t i = 0; i < offsets.size(); ++i) {
        NATPY_CHECK_EQ(storage->byte_offset(i), offsets[i]);
        size_t end = i + 1 < offsets.size() ? offsets[i + 1] : text.size();
        NATPY_CHECK_EQ(storage->getitem_storage(static_cast<int64_t>(i)).bytes(),
                       std::string_view(text).substr(offsets[i], end - offsets[i]));
    }
    NATPY_CHECK_EQ(storage->byte_offset(offsets.size()), text.size());
    NATPY_CHECK_EQ(storage->byte_offset(offsets.size() + 5), text.size());
    for (size_t from = 0; from <= offsets.size(); from += 37) {
        for (size_t count : {size_t{0}, size_t{1}, size_t{63}, size_t{64}, size_t{65}, size_t{300}}) {
            size_t to = std::min(offsets.size(), from + count);
            size_t byte_from = from < offsets.size() ? offsets[from] : text.size();
            size_t byte_to = to < offsets.size() ? offsets[to] : text.size();
            StringStorage piece = storage->getitem_storage(
                Slice(static_cast<int64_t>(from), static_cast<int64_t>(to), std::nullopt));
            NATPY_CHECK_EQ(piece.bytes(), std::string_view(text).substr(byte_from, byte_to - byte_from));
            NATPY_CHECK_EQ(piece.length(), to > from ? to - from : size_t{0});
        }
    }
}

void test_thresholds_and_strides() {
    // Below, at and above the 256-codepoint indexing threshold and the 64-codepoint stride.
    for (size_t n : {size_t{0}, size_t{1}, size_t{63}, size_t{64}, size_t{65}, size_t{127}, size_t{128},
                     size_t{255}, size_t{256}, size_t{257}, size_t{319}, size_t{320}, size_t{321}, size_t{1000}}) {
        check_against_reference(cycled(n));
    }
}

void test_ascii_never_needs_a_table() {
    Ref<StringStorage> ascii = natpy_make_ref<StringStorage>(cycled(1000, true));
    NATPY_CHECK(ascii->is_ascii());
    for (size_t i : {size_t{0}, size_t{1}, size_t{500}, size_t{999}, size_t{1000}}) {
        NATPY_CHECK_EQ(ascii->byte_offset(i), i);
    }
}

void test_one_multibyte_codepoint_among_ascii() {
    std::string text = cycled(299, true) + "\xC3\xA9" + cycled(300, true);
    check_against_reference(text);
}

void test_invalid_and_truncated_utf8() {
    // Stray continuation bytes are one-byte codepoints, as the count treats them.
    std::string stray = cycled(200);
    stray.insert(150, "\x80\xBF");
    stray += std::string(120, '\x80');
    check_against_reference(stray);

    // A truncated sequence at the end is one codepoint: the lead byte and whatever follows it.
    for (const char* tail : {"\xE2\x82", "\xF0\x9F\x98", "\xC3", "\xF0"}) {
        std::string truncated = cycled(300) + tail;
        Ref<StringStorage> storage = natpy_make_ref<StringStorage>(truncated);
        NATPY_CHECK_EQ(storage->length(), size_t{301});
        check_against_reference(truncated);
        NATPY_CHECK_EQ(storage->getitem_storage(int64_t{300}).bytes(), std::string_view(tail));
        NATPY_CHECK_EQ(storage->byte_offset(301), truncated.size());
    }

    // A lone 0xFF lead byte and an overlong-looking prefix never read past the buffer either.
    check_against_reference(cycled(280) + "\xFF" + cycled(10));
    check_against_reference(std::string(400, '\xC0'));
}

void test_concurrent_first_access() {
    for (int round = 0; round < 20; ++round) {
        const std::string text = cycled(5000);
        Ref<StringStorage> storage = natpy_make_ref<StringStorage>(text);
        const std::vector<size_t> offsets = reference_offsets(text);
        std::vector<int> bad(8, 0);
        std::vector<std::thread> threads;
        for (int t = 0; t < 8; ++t) {
            threads.emplace_back([&, t] {
                for (size_t i = static_cast<size_t>(t); i < offsets.size(); i += 8) {
                    if (storage->byte_offset(i) != offsets[i]) ++bad[static_cast<size_t>(t)];
                    if (storage->getitem_storage(static_cast<int64_t>(i)).length() != 1) ++bad[static_cast<size_t>(t)];
                }
            });
        }
        for (std::thread& th : threads) th.join();
        for (int b : bad) NATPY_CHECK_EQ(b, 0);
    }
}

void test_copy_has_its_own_table() {
    Ref<StringStorage> original = natpy_make_ref<StringStorage>(cycled(600));
    NATPY_CHECK_EQ(original->byte_offset(599), reference_offsets(cycled(600))[599]);
    StringStorage copy(*original);
    NATPY_CHECK_EQ(copy.byte_offset(599), original->byte_offset(599));
    NATPY_CHECK_EQ(copy.length(), original->length());
}

std::string quoted(std::string_view text, bool ascii) {
    json_rt::Buffer out;
    out.put_quoted(text, ascii);
    return out.take();
}

// The JSON writer's rounds of escapes, at every fill level of its buffer: a round ending in a surrogate pair is the
// longest one.
void test_json_escapes_at_every_fill_level() {
    const std::string text = std::string(127, '\x01') + kPieces[3];
    std::string want = "\"";
    for (int i = 0; i < 127; ++i) want += "\\u0001";
    want += "\\ud83d\\ude00\"";
    size_t wrong = 0;
    for (size_t before = 0; before < 3000; ++before) {
        json_rt::Buffer out;
        const std::string filler(before, 'x');
        for (char c : filler) out.put(c);
        out.put_quoted(text, true);
        out.put(std::string_view(filler));
        wrong += out.view() != filler + want + filler;
    }
    NATPY_CHECK_EQ(wrong, size_t{0});
}

// A byte that is part of no character is the surrogate CPython holds it as, wherever the text ends.
void test_json_malformed_utf8() {
    NATPY_CHECK_EQ(quoted("ab\xF0", true), std::string("\"ab\\udcf0\""));
    NATPY_CHECK_EQ(quoted("\x80", true), std::string("\"\\udc80\""));
    NATPY_CHECK_EQ(quoted("ab\xE2\x82", true), std::string("\"ab\\udce2\\udc82\""));
    NATPY_CHECK_EQ(quoted("q\xC3", true), std::string("\"q\\udcc3\""));
    NATPY_CHECK_EQ(quoted("\xE2zz", true), std::string("\"\\udce2zz\""));
    NATPY_CHECK_EQ(quoted("\xC3\xA9\xE2\x82\xAC", true), std::string("\"\\u00e9\\u20ac\""));
    NATPY_CHECK_EQ(quoted("ab\xF0", false), std::string("\"ab\xF0\""));
}

// A complete `\uXXXX` that ends the text leaves the string unterminated; a cut one is the fault itself.
void test_json_escape_at_the_end() {
    const auto scan = [](std::string_view text) {
        int64_t pos = 1;
        std::string_view out;
        json_rt::Buffer scratch;
        return json_rt::scan_string(text, pos, out, scratch);
    };
    NATPY_CHECK(scan("\"\\u1234") == json_rt::StringFault::Unterminated);
    NATPY_CHECK(scan("\"\\u123") == json_rt::StringFault::UnicodeEscape);
    NATPY_CHECK(scan("\"\\u1234\"") == json_rt::StringFault::None);
}

}  // namespace

int main() {
    // One process lifecycle, as a generated main() runs it: shutdown stops the collector before exit.
    NatPy::rt::natpy_rt_process_init(0, nullptr);
    test_thresholds_and_strides();
    test_ascii_never_needs_a_table();
    test_one_multibyte_codepoint_among_ascii();
    test_invalid_and_truncated_utf8();
    test_concurrent_first_access();
    test_copy_has_its_own_table();
    test_json_escapes_at_every_fill_level();
    test_json_malformed_utf8();
    test_json_escape_at_the_end();
    NatPy::rt::natpy_rt_process_shutdown();
    return natpy::test::finish("string_storage_test");
}
