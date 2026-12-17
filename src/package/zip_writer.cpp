// zip_writer.cpp -- see zip_writer.h.

#include "zip_writer.h"

#include <algorithm>
#include <cerrno>
#include <cstdlib>
#include <cstring>
#include <ctime>
#include <fstream>
#include <set>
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

// Days from 1970-01-01 to a proleptic Gregorian date (H. Hinnant's days_from_civil).
constexpr std::int64_t days_from_civil(std::int64_t year, unsigned month, unsigned day) {
    year -= month <= 2 ? 1 : 0;
    const std::int64_t era = (year >= 0 ? year : year - 399) / 400;
    const unsigned year_of_era = static_cast<unsigned>(year - era * 400);
    const unsigned day_of_year = (153 * (month > 2 ? month - 3 : month + 9) + 2) / 5 + day - 1;
    const unsigned day_of_era = year_of_era * 365 + year_of_era / 4 - year_of_era / 100 + day_of_year;
    return era * 146097 + static_cast<std::int64_t>(day_of_era) - 719468;
}

// The inverse of days_from_civil.
void civil_from_days(std::int64_t days, int& year, int& month, int& day) {
    days += 719468;
    const std::int64_t era = (days >= 0 ? days : days - 146096) / 146097;
    const unsigned day_of_era = static_cast<unsigned>(days - era * 146097);
    const unsigned year_of_era =
        (day_of_era - day_of_era / 1460 + day_of_era / 36524 - day_of_era / 146096) / 365;
    const unsigned day_of_year = day_of_era - (365 * year_of_era + year_of_era / 4 - year_of_era / 100);
    const unsigned shifted_month = (5 * day_of_year + 2) / 153;
    day = static_cast<int>(day_of_year - (153 * shifted_month + 2) / 5 + 1);
    month = static_cast<int>(shifted_month < 10 ? shifted_month + 3 : shifted_month - 9);
    year = static_cast<int>(static_cast<std::int64_t>(year_of_era) + era * 400 + (month <= 2 ? 1 : 0));
}

// The earliest and the latest second a DOS date (7-bit year since 1980) and time (two-second units) can hold.
constexpr std::int64_t kFirstDosSecond = days_from_civil(1980, 1, 1) * 86400;
constexpr std::int64_t kLastDosSecond = days_from_civil(2107, 12, 31) * 86400 + 23 * 3600 + 59 * 60 + 58;

// `SOURCE_DATE_EPOCH` when it holds a plain non-negative integer.
std::optional<std::int64_t> source_date_epoch() {
    const char* value = std::getenv("SOURCE_DATE_EPOCH");
    if (value == nullptr) return std::nullopt;
    std::string_view text(value);
    while (!text.empty() && (text.front() == ' ' || text.front() == '\t')) text.remove_prefix(1);
    while (!text.empty() && (text.back() == ' ' || text.back() == '\t' || text.back() == '\r' || text.back() == '\n')) {
        text.remove_suffix(1);
    }
    if (text.empty() || text.size() > 18) return std::nullopt;
    std::int64_t seconds = 0;
    for (const char c : text) {
        if (c < '0' || c > '9') return std::nullopt;
        seconds = seconds * 10 + (c - '0');
    }
    return seconds;
}

