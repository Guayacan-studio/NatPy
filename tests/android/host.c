/* Loads the library built from smoke.py the way an app's runtime does: by name, in its own namespace (RTLD_LOCAL). */
#include <dlfcn.h>
#include <stdio.h>

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    void* library = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (library == NULL) {
        fprintf(stderr, "dlopen: %s\n", dlerror());
        return 2;
    }
    int (*run)(int, char**) = (int (*)(int, char**))dlsym(library, "natpy_smoke_main");
    if (run == NULL || dlsym(library, "natpy_smoke_init") == NULL) return 3;
    if (dlsym(library, "__cxa_throw") != NULL && dlsym(library, "__cxa_throw") != dlsym(RTLD_DEFAULT, "__cxa_throw")) {
        fputs("the library exports its C++ library\n", stderr);
        return 4;
    }
    return run(argc, argv);
}
