/*
 * linktest.c -- link-proving smoke test for the natpy_cpython_ast static lib.
 *
 * This is NOT part of the natpy compiler. It exists only to prove that the
 * hand-curated subset of CPython parser/AST C files under natpy_cpython_ast
 * build into an archive that can be linked into a real executable and run.
 *
 * We bootstrap just enough of CPython (allocator + interpreter state) to
 * allocate a PyArena and parse a source string into CPython's C AST (mod_ty),
 * then walk the Module stmts slice. Returns 0 on success, non-zero otherwise.
 */
#include <stdio.h>
#include "Python.h"
#include "pycore_parser.h"

/* Defined in cpython_glue/stubs.c */
extern int natpy_cpython_bootstrap(void);

int
main(void)
{
    /*
     * Lean bootstrap: runtime allocator + interned global strings + main
     * interpreter + current thread state. A full Py_InitializeEx() is not
     * needed (and would pull frozen importlib/_io/signal, none of which the
     * parser touches).
     */
    int boot = natpy_cpython_bootstrap();
    if (boot < 0) {
        fprintf(stderr, "linktest: natpy_cpython_bootstrap failed (code %d)\n", boot);
        return 2;
    }

    PyArena *arena = _PyArena_New();
    if (arena == NULL) {
        fprintf(stderr, "linktest: _PyArena_New failed\n");
        return 3;
    }

    PyCompilerFlags flags = _PyCompilerFlags_INIT;
    PyObject *filename = PyUnicode_FromString("linktest.py");
    if (filename == NULL) {
        fprintf(stderr, "linktest: PyUnicode_FromString failed\n");
        _PyArena_Free(arena);
        return 6;
    }
    mod_ty mod = _PyParser_ASTFromString("x = 1\n", filename, Py_file_input,
                                         &flags, arena);
    Py_DECREF(filename);
    if (mod == NULL) {
        if (PyErr_Occurred()) {
            PyErr_Print();
        }
        fprintf(stderr, "linktest: parse failed\n");
        _PyArena_Free(arena);
        return 4;
    }

    long n = (mod->kind == Module_kind) ? (long)asdl_seq_LEN(mod->v.Module.body) : -1;
    fprintf(stdout, "linktest: parsed Module with %ld stmt(s) OK\n", n);

    _PyArena_Free(arena);
    return 0;
}
