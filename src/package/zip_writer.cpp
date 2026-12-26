// zip_writer.cpp -- see zip_writer.h.

#include "zip_writer.h"

#include <algorithm>
#include <cerrno>
#include <chrono>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fstream>
#include <set>
#include <sstream>
#include <system_error>

// MINIZ_NO_ZLIB_COMPATIBLE_NAMES is defined for every natpy translation unit (builder/scons_main.py), so miniz's
// zlib-lookalike macros (crc32, compress, ...) never reach the rest of the compiler.
#include "miniz.h"

#include "../driver/long_path.h"

namespace natpy::package {

namespace {

// ---------------------------------------------------------------------------------------------------------------
// Timestamps
// ---------------------------------------------------------------------------------------------------------------

using Seconds = std::chrono::sys_seconds;

// The earliest and the latest second a DOS date (7-bit year since 1980) and time (two-second units) can hold.
constexpr Seconds kFirstDosSecond = std::chrono::sys_days{std::chrono::year{1980} / 1 / 1};
constexpr Seconds kLastDosSecond = std::chrono::sys_days{std::chrono::year{2107} / 12 / 31} + std::chrono::seconds{86398};

// `SOURCE_DATE_EPOCH` when it holds a plain non-negative integer.
std::optional<std::int64_t> source_date_epoch() {
    const char* value = std::getenv("SOURCE_DATE_EPOCH");
    std::istringstream text(value != nullptr ? value : "");
    std::int64_t seconds = 0;
    if (!(text >> seconds) || seconds < 0) return std::nullopt;
    text >> std::ws;
    return text.eof() ? std::optional(seconds) : std::nullopt;
}

// The `time_t` to hand to miniz so that its DOS conversion writes the UTC wall-clock fields of the entries' time.
// miniz turns a `time_t` into DOS fields through localtime(), so the fields wanted are rebuilt as *local* time with
// mktime(): localtime(mktime(fields)) yields the same fields in any time zone, and the archive bytes do not depend
// on where it was built. (A wall-clock time that falls in a daylight-saving gap of the build machine's zone does not
// exist there and shifts by the gap.)
std::time_t entry_time(const ZipOptions& options) {
    const std::optional<std::int64_t> asked = options.timestamp.has_value() ? options.timestamp : source_date_epoch();
    const Seconds time = std::clamp(asked.has_value() ? Seconds{std::chrono::seconds{*asked}} : kFirstDosSecond,
                                    kFirstDosSecond, kLastDosSecond);
    const auto day = std::chrono::floor<std::chrono::days>(time);
    const std::chrono::year_month_day date{day};
    const std::chrono::hh_mm_ss clock{time - day};
    std::tm fields{};
    fields.tm_year = static_cast<int>(date.year()) - 1900;
    fields.tm_mon = static_cast<int>(static_cast<unsigned>(date.month())) - 1;
    fields.tm_mday = static_cast<int>(static_cast<unsigned>(date.day()));
    fields.tm_hour = static_cast<int>(clock.hours().count());
    fields.tm_min = static_cast<int>(clock.minutes().count());
    fields.tm_sec = static_cast<int>(clock.seconds().count()) & ~1;  // DOS time counts two-second units
    fields.tm_isdst = -1;
    return std::mktime(&fields);
}

// A path as UTF-8 for messages; never throws, unlike path::string() on Windows.
std::string display_path(const std::filesystem::path& path) {
    const std::u8string text = path.generic_u8string();
    return std::string(text.begin(), text.end());
}

constexpr std::uint64_t kZip64DataThreshold = std::uint64_t{1} << 31;
constexpr std::uint64_t kPlainZipMaxEntries = 65535;

// Why an entry name is refused, or empty when it is fine.
std::string name_problem(std::string_view name) {
    if (name.empty()) return "an entry needs a name";
    if (name.size() > 0xFFFF) return "the name is longer than 65535 bytes";
    if (name.front() == '/') return "the name must be relative";
    if (name.back() == '/') return "directory entries are not written";
    for (const char c : name) {
        const auto byte = static_cast<unsigned char>(c);
        if (byte < 0x20 || byte == 0x7F) return "the name contains a control character";
        if (c == '\\') return "the name must use '/' separators";
    }
    return {};
}

// The data of the entry being added, digested as miniz pulls it.
struct EntrySource {
    std::istream& in;
    Sha256 hasher;
    std::uint64_t size = 0;
};

// miniz's input callback. It reads front to back, so the offset is where the stream is.
size_t read_callback(void* opaque, mz_uint64, void* buffer, size_t count) {
    auto* source = static_cast<EntrySource*>(opaque);
    source->in.read(static_cast<char*>(buffer), static_cast<std::streamsize>(count));
    const auto got = static_cast<std::size_t>(source->in.gcount());
    source->hasher.update(buffer, got);
    source->size += got;
    return got;
}

}  // namespace

bool zip64_required(std::uint64_t data_bytes, std::uint64_t entry_count) {
    return data_bytes >= kZip64DataThreshold || entry_count > kPlainZipMaxEntries;
}

struct ZipWriter::Impl {
    enum class State { NotOpen, Open, Finished };
    State state = State::NotOpen;
    std::string error;  // the first error; sticky
    int level = 6;
    std::time_t stamp = 0;
    std::filesystem::path shown_path;  // as the caller gave it, for messages
    std::filesystem::path real_path;   // the extended-length spelling the stream opens
    std::ofstream out;
    std::string output_error;
    std::uint64_t position = 0;  // offset of the stream's put pointer
    mz_zip_archive zip;
    std::set<std::string> names;  // the entries added so far; a repeated name is refused

