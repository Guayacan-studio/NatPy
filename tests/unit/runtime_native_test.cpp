// Unit tests of the glue between the stdlib and the platform (natpy_rt/*_native.h, natpy_rt/text_scan.h): what the
// operating system refuses, which `os.py` turns into an OSError, and the malformed or borderline text that the byte-level
// halves of `json`, `io` and `str` meet. What only one platform has is tested on it. Built once per memory backend, with
// tests/unit/rt_state_tu.cpp as the state's owner.
#include <array>
#include <cerrno>
#include <clocale>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

#include "natpy_rt/io_native.h"
#include "natpy_rt/json_native.h"
#include "natpy_rt/locale_native.h"
#include "natpy_rt/natpy.h"
#include "natpy_rt/text_scan.h"
#include "natpy_rt/time_native.h"
#include "test_check.h"

// Last: it brings in <windows.h>, whose macros (`min`, `small`) the headers above must not see.
#include "natpy_rt/os_native.h"

#if !defined(_WIN32)
#include <sys/resource.h>
#endif

namespace runtime_native_test {

namespace fs = std::filesystem;
namespace os = NatPy::rt::os;
namespace json = NatPy::rt::json_rt;
namespace rt = NatPy::rt;

template <typename E, typename F>
std::string raised(F&& run) {
    try {
        run();
    } catch (rt::NatpyThrown& thrown) {
        if (rt::natpy_isa<E>(thrown.exc.get())) return rt::natpy_exception_str_utf8(thrown.exc.get());
        return "another exception";
    }
    return "nothing raised";
}

struct Entry {
    std::string name;
    int64_t kind;
    bool operator==(const Entry&) const = default;
};

void test_files(const fs::path& root) {
    const std::string file = (root / "file").string(), other = (root / "other").string(), missing = (root / "missing").string();
    std::ofstream(file) << "text";
    std::ofstream(other) << "other";

    NATPY_CHECK(os::rename_(missing.c_str(), (root / "new").string().c_str()) == -1 && errno == ENOENT);
    NATPY_CHECK(os::replace_(missing.c_str(), other.c_str()) == -1 && errno == ENOENT);
#if defined(_WIN32)
    NATPY_CHECK(os::rename_(file.c_str(), other.c_str()) == -1 && errno == EEXIST);
#endif
    NATPY_CHECK_EQ(os::replace_(other.c_str(), file.c_str()), 0);
    NATPY_CHECK_EQ(fs::file_size(file), uintmax_t{5});

    const auto stat = [](const std::string& path, int64_t& mode, double& mtime) {
        int64_t ino, dev, nlink, uid, gid, size, atime_ns, mtime_ns, ctime_ns;
        double atime, ctime;
        return os::stat_fill(path.c_str(), 1, &mode, &ino, &dev, &nlink, &uid, &gid, &size, &atime, &mtime, &ctime, &atime_ns,
                             &mtime_ns, &ctime_ns);
    };
    int64_t mode = 0;
    double mtime = 0;
    NATPY_CHECK(stat(missing, mode, mtime) == -1 && errno == ENOENT);
    NATPY_CHECK(stat(root.string(), mode, mtime) == 0 && os::mode_isdir(mode) == 1 && os::mode_isreg(mode) == 0);
    NATPY_CHECK(stat(file, mode, mtime) == 0 && os::mode_isdir(mode) == 0 && os::mode_isreg(mode) == 1);

    NATPY_CHECK(os::utime_(missing.c_str(), 0, 0, 0) == -1 && errno == ENOENT);
    NATPY_CHECK_EQ(os::utime_(file.c_str(), 1, 5.0, 1000.5), 0);
    NATPY_CHECK(stat(file, mode, mtime) == 0 && mtime == 1000.5);
#if defined(_WIN32)
    NATPY_CHECK(os::utime_(file.c_str(), 1, -1e11, -1e11) == -1 && errno == EINVAL);  // before 1601
#endif
    int64_t seconds = 0;
    long nanoseconds = 0;
    os::split_secs_ns_(-1.25, &seconds, &nanoseconds);
    NATPY_CHECK(seconds == -2 && nanoseconds == 750000000);
    os::split_secs_ns_(1.25, &seconds, &nanoseconds);
    NATPY_CHECK(seconds == 1 && nanoseconds == 250000000);

    char short_buffer[1];
    NATPY_CHECK_EQ(os::getcwd_(short_buffer, sizeof(short_buffer)), -1);
    NATPY_CHECK_EQ(errno, ERANGE);
    NATPY_CHECK_EQ(os::sync_(), 0);
}

void test_directories(const fs::path& root) {
    fs::create_directories(root / "listed" / "inner");
    std::ofstream(root / "listed" / "plain") << "x";
#if defined(_WIN32)
    // A junction needs no privilege, as a symbolic link does.
    const std::string link = "mklink /J \"" + (root / "listed" / "link").string() + "\" \"" + root.string() + "\" >NUL";
    NATPY_CHECK_EQ(std::system(link.c_str()), 0);
#else
    fs::create_symlink(root, root / "listed" / "link");
#endif
    const int64_t handle = os::dir_open((root / "listed").string().c_str());
    NATPY_REQUIRE(handle != 0);
    std::vector<Entry> entries;
    char name[256];
    int64_t kind = 0;
    while (os::dir_next(handle, name, sizeof(name), &kind) == 1) entries.push_back({name, kind});
    NATPY_CHECK_EQ(os::dir_close(handle), 0);
    const auto has = [&](const char* text, int64_t of) {
        // 0: a file system that does not say.
        for (const Entry& e : entries) {
            if (e.name == text) return e.kind == of || e.kind == 0;
        }
        return false;
    };
    NATPY_CHECK(entries.size() == 3 && has("plain", 1) && has("inner", 2) && has("link", 3));
    NATPY_CHECK(os::dir_open((root / "missing").string().c_str()) == 0 && errno == ENOENT);
#if defined(_WIN32)
    ::RemoveDirectoryA((root / "listed" / "link").string().c_str());
#else
    // A directory whose descriptor something else closed.
    DIR* const broken = ::opendir(root.string().c_str());
    ::close(::dirfd(broken));
    NATPY_CHECK(os::dir_next(reinterpret_cast<int64_t>(broken), name, sizeof(name), &kind) == -1 && errno == EBADF);
#endif
}

// Opens pipes until the process may have no more descriptors.
void test_pipes() {
#if !defined(_WIN32)
    rlimit limit{};
    ::getrlimit(RLIMIT_NOFILE, &limit);
    rlimit low = limit;
    low.rlim_cur = 40;
    ::setrlimit(RLIMIT_NOFILE, &low);
#endif
    std::vector<int64_t> open;
    int64_t read = -1, write = -1;
    while (open.size() < 20000 && os::pipe_(&read, &write) == 0) open.insert(open.end(), {read, write});
    const int error = errno;
    for (int64_t fd : open) os::close_(fd);
#if !defined(_WIN32)
    ::setrlimit(RLIMIT_NOFILE, &limit);
#endif
    NATPY_CHECK_EQ(error, EMFILE);
    NATPY_CHECK(!open.empty() && open.size() < 20000);
}

#if defined(_WIN32)
void test_win32_errors() {
    const auto error_of = [](DWORD code) {
        ::SetLastError(code);
        NATPY_CHECK_EQ(os::fail_with_last_error_(), -1);
        return errno;
    };
    NATPY_CHECK_EQ(error_of(ERROR_FILE_NOT_FOUND), ENOENT);
    NATPY_CHECK_EQ(error_of(ERROR_PATH_NOT_FOUND), ENOENT);
    NATPY_CHECK_EQ(error_of(ERROR_ACCESS_DENIED), EACCES);
    NATPY_CHECK_EQ(error_of(ERROR_SHARING_VIOLATION), EACCES);
    NATPY_CHECK_EQ(error_of(ERROR_ALREADY_EXISTS), EEXIST);
    NATPY_CHECK_EQ(error_of(ERROR_FILE_EXISTS), EEXIST);
    NATPY_CHECK_EQ(error_of(ERROR_NOT_SAME_DEVICE), EXDEV);
    NATPY_CHECK_EQ(error_of(ERROR_BAD_NETPATH), ENOENT);
    NATPY_CHECK_EQ(error_of(ERROR_BAD_NET_NAME), ENOENT);
    NATPY_CHECK_EQ(error_of(ERROR_FILENAME_EXCED_RANGE), ENOENT);
    NATPY_CHECK_EQ(error_of(ERROR_NOT_READY), EACCES);
    NATPY_CHECK_EQ(error_of(ERROR_LOCK_VIOLATION), EACCES);
    NATPY_CHECK_EQ(error_of(ERROR_DIR_NOT_EMPTY), ENOTEMPTY);
    NATPY_CHECK_EQ(error_of(ERROR_DIRECTORY), ENOTDIR);
    NATPY_CHECK_EQ(error_of(ERROR_DISK_FULL), ENOSPC);
    NATPY_CHECK_EQ(error_of(ERROR_NOT_ENOUGH_QUOTA), ENOMEM);
    NATPY_CHECK_EQ(error_of(ERROR_INVALID_PARAMETER), EINVAL);
    NATPY_CHECK_EQ(error_of(ERROR_INVALID_FUNCTION), EINVAL);
    NATPY_CHECK_EQ(error_of(0xFFFFFFFF), EINVAL);
}
#endif

void test_processes([[maybe_unused]] const char* self) {
#if defined(_WIN32)
    std::string command = "\"" + fs::absolute(self).string() + "\" wait";
    STARTUPINFOA startup{};
    startup.cb = sizeof(startup);
    PROCESS_INFORMATION child{};
    NATPY_REQUIRE(::CreateProcessA(nullptr, command.data(), nullptr, nullptr, FALSE, 0, nullptr, nullptr, &startup, &child));
    ::CloseHandle(child.hThread);
    HANDLE const process = child.hProcess;
    const int64_t pid = static_cast<int64_t>(::GetProcessId(process));
    NATPY_CHECK_EQ(os::kill_(pid, 9), 0);
    ::WaitForSingleObject(process, INFINITE);
    DWORD code = 0;
    NATPY_CHECK(::GetExitCodeProcess(process, &code) && code == 9);
    NATPY_CHECK(os::kill_(pid, 9) == -1 && errno == EACCES);  // over, and still known by our handle
    ::CloseHandle(process);
    NATPY_CHECK(os::kill_(0x7ffffffc, 9) == -1 && errno == ESRCH);
#else
    NATPY_CHECK_EQ(os::pclose_(os::popen_("exit 3", "r")), int64_t{3} << 8);
    NATPY_CHECK_EQ(os::pclose_(os::popen_("kill -9 $$", "r")), int64_t{-9 * 256});
    // Somebody else waited for the child.
    const int64_t reaped = os::popen_("exit 0", "r");
    while (::waitpid(-1, nullptr, 0) == -1 && errno == EINTR) {
    }
    NATPY_CHECK(os::pclose_(reaped) == -1 && errno == ECHILD);
#endif
}

void test_environment() {
    NATPY_CHECK(os::environ_block() != nullptr && *os::environ_block() != nullptr);
#if !defined(_WIN32)
#if defined(__APPLE__)
    char**& block = *_NSGetEnviron();
#else
    char**& block = ::environ;
#endif
    char** const saved = std::exchange(block, nullptr);  // as after clearenv()
    NATPY_CHECK(*os::environ_block() == nullptr);
    block = saved;
#endif
}

void test_time_and_locale() {
    const auto format = [](const char* spec) { return rt::time_rt::do_strftime(spec, 2024, 2, 3, 4, 5, 6, 5, 34, 0); };
    NATPY_CHECK_EQ(format("%Y-%m-%d"), std::string("2024-02-03"));
    [[maybe_unused]] const std::string locale = rt::natpy_rt_user_default_locale();
#if defined(_WIN32)
    NATPY_CHECK_EQ(format("%#d|%Ey|%Od|%%"), std::string("3|24|03|%"));
    for (const char* refused : {"%Q", "%", "%#", "%Y %!"}) {
        NATPY_CHECK_EQ(raised<rt::ValueError>([&] { format(refused); }), std::string("Invalid format string"));
    }
    NATPY_CHECK(locale.size() >= 2);
#else
    NATPY_CHECK_EQ(locale, std::string());
#endif
}

std::string quoted(std::string_view text) {
    json::Buffer out;
    out.put_quoted(text, true);
    return out.take();
}
// The value of a string literal's text after its opening quote, or the number of the fault it has.
std::string unquoted(const std::string& text) {
    json::Buffer scratch;
    int64_t pos = 0;
    std::string_view out;
    const json::StringFault fault = json::scan_string(text, pos, out, scratch);
    if (fault != json::StringFault::None) return "fault " + std::to_string(static_cast<int64_t>(fault));
    return std::string(out);
}

void test_json_text() {
    std::array<uint8_t, 256> (*volatile table)() noexcept = &json::plain_table;
    NATPY_CHECK(table() == json::kPlain);

    NATPY_CHECK_EQ(quoted("\xF4\x80\x80\x80"), std::string("\"\\udbc0\\udc00\""));
    NATPY_CHECK_EQ(quoted("\xF5\x80"), std::string("\"\\udcf5\\udc80\""));  // no character starts so
    NATPY_CHECK_EQ(quoted("\xE2\x82"), std::string("\"\\udce2\\udc82\""));  // cut short
    NATPY_CHECK_EQ(quoted("\xE2 \x82"), std::string("\"\\udce2 \\udc82\""));

    const std::string long_text(1000, 'x');
    NATPY_CHECK_EQ(json::first_points(long_text, 300).size(), size_t{300});
    NATPY_CHECK_EQ(json::first_points(long_text, 100).size(), size_t{100});
    NATPY_CHECK_EQ(json::first_points("a\xC3\xA9z", 2), std::string_view("a\xC3\xA9"));

    NATPY_CHECK_EQ(unquoted("\\u00E9\\u00e9\""), std::string("\xC3\xA9\xC3\xA9"));
    NATPY_CHECK_EQ(unquoted("\\u00G9\""), std::string("fault 4"));
    NATPY_CHECK_EQ(unquoted("\\u00 9\""), std::string("fault 4"));
    NATPY_CHECK_EQ(unquoted("\\u00`9\""), std::string("fault 4"));
    NATPY_CHECK_EQ(unquoted("\\ud83d\\ude00\""), std::string("\xF0\x9F\x98\x80"));
    // A high surrogate alone: at the end, before other text, before another escape and before no low one.
    const std::string alone = "\xED\xA0\xBD";
    NATPY_CHECK_EQ(unquoted("\\ud83d\""), alone);
    NATPY_CHECK_EQ(unquoted("\\ud83d-------\""), alone + "-------");
    NATPY_CHECK_EQ(unquoted("\\ud83d\\n------\""), alone + "\n------");
    NATPY_CHECK_EQ(unquoted("\\ud83d\\u0041\""), alone + "A");
    NATPY_CHECK_EQ(unquoted("\\ud83d\\uffff\""), alone + "\xEF\xBF\xBF");
    NATPY_CHECK_EQ(unquoted("\\ud83d\\uzzzz\""), std::string("fault 4"));
}

void test_json_numbers() {
    const auto real = [](const std::string& text) { return json::scan_number(text, 0).real(text, 0); };
    NATPY_CHECK_EQ(real("-1.5,"), -1.5);
    NATPY_CHECK_EQ(real("0.1234567890123456789]"), 0.1234567890123456789);
    // Also where the C library writes the decimal point as a comma.
    const std::string before = std::setlocale(LC_NUMERIC, nullptr);
    for (const char* name : {"de_DE.UTF-8", "de_DE", "de-DE"}) {
        if (std::setlocale(LC_NUMERIC, name) != nullptr) break;
    }
    NATPY_CHECK_EQ(real("0.1234567890123456789]"), 0.1234567890123456789);
    NATPY_CHECK_EQ(rt::natpy_parse_float("0.5"), 0.5);
    NATPY_CHECK_EQ(raised<rt::ValueError>([] { rt::natpy_parse_float("0,5"); }),
                   std::string("could not convert string to float: '0,5'"));
    std::setlocale(LC_NUMERIC, before.c_str());
}

std::vector<std::string> split(std::string_view text, int mode) {
    std::vector<std::string> pieces;
    std::vector<int64_t> lengths;
    rt::natpy_rt_split_lines(text, mode, pieces, lengths);
    return pieces;
}

void test_line_ends() {
    using Lines = std::vector<std::string>;
    NATPY_CHECK(split("a\r\nb\r", 3) == (Lines{"a\r\n", "b\r"}));
    NATPY_CHECK(split("a\r\nb\rc\r", 4) == (Lines{"a\n", "b\n", "c\n"}));
    const auto at = [](std::string_view s) { return rt::text::line_break_at(s, 0); };
    NATPY_CHECK(at("\t") == 0 && at("\n") == 1 && at("\f") == 1 && at("\x0E") == 0 && at("\x1C") == 1 && at("\x1E") == 1);
    NATPY_CHECK(at("\r") == 1 && at("\r\n") == 2 && at("\r.") == 1 && at("x") == 0);
    NATPY_CHECK(at("\xC2\x85") == 2 && at("\xC2\xA0") == 0);
    NATPY_CHECK(at("\xE2\x80\xA8") == 3 && at("\xE2\x80\xA9") == 3 && at("\xE2\x80\xAA") == 0 && at("\xF0\x9F\x98\x80") == 0);
}

void test_string_storage_hash() {
    // The eight bytes whose hash comes out as 0, which means "not computed yet".
    const uint64_t word = 0x9e3779b97f4a7c15ULL ^ (uint64_t{8} * 0xff51afd7ed558ccdULL);
    std::string bytes(8, '\0');
    std::memcpy(bytes.data(), &word, 8);
    NATPY_CHECK_EQ(rt::natpy_hash_bytes(bytes.data(), bytes.size()), size_t{0});
    const rt::StringStorage storage(bytes);
    NATPY_CHECK(storage.hash() == 1 && storage.hash() == 1);
}

}  // namespace runtime_native_test

int main(int argc, char** argv) {
    using namespace runtime_native_test;
#if defined(_WIN32)
    if (argc > 1) ::Sleep(INFINITE);  // the child test_processes ends
    test_win32_errors();
#else
    (void)argc;
#endif
    const fs::path root = fs::temp_directory_path() / ("natpy-runtime-native-" + std::to_string(os::getpid_()));
    fs::create_directories(root);
    test_files(root);
    test_directories(root);
    fs::remove_all(root);
    test_pipes();
    test_processes(argv[0]);
    test_environment();
    test_time_and_locale();
    test_json_text();
    test_json_numbers();
    test_line_ends();
    test_string_storage_hash();
    return natpy::test::finish("runtime_native_test");
}