// The `time_t` to hand to miniz so that its DOS conversion writes the UTC wall-clock fields of `epoch_seconds`.
// miniz turns a `time_t` into DOS fields through localtime(), so the fields wanted are rebuilt as *local* time with
// mktime(): localtime(mktime(fields)) yields the same fields in any time zone, and the archive bytes do not depend
// on where it was built. (A wall-clock time that falls in a daylight-saving gap of the build machine's zone does not
// exist there and shifts by the gap.)
std::time_t dos_local_time(std::int64_t epoch_seconds) {
    epoch_seconds = std::clamp(epoch_seconds, kFirstDosSecond, kLastDosSecond);
    const std::int64_t days = epoch_seconds / 86400;
    const std::int64_t second_of_day = epoch_seconds % 86400;

    int year = 1980, month = 1, day = 1;
    civil_from_days(days, year, month, day);

    std::tm fields{};
    fields.tm_year = year - 1900;
    fields.tm_mon = month - 1;
    fields.tm_mday = day;
    fields.tm_hour = static_cast<int>(second_of_day / 3600);
    fields.tm_min = static_cast<int>(second_of_day % 3600 / 60);
    fields.tm_sec = static_cast<int>(second_of_day % 60) & ~1;  // DOS time counts two-second units
    fields.tm_isdst = -1;
    std::time_t local = std::mktime(&fields);
    if (local == static_cast<std::time_t>(-1)) {
        std::tm first{};
        first.tm_year = 80;
        first.tm_mon = 0;
        first.tm_mday = 1;
        first.tm_isdst = -1;
        local = std::mktime(&first);
    }
    return local;
}

std::time_t entry_time(const ZipOptions& options) {
    if (options.timestamp.has_value()) return dos_local_time(*options.timestamp);
    return dos_local_time(source_date_epoch().value_or(kFirstDosSecond));
}

// A path as UTF-8 for messages; never throws, unlike path::string() on Windows.
std::string display_path(const std::filesystem::path& path) {
    const std::u8string text = path.generic_u8string();
    return std::string(reinterpret_cast<const char*>(text.data()), text.size());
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

// Entry data held in memory, read through miniz's pull callback.
struct MemorySource {
    std::string_view data;
};

size_t read_memory(void* opaque, mz_uint64 file_ofs, void* buffer, size_t count) {
    const auto* source = static_cast<const MemorySource*>(opaque);
    if (file_ofs >= source->data.size()) return 0;
    const size_t take = static_cast<size_t>(std::min<std::uint64_t>(count, source->data.size() - file_ofs));
    std::memcpy(buffer, source->data.data() + file_ofs, take);
    return take;
}

// Entry data streamed from a file. miniz reads sequentially, so the stream is only repositioned if asked to.
struct FileSource {
    std::ifstream in;
    std::uint64_t position = 0;  // offset of the stream's get pointer
    std::uint64_t total = 0;     // bytes handed to miniz
    bool failed = false;         // a read error, as opposed to the end of the file
};

size_t read_file(void* opaque, mz_uint64 file_ofs, void* buffer, size_t count) {
    auto* source = static_cast<FileSource*>(opaque);
    if (file_ofs != source->position) {
        source->in.clear();
        source->in.seekg(static_cast<std::streamoff>(file_ofs));
        if (!source->in) {
            source->failed = true;
            return 0;
        }
        source->position = file_ofs;
    }
    source->in.read(static_cast<char*>(buffer), static_cast<std::streamsize>(count));
    const std::streamsize got = source->in.gcount();
    if (source->in.bad()) {
        source->failed = true;
        return 0;
    }
    source->position += static_cast<std::uint64_t>(got);
    source->total += static_cast<std::uint64_t>(got);
    return static_cast<size_t>(got);
}

}  // namespace

bool zip64_required(std::uint64_t data_bytes, std::uint64_t entry_count) {
    return data_bytes >= kZip64DataThreshold || entry_count > kPlainZipMaxEntries;
}

struct ZipWriter::Impl {
    std::string error;      // the first error; sticky
    std::string io_detail;  // what the I/O callbacks saw, for the message of the miniz error that follows
    std::uint64_t entries = 0;
    int level = 6;
    std::time_t stamp = 0;
    std::filesystem::path shown_path;  // as the caller gave it, for messages
    std::filesystem::path real_path;   // the extended-length spelling the stream opens
    std::ofstream out;
    std::uint64_t position = 0;  // offset of the stream's put pointer
    mz_zip_archive zip;
    bool file_open = false;  // `out` is open on a file this writer created
    bool zip_live = false;   // miniz's writer state is initialized
    bool finished = false;
    std::set<std::string> names;  // the entries added so far; a repeated name is refused

