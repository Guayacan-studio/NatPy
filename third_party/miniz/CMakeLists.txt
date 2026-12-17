# Vendored miniz (see README.md) -- compiled once into a small static
# library linked wherever the `zlib` stdlib module's C++ glue
# (runtime/include/natpy_rt/zlib.h) is used. miniz.c is C, not C++; the
# top-level CMakeLists.txt already enables the C language
# (`project(NatPy LANGUAGES C CXX)`), so an ordinary C static library
# target is all this needs -- no custom-command amalgamation step, unlike
# natpy_cpython_ast's C-file subset (that one hand-curates a subset of a
# much larger tree; miniz is already a single self-contained TU).
add_library(natpy_miniz STATIC miniz.c)
target_include_directories(natpy_miniz PUBLIC ${CMAKE_CURRENT_SOURCE_DIR})
set_target_properties(natpy_miniz PROPERTIES
    C_STANDARD 99
    C_STANDARD_REQUIRED ON
    POSITION_INDEPENDENT_CODE ON
)
if(NOT MSVC)
    # Vendored third-party source: don't hold it to this project's own
    # warning level.
    target_compile_options(natpy_miniz PRIVATE -w)
endif()
