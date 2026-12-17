// The loading host of test_shared_host_e2e.py, which never links the library: a worker thread loads it and starts
// it without an argv (sys.argv is then the process's own arguments), then exits; eight threads start it at once; the
// main thread runs its program body, whose collector work outlives the loading thread, and ends every start
// (shared-libraries.md §3d).
#include <cstdio>
#include <string>
#include <thread>
#include <vector>

#if defined(_WIN32)
#include <windows.h>
#else
#include <dlfcn.h>
#endif

namespace {

using EntryFn = int (*)(int, char**);
using ShutdownFn = int (*)();

void* load(const std::string& path) {
#if defined(_WIN32)
    return reinterpret_cast<void*>(LoadLibraryA(path.c_str()));
#else
    // ELF hosts load NatPy libraries globally, so typeinfo merges across images (shared-libraries.md I3).
    return dlopen(path.c_str(), RTLD_NOW | RTLD_GLOBAL);
#endif
}

void* symbol(void* library, const char* name) {
#if defined(_WIN32)
    return reinterpret_cast<void*>(GetProcAddress(static_cast<HMODULE>(library), name));
#else
    return dlsym(library, name);
#endif
}

}  // namespace

int main(int argc, char** argv) {
    if (argc != 2) {
        std::fprintf(stderr, "usage: host_dl <library>\n");
        return 2;
    }
    const std::string path = argv[1];
    void* library = nullptr;
    int loaded = -1;
    std::thread loader([&] {
        library = load(path);
        if (library != nullptr) loaded = reinterpret_cast<EntryFn>(symbol(library, "natpy_hostlib_init"))(0, nullptr);
    });
    loader.join();
    if (library == nullptr) {
        std::fprintf(stderr, "cannot load %s\n", path.c_str());
        return 1;
    }
    auto init = reinterpret_cast<EntryFn>(symbol(library, "natpy_hostlib_init"));
    auto shutdown = reinterpret_cast<ShutdownFn>(symbol(library, "natpy_hostlib_shutdown"));
    auto run = reinterpret_cast<EntryFn>(symbol(library, "natpy_hostlib_main"));
    if (init == nullptr || shutdown == nullptr || run == nullptr) {
        std::fprintf(stderr, "missing entry points\n");
        return 1;
    }

    std::vector<int> results(8, -1);
    std::vector<std::thread> starters;
    for (std::size_t i = 0; i < results.size(); ++i) starters.emplace_back([&, i] { results[i] = init(0, nullptr); });
    for (std::thread& starter : starters) starter.join();
    int failed = 0;
    for (int result : results) failed += result != 0;
    std::printf("loaded %d concurrent failures %d\n", loaded, failed);
    std::fflush(stdout);

    std::printf("run %d\n", run(argc, argv));
    std::fflush(stdout);
    for (std::size_t i = 0; i <= results.size(); ++i) shutdown();
    std::printf("done\n");
    return 0;
}