    Impl() { mz_zip_zero_struct(&zip); }
    ~Impl() { abort_archive(); }

    // Releases miniz's state and removes the partial file; harmless once the archive is finished.
    void abort_archive() {
        if (zip_live) {
            mz_zip_writer_end(&zip);
            zip_live = false;
        }
        if (file_open) {
            out.close();
            std::error_code ignored;
            std::filesystem::remove(real_path, ignored);
            file_open = false;
        }
    }

    bool fail(const std::string& message) {
        if (error.empty()) error = message;
        abort_archive();
        return false;
    }

    // `what` with the OS's reason when the stream's last operation set errno (no space left, an I/O error on a share).
    static std::string with_os_reason(const char* what, int code) {
        return code != 0 ? std::string(what) + ": " + std::strerror(code) : std::string(what);
    }

    std::string miniz_problem() {
        std::string why = mz_zip_get_error_string(mz_zip_peek_last_error(&zip));
        if (!io_detail.empty()) why += " (" + io_detail + ")";
        return why;
    }

    // miniz's output callback. A local header is rewritten once its entry's data is known
    // (MZ_ZIP_FLAG_WRITE_HEADER_SET_SIZE), so the offset can go backwards; everything else appends.
    static size_t write_callback(void* opaque, mz_uint64 file_ofs, const void* buffer, size_t count) {
        auto* self = static_cast<Impl*>(opaque);
        try {
            if (count == 0) return 0;
            if (file_ofs != self->position) {
                errno = 0;
                self->out.seekp(static_cast<std::streamoff>(file_ofs));
                if (!self->out) {
                    self->io_detail = with_os_reason("seeking in the output failed", errno);
                    return 0;
                }
            }
            errno = 0;
            self->out.write(static_cast<const char*>(buffer), static_cast<std::streamsize>(count));
            if (!self->out) {
                self->io_detail = with_os_reason("writing the output failed", errno);
                return 0;
            }
            self->position = file_ofs + count;
            return count;
        } catch (...) {
            return 0;
        }
    }

    // The checks every add_* shares. Returns false (with the error recorded) when the entry cannot be added.
    bool begin_entry(std::string_view name) {
        if (!error.empty()) return false;
        if (finished) return fail("the archive is already finished");
        if (!zip_live) return fail("the archive is not open");
        if (const std::string problem = name_problem(name); !problem.empty()) {
            return fail("cannot add the entry '" + std::string(name) + "': " + problem);
        }
        if (names.find(std::string(name)) != names.end()) {
            return fail("cannot add the entry '" + std::string(name) + "': it is already in the archive");
        }
        return true;
    }

    // Adds one entry whose `size` bytes `reader` produces.
    bool add_entry(const std::string& name, mz_file_read_func reader, void* reader_state, std::uint64_t size) {
        io_detail.clear();
        const mz_uint flags = static_cast<mz_uint>(level) | MZ_ZIP_FLAG_WRITE_HEADER_SET_SIZE;
        const std::time_t file_time = stamp;
        if (!mz_zip_writer_add_read_buf_callback(&zip, name.c_str(), reader, reader_state, size, &file_time, nullptr, 0,
                                                 flags, nullptr, 0, nullptr, 0)) {
            return fail("cannot add the entry '" + name + "' to '" + display_path(shown_path) +
                        "': " + miniz_problem());
        }
        ++entries;
        names.insert(name);
        return true;
    }
};

ZipWriter::ZipWriter() : impl_(std::make_unique<Impl>()) {}

ZipWriter::~ZipWriter() = default;