    ~Impl() { abort_archive(); }

    // Releases miniz's state and removes the partial file of an archive that is not finished.
    void abort_archive() {
        if (state != State::Open) return;
        state = State::NotOpen;
        mz_zip_writer_end(&zip);
        out.close();
        std::error_code ignored;
        std::filesystem::remove(real_path, ignored);
    }

    bool fail(const std::string& message) {
        error = message;
        abort_archive();
        return false;
    }

    // Whether a call that needs the archive in state `wanted` can go on; a misplaced one is an error like any other.
    bool expect(State wanted) {
        if (!error.empty()) return false;
        if (state == wanted) return true;
        return fail(state == State::NotOpen ? "the archive is not open"
                    : state == State::Open  ? "the archive is already open"
                                            : "the archive is already finished");
    }

    // miniz's error, with the system's when it was the output that failed.
    std::string problem() { return mz_zip_get_error_string(mz_zip_peek_last_error(&zip)) + output_error; }

    // Whether the output is still good; keeps the system's reason when it is not.
    bool output_good() {
        if (!out) output_error = std::string(" (") + std::strerror(errno) + ")";
        return static_cast<bool>(out);
    }

    // miniz's output callback. A local header is rewritten once its entry's data is known
    // (MZ_ZIP_FLAG_WRITE_HEADER_SET_SIZE), so the offset can go backwards; everything else appends.
    static size_t write_callback(void* opaque, mz_uint64 offset, const void* buffer, size_t count) {
        auto* self = static_cast<Impl*>(opaque);
        if (offset != self->position) self->out.seekp(static_cast<std::streamoff>(offset));
        self->out.write(static_cast<const char*>(buffer), static_cast<std::streamsize>(count));
        self->position = offset + count;
        return self->output_good() ? count : 0;
    }

