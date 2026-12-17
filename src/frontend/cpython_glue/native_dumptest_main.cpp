// native_dumptest_main.cpp -- smoke/differential entry point for the native
// AST dump.
//
// Reads one source file path from argv[1] and prints the output of
// natpy::frontend::dump_ast_json_native to stdout. Used to differential-test
// the native walker against tools/natpy_ast_dump.py across the fixture
// battery.
#include <cstdio>
#include <string>

#include "frontend/parser_native.h"

int main(int argc, char** argv) {
    if (argc != 2) {
        std::fprintf(stderr, "usage: natpy_ast_native_dumptest <path-to-.py-file>\n");
        return 2;
    }
    std::string out = natpy::frontend::dump_ast_json_native(argv[1], false);
    std::fputs(out.c_str(), stdout);
    return 0;
}