bool ZipWriter::open(const std::filesystem::path& archive_path, const ZipOptions& options) {
    Impl& self = *impl_;
    if (!self.error.empty()) return false;
    if (self.zip_live || self.finished) return self.fail("the archive is already open");
    if (options.compression_level < 0 || options.compression_level > 9) {
        return self.fail("the compression level " + std::to_string(options.compression_level) + " is not 0 to 9");
    }

    self.shown_path = archive_path;
    self.real_path = driver::extended_path(archive_path);
    self.out.open(self.real_path, std::ios::binary | std::ios::out | std::ios::trunc);
    if (!self.out) return self.fail("cannot create '" + display_path(archive_path) + "'");
    self.file_open = true;
    self.position = 0;
    self.level = options.compression_level;
    self.stamp = entry_time(options);

    mz_zip_zero_struct(&self.zip);
    self.zip.m_pWrite = &Impl::write_callback;
    self.zip.m_pIO_opaque = &self;
    const mz_uint flags = options.force_zip64 ? static_cast<mz_uint>(MZ_ZIP_FLAG_WRITE_ZIP64) : 0;
    if (!mz_zip_writer_init_v2(&self.zip, 0, flags)) {
        return self.fail("cannot start the archive '" + display_path(archive_path) + "': " + self.miniz_problem());
    }
    self.zip_live = true;
    return true;
}

bool ZipWriter::add_bytes(std::string_view entry_name, std::string_view contents) {
    Impl& self = *impl_;
    if (!self.begin_entry(entry_name)) return false;
    MemorySource source{contents};
    return self.add_entry(std::string(entry_name), &read_memory, &source, contents.size());
}

bool ZipWriter::add_file(std::string_view entry_name, const std::filesystem::path& source) {
    Impl& self = *impl_;
    if (!self.begin_entry(entry_name)) return false;

    const std::string name(entry_name);
    const std::filesystem::path real_source = driver::extended_path(source);
    std::error_code ec;
    if (!std::filesystem::is_regular_file(real_source, ec)) {
        return self.fail("cannot add the entry '" + name + "': '" + display_path(source) + "' is " +
                         (ec ? ec.message() : std::string("not a regular file")));
    }
    const std::uintmax_t size = std::filesystem::file_size(real_source, ec);
    if (ec) {
        return self.fail("cannot add the entry '" + name + "': cannot size '" + display_path(source) + "': " +
                         ec.message());
    }

    FileSource reader;
    reader.in.open(real_source, std::ios::binary);
    if (!reader.in) {
        return self.fail("cannot add the entry '" + name + "': cannot open '" + display_path(source) + "' for reading");
    }
    if (!self.add_entry(name, &read_file, &reader, size)) return false;

    // miniz stores however many bytes the callback produced, so a file that shrank (or could not be read) while it
    // was being added would silently give a short entry.
    if (reader.failed) {
        return self.fail("cannot add the entry '" + name + "': reading '" + display_path(source) + "' failed");
    }
    if (reader.total != size) {
        return self.fail("cannot add the entry '" + name + "': '" + display_path(source) +
                         "' changed size while it was being read");
    }
    return true;
}

bool ZipWriter::finish() {
    Impl& self = *impl_;
    if (!self.error.empty()) return false;
    if (self.finished) return self.fail("the archive is already finished");
    if (!self.zip_live) return self.fail("the archive is not open");

    self.io_detail.clear();
    if (!mz_zip_writer_finalize_archive(&self.zip)) {
        return self.fail("cannot finish the archive '" + display_path(self.shown_path) + "': " + self.miniz_problem());
    }
    mz_zip_writer_end(&self.zip);
    self.zip_live = false;

    errno = 0;
    self.out.flush();
    const bool flushed = static_cast<bool>(self.out);
    self.out.close();
    if (!flushed || self.out.fail()) {
        return self.fail(Impl::with_os_reason(("cannot write the archive '" + display_path(self.shown_path) +
                                               "' completely").c_str(),
                                              errno));
    }
    self.file_open = false;
    self.finished = true;
    return true;
}

const std::string& ZipWriter::error() const { return impl_->error; }

std::uint64_t ZipWriter::entry_count() const { return impl_->entries; }

}  // namespace natpy::package