    // Adds one entry of exactly `size` bytes.
    bool add(std::string_view entry_name, std::istream& in, std::uint64_t size, EntryDigest* digest) {
        const std::string name(entry_name);
        std::string why = name_problem(name);
        if (why.empty() && !names.insert(name).second) why = "it is already in the archive";
        if (!why.empty()) return fail("cannot add the entry '" + name + "': " + why);
        EntrySource source{in, {}, 0};
        const mz_uint flags = static_cast<mz_uint>(level) | MZ_ZIP_FLAG_WRITE_HEADER_SET_SIZE;
        if (!mz_zip_writer_add_read_buf_callback(&zip, name.c_str(), &read_callback, &source, size, &stamp, nullptr, 0,
                                                 flags, nullptr, 0, nullptr, 0)) {
            return fail("cannot add the entry '" + name + "' to '" + display_path(shown_path) + "': " + problem());
        }
        // miniz stores however many bytes it was given, up to `size`: a read error, or another process writing the file
        // meanwhile, would silently give a partial entry.
        if (in.bad() || source.size != size || in.peek() != std::char_traits<char>::eof()) {
            return fail("cannot add the entry '" + name + "': its data cannot be read whole, or is being written");
        }
        if (digest != nullptr) *digest = {source.hasher.finish(), source.size};
        return true;
    }
};

ZipWriter::ZipWriter() : impl_(std::make_unique<Impl>()) {}

ZipWriter::~ZipWriter() = default;

bool ZipWriter::open(const std::filesystem::path& archive_path, const ZipOptions& options) {
    Impl& self = *impl_;
    if (!self.expect(Impl::State::NotOpen)) return false;
    if (options.compression_level < 0 || options.compression_level > 9) {
        return self.fail("the compression level " + std::to_string(options.compression_level) + " is not 0 to 9");
    }

    self.shown_path = archive_path;
    self.real_path = driver::extended_path(archive_path);
    self.out.open(self.real_path, std::ios::binary | std::ios::out | std::ios::trunc);
    if (!self.out) return self.fail("cannot create '" + display_path(archive_path) + "'");
    self.level = options.compression_level;
    self.stamp = entry_time(options);
    self.state = Impl::State::Open;

    // The arguments are valid, so this can only run out of memory, which the first entry then reports.
    mz_zip_zero_struct(&self.zip);
    self.zip.m_pWrite = &Impl::write_callback;
    self.zip.m_pIO_opaque = &self;
    mz_zip_writer_init_v2(&self.zip, 0, options.force_zip64 ? static_cast<mz_uint>(MZ_ZIP_FLAG_WRITE_ZIP64) : 0);
    return true;
}

bool ZipWriter::add_bytes(std::string_view entry_name, std::string_view contents, EntryDigest* digest) {
    if (!impl_->expect(Impl::State::Open)) return false;
    std::istringstream in{std::string(contents)};
    return impl_->add(entry_name, in, contents.size(), digest);
}

bool ZipWriter::add_file(std::string_view entry_name, const std::filesystem::path& source, EntryDigest* digest) {
    if (!impl_->expect(Impl::State::Open)) return false;
    const std::filesystem::path real_source = driver::extended_path(source);
    std::error_code ec;
    std::ifstream in;
    if (std::filesystem::is_regular_file(real_source, ec)) in.open(real_source, std::ios::binary);
    if (!in.is_open()) {
        return impl_->fail("cannot add the entry '" + std::string(entry_name) + "': '" + display_path(source) +
                           "' is not a file that can be read");
    }
    return impl_->add(entry_name, in, std::filesystem::file_size(real_source, ec), digest);
}

bool ZipWriter::finish() {
    Impl& self = *impl_;
    if (!self.expect(Impl::State::Open)) return false;
    const bool finalized = mz_zip_writer_finalize_archive(&self.zip) != 0;
    self.out.close();
    const bool written = self.output_good();
    if (!finalized || !written) {
        return self.fail("cannot finish the archive '" + display_path(self.shown_path) + "': " + self.problem());
    }
    mz_zip_writer_end(&self.zip);
    self.state = Impl::State::Finished;
    return true;
}

const std::string& ZipWriter::error() const { return impl_->error; }

std::uint64_t ZipWriter::entry_count() const { return impl_->names.size(); }

}  // namespace natpy::package
