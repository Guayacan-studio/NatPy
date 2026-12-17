#pragma once

// Portable "truncate an already-open file to `size` bytes" primitive,
// needed by `io.py`'s `FileIO.truncate()` (05-stdlib/modules.md's `io`
// row). Real OS-level truncation has no name that exists on every
// platform this project targets: POSIX's `ftruncate` needs `<unistd.h>`
// (not shipped by MSVC's CRT at all), MSVC/mingw's `_chsize_s` needs
// `<io.h>` (not a POSIX header -- doesn't exist on Linux/macOS either).
// `@__cpp_include__` (docs/04-compiler-internals/cpp-glue.md) has no
// conditional form, so the platform split has to live in ONE header that
// owns both `#include`s behind its own `#ifdef` -- the same shape
// `random.h`/`zlib.h` already use for their own platform/vendor-specific
// glue -- rather than `io.py` itself trying to `@__cpp_include__` a
// header that doesn't exist on the other platform family.

#ifdef _WIN32
#include <io.h>
#else
#include <unistd.h>
#endif

#include <cstdint>
#include <string>
#include <string_view>
#include <vector>

namespace NatPy {
namespace rt {

// Truncates the file behind `fd` (from `fileno(FILE*)`/`_fileno(FILE*)`,
// io.py's own `_c_fileno`) to `size` bytes. Returns true on success, false
// on failure -- `errno` is left set by whichever platform call ran
// (`_chsize_s` sets `errno` on failure exactly like `ftruncate` does, not
// just its own `errno_t` return value), so a caller can reuse the same
// `errno`-classification path a failed `fopen`/`fseek` already has.
inline bool natpy_ftruncate(int fd, int64_t size) {
#ifdef _WIN32
    return _chsize_s(fd, size) == 0;
#else
    return ::ftruncate(fd, static_cast<off_t>(size)) == 0;
#endif
}

// Text-stream line splitting for `io.py`'s `TextIOWrapper`, byte-level over UTF-8 (every terminator is ASCII and a
// UTF-8 continuation byte never equals one, so no decoding is needed) and linear in the text. Each piece keeps its
// terminator. `mode` is the read-side `newline` setting:
//   0  "\n" ends a line                      1  "\n", "\r" and "\r\n" end a line, kept as read
//   2  "\r" ends a line                      3  "\r\n" ends a line
//   4  like 1, every terminator turned into "\n" (`newline=None`)
// `source_lengths` receives the byte length each piece had in the input, which differs from the piece's own only
// in mode 4.
inline void natpy_rt_split_lines(std::string_view text, int mode, std::vector<std::string>& pieces,
                                 std::vector<int64_t>& source_lengths) {
    size_t start = 0;
    const size_t n = text.size();
    // Closes the piece ending at `end`, whose last `terminator_len` bytes are its terminator.
    auto emit = [&](size_t end, size_t terminator_len, bool translate) {
        std::string piece(text.substr(start, end - start - terminator_len));
        if (terminator_len != 0) {
            if (translate) {
                piece.push_back('\n');
            } else {
                piece.append(text.substr(end - terminator_len, terminator_len));
            }
        }
        source_lengths.push_back(static_cast<int64_t>(end - start));
        pieces.push_back(std::move(piece));
        start = end;
    };
    size_t i = 0;
    while (i < n) {
        const char c = text[i];
        if (mode == 0) {
            if (c == '\n') emit(i + 1, 1, false);
            i += 1;
        } else if (mode == 2) {
            if (c == '\r') emit(i + 1, 1, false);
            i += 1;
        } else if (mode == 3) {
            if (c == '\r' && i + 1 < n && text[i + 1] == '\n') {
                emit(i + 2, 2, false);
                i += 2;
            } else {
                i += 1;
            }
        } else if (c == '\r') {
            const size_t len = (i + 1 < n && text[i + 1] == '\n') ? 2 : 1;
            emit(i + len, len, mode == 4);
            i += len;
        } else {
            if (c == '\n') emit(i + 1, 1, false);
            i += 1;
        }
    }
    if (start < n) emit(n, 0, false);
}

// `text` with every "\n" replaced by `terminator` (the write-side `newline` setting).
inline std::string natpy_rt_replace_newlines(std::string_view text, std::string_view terminator) {
    std::string out;
    out.reserve(text.size());
    for (char c : text) {
        if (c == '\n') {
            out.append(terminator);
        } else {
            out.push_back(c);
        }
    }
    return out;
}

}  // namespace rt
}  // namespace NatPy
