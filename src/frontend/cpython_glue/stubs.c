/*
 * stubs.c -- minimal glue definitions for CPython symbols that the curated
 * natpy_cpython_ast core references but that are intentionally NOT compiled.
 *
 * Objects/interpolationobject.c (the t-string `Interpolation` type) is
 * dropped from the curated set because its clinic block has a header-ordering
 * quirk (`_Py_STR(empty)` without a prior declaration) that does not reduce
 * for the parser. The parser never creates t-string Interpolation objects, so
 * these stubs are only ever reached if some other code path builds one at
 * runtime (which the natpy bridge does not). Kept minimal and link-correct.
 */
#include "Python.h"
#include "pycore_ceval.h"         // _PyEval_InitGIL()
#include "pycore_codecs.h"        // struct codecs_state, _PyCodec_Fini()
#include "pycore_context.h"       // _PyContext_Init()
#include "pycore_crossinterp.h"   // _PyXI_InitTypes()
#include "pycore_dtoa.h"          // _PyDtoa_Init()
#include "pycore_exceptions.h"    // _PyExc_InitTypes()
#include "pycore_floatobject.h"   // _PyFloat_InitTypes()
#include "pycore_import.h"        // struct _module_alias
#include "pycore_initconfig.h"    // _PyStatus_OK()
#include "pycore_interpolation.h"
#include "pycore_long.h"          // _PyLong_InitTypes()
#include "pycore_object.h"        // _PyObject_InitState()
#include "pycore_obmalloc.h"      // _PyMem_init_obmalloc()
#include "pycore_pyerrors.h"      // _PyErr_InitTypes()
#include "pycore_pylifecycle.h"
#include "pycore_pymem.h"         // _PyMem_SetupAllocators()
#include "pycore_pystate.h"       // _PyInterpreterState_Enable()
#include "pycore_pythread.h"      // struct _pythread_runtime_state
#include "pycore_qsbr.h"          // struct _qsbr_thread_state
#include "pycore_runtime.h"       // _PyRuntime, _PyRuntime_Initialize()
#include "pycore_tracemalloc.h"   // _PyTraceMalloc_Init()
#include "pycore_typeobject.h"    // _PyTypes_InitTypes()
#include "pycore_unicodeobject.h" // _PyUnicode_InitTypes()
#include "pycore_warnings.h"      // struct _warnings_runtime_state

/*
 * Interpreter bootstrap used by the linktest and by the native AST bridge.
 *
 * This used to hand-inline only the narrow subset of CPython's real init
 * sequence the parser itself touches (allocator, interned strings, static
 * types), skipping sys/builtins module creation, GC, warnings, and atexit
 * entirely. That diverged from what Py_NewInterpreterFromConfig() (used to
 * give each worker thread its own subinterpreter for parallel native
 * parsing, see docs/04-compiler-internals/pipeline.md) requires: a
 * subinterpreter's own creation path always runs the *real*,
 * full pycore_interp_init() -- including _PySys_Create()/pycore_init_
 * builtins(), which register additional static types via
 * _PyStaticType_InitBuiltin(). For a non-main interpreter that call asserts
 * the type was *already* flagged by the main interpreter's own init
 * (typeobject.c's init_static_type(): `initial = _Py_IsMainInterpreter(interp)`).
 * The old hand-rolled bootstrap never touched those sys/builtins-space
 * types for the main interpreter either, so that assertion failed the first
 * time a subinterpreter tried to register them (confirmed by running the
 * natpy_subinterp_spike target under the actual crash).
 *
 * Fix: bootstrap the main interpreter through the real, public
 * Py_InitializeFromConfig() instead of reimplementing pieces of it. Passing
 * `_install_importlib = 0` selects CPython's own supported "no import
 * system" embedding mode (Python/pylifecycle.c's init_interp_main(): "Special
 * mode for freeze_importlib: run with no import system... anything which
 * needs support from extension modules or pure Python code in the standard
 * library won't work") -- exactly consistent with this bridge's stubbed
 * frozen-import tables (see the stubs below) -- while still running the
 * *unconditional* part of pycore_interp_init() (types, GC, sys, builtins)
 * that a later Py_NewInterpreterFromConfig() subinterpreter call depends on
 * having already run once for main.
 */
static int g_natpy_booted = 0;

int
natpy_cpython_bootstrap(void)
{
    if (g_natpy_booted) {
        return 0;
    }

    PyConfig config;
    PyConfig_InitIsolatedConfig(&config);
    config.parse_argv = 0;
    config.site_import = 0;
    config.install_signal_handlers = 0;
    config.write_bytecode = 0;
    config.pathconfig_warnings = 0;
    config.configure_c_stdio = 0;
    config._install_importlib = 0;

    PyStatus status = Py_InitializeFromConfig(&config);
    PyConfig_Clear(&config);
    if (PyStatus_Exception(status)) {
        return -1;
    }

    g_natpy_booted = 1;
    return 0;
}

/*
 * Codec state of the calling thread's interpreter. CPython creates it in
 * _PyCodec_InitRegistry(), which interpreter creation reaches only with an
 * import system -- init_interp_main() returns before
 * _PyUnicode_InitEncodings() when _install_importlib is 0, for the main
 * interpreter and for every subinterpreter, which copies its config -- and
 * which ends by importing the `encodings` package. Without that state every
 * codec error dereferences a NULL registry instead of raising: a file name
 * that is not valid UTF-8, a truncated \x escape in a str literal, a source
 * encoding declaration that needs a codec lookup.
 *
 * Installed here: the built-in error handlers CPython exports, and a single
 * codec search function that knows no codec. A declared source encoding still
 * decodes when PyUnicode_Decode() implements it without a lookup (UTF-8,
 * Latin-1, ASCII, UTF-16, UTF-32); any other one becomes a SyntaxError
 * carrying the search function's message. Idempotent; called by the thread
 * that owns the interpreter.
 */
static PyObject *
natpy_strict_errors(PyObject *Py_UNUSED(self), PyObject *exc)
{
    return PyCodec_StrictErrors(exc);
}

static PyObject *
natpy_ignore_errors(PyObject *Py_UNUSED(self), PyObject *exc)
{
    return PyCodec_IgnoreErrors(exc);
}

static PyObject *
natpy_replace_errors(PyObject *Py_UNUSED(self), PyObject *exc)
{
    return PyCodec_ReplaceErrors(exc);
}

static PyObject *
natpy_xmlcharrefreplace_errors(PyObject *Py_UNUSED(self), PyObject *exc)
{
    return PyCodec_XMLCharRefReplaceErrors(exc);
}

static PyObject *
natpy_backslashreplace_errors(PyObject *Py_UNUSED(self), PyObject *exc)
{
    return PyCodec_BackslashReplaceErrors(exc);
}

static PyObject *
natpy_namereplace_errors(PyObject *Py_UNUSED(self), PyObject *exc)
{
    return PyCodec_NameReplaceErrors(exc);
}

static PyObject *
natpy_search_no_codec(PyObject *Py_UNUSED(self), PyObject *encoding)
{
    PyErr_Format(PyExc_LookupError,
                 "unknown encoding: %S (natpy's parser decodes source only "
                 "as UTF-8, Latin-1 or ASCII)",
                 encoding);
    return NULL;
}

/*
 * The parser issues a SyntaxWarning for source CPython accepts (`"\d"`, `1if x`), and with no `warnings` filters it
 * raises SystemError instead. This installs the filter `ignore`: a warning is advice to CPython's users, and the
 * source means the same with or without it.
 */
static int
natpy_ignore_warnings(PyInterpreterState *interp)
{
    PyObject *filters = Py_BuildValue("[(sOOOi)]", "ignore", Py_None, PyExc_Warning, Py_None, 0);
    if (filters == NULL) {
        return -1;
    }
    Py_XSETREF(interp->warnings.filters, filters);
    return 0;
}

static struct {
    const char *name;
    PyMethodDef def;
} natpy_error_handlers[] = {
    {"strict", {"strict_errors", natpy_strict_errors, METH_O, NULL}},
    {"ignore", {"ignore_errors", natpy_ignore_errors, METH_O, NULL}},
    {"replace", {"replace_errors", natpy_replace_errors, METH_O, NULL}},
    {"xmlcharrefreplace",
     {"xmlcharrefreplace_errors", natpy_xmlcharrefreplace_errors, METH_O, NULL}},
    {"backslashreplace",
     {"backslashreplace_errors", natpy_backslashreplace_errors, METH_O, NULL}},
    {"namereplace", {"namereplace_errors", natpy_namereplace_errors, METH_O, NULL}},
};

static PyMethodDef natpy_codec_search = {
    "natpy_search_no_codec", natpy_search_no_codec, METH_O, NULL};

int
natpy_cpython_init_interpreter(void)
{
    PyInterpreterState *interp = _PyInterpreterState_GET();
    struct codecs_state *codecs = &interp->codecs;
    if (codecs->initialized) {
        return 0;
    }

    if (natpy_ignore_warnings(interp) < 0) {
        return -1;
    }
    codecs->search_path = PyList_New(0);
    codecs->search_cache = PyDict_New();
    codecs->error_registry = PyDict_New();
    if (codecs->search_path == NULL || codecs->search_cache == NULL ||
        codecs->error_registry == NULL) {
        goto error;
    }
    for (size_t i = 0; i < Py_ARRAY_LENGTH(natpy_error_handlers); ++i) {
        PyObject *handler = PyCFunction_NewEx(&natpy_error_handlers[i].def, NULL, NULL);
        if (handler == NULL) {
            goto error;
        }
        int failed = PyDict_SetItemString(codecs->error_registry,
                                          natpy_error_handlers[i].name, handler);
        Py_DECREF(handler);
        if (failed < 0) {
            goto error;
        }
    }
    PyObject *search = PyCFunction_NewEx(&natpy_codec_search, NULL, NULL);
    if (search == NULL) {
        goto error;
    }
    int failed = PyList_Append(codecs->search_path, search);
    Py_DECREF(search);
    if (failed < 0) {
        goto error;
    }

    codecs->initialized = 1;
    return 0;

error:
    _PyCodec_Fini(interp);
    return -1;
}

/*
 * The remaining stubs satisfy link-level references from the compiled core to
 * subsystems that were intentionally left out of the curated set (frozen-module
 * tables, dynamic-extension inittab, signal/faulthandler/atexit, datetime
 * type init, perf trampoline, qsbr, remote debugging, FSPath). None are
 * reached by the native parser, so they are kept minimal and link-correct.
 */

/* Dynamic-extension inittab + frozen-module tables. Builtins and sys are
 * created directly by init in 3.14 (not via inittab), so an empty table is
 * acceptable for the parse-only bridge. */
struct _inittab _PyImport_Inittab[] = { {NULL, NULL} };

static const struct _frozen natpy_frozen_none[] = { {NULL, NULL, 0, 0} };
const struct _frozen *PyImport_FrozenModules = natpy_frozen_none;
const struct _frozen *_PyImport_FrozenBootstrap = natpy_frozen_none;
const struct _frozen *_PyImport_FrozenStdlib = natpy_frozen_none;
const struct _frozen *_PyImport_FrozenTest = natpy_frozen_none;
const struct _module_alias *_PyImport_FrozenAliases = NULL;

PyStatus
_PyDateTime_InitTypes(PyInterpreterState *interp)
{
    (void)interp;
    return _PyStatus_OK();
}

int
_PySignal_Init(int install_signal_handlers)
{
    /* The natpy bridge never installs signal handlers. */
    (void)install_signal_handlers;
    return 0;
}

void
_PySignal_Fini(void)
{
}

PyStatus
_PyFaulthandler_Init(int enable)
{
    (void)enable;
    return _PyStatus_OK();
}

void
_PyFaulthandler_Fini(void)
{
}

PyStatus
_PyAtExit_Init(PyInterpreterState *interp)
{
    (void)interp;
    return _PyStatus_OK();
}

void
_PyAtExit_Fini(PyInterpreterState *interp)
{
    (void)interp;
}

void
_PyAtExit_Call(PyInterpreterState *interp)
{
    (void)interp;
}

void
_PyThread_AfterFork(struct _pythread_runtime_state *state)
{
    (void)state;
}

int
PyErr_CheckSignals(void)
{
    return 0;
}

int
_PyErr_CheckSignalsTstate(PyThreadState *tstate)
{
    (void)tstate;
    return 0;
}

int
_PyOS_InterruptOccurred(PyThreadState *tstate)
{
    (void)tstate;
    return 0;
}

void
_Py_qsbr_fini(PyInterpreterState *interp)
{
    (void)interp;
}

bool
_Py_qsbr_poll(struct _qsbr_thread_state *qsbr, uint64_t goal)
{
    (void)qsbr;
    (void)goal;
    return true;
}

PyObject *
PyOS_FSPath(PyObject *path)
{
    (void)path;
    PyErr_SetString(PyExc_TypeError, "os.fspath is not supported by NatPy");
    return NULL;
}

const char *
Py_GetBuildInfo(void)
{
    return "natpy-cpython-ast 3.14.6";
}

const char *
_Py_gitidentifier(void)
{
    return "3.14.6";
}

const char *
_Py_gitversion(void)
{
    return "3.14.6";
}

int
_PyPerfTrampoline_Init(int activate)
{
    (void)activate;
    return 1;
}

int
_PyPerfTrampoline_Fini(void)
{
    return 0;
}

int
_PySysRemoteDebug_SendExec(int pid, int tid, const char *debugger_script_path)
{
    (void)pid; (void)tid; (void)debugger_script_path;
    return 0;
}

void
_PyGC_ClearAllFreeLists(PyInterpreterState *interp)
{
    (void)interp;
}


/* object.c's static type table references &_PyInterpolation_Type outright; it
   must be a real, aligned PyTypeObject symbol. A zeroed shell is enough for
   linking -- it is never queried by the parse path. */
PyTypeObject _PyInterpolation_Type = {
    PyVarObject_HEAD_INIT(NULL, 0)
    "Interpolation",
};

PyStatus
_PyInterpolation_InitTypes(PyInterpreterState *interp)
{
    (void)interp;
    return _PyStatus_OK();
}

PyObject *
_PyInterpolation_Build(PyObject *value, PyObject *str,
                       int conversion, PyObject *format_spec)
{
    (void)value; (void)str; (void)conversion; (void)format_spec;
    PyErr_SetString(PyExc_NotImplementedError,
                    "t-string Interpolation is not supported by NatPy");
    return NULL;
}

PyObject *
_PyInterpolation_GetValueRef(PyObject *interpolation)
{
    (void)interpolation;
    PyErr_SetString(PyExc_NotImplementedError,
                    "t-string Interpolation is not supported by NatPy");
    return NULL;
}

/* Modules/getpath.c is dropped from the curated set: it is deeply tied to the
   frozen-modules import machinery (it runs a frozen getpath.py module), which
   NatPy never uses. initconfig.c calls _PyConfig_InitPathConfig(); provide a
   minimal path-config that establishes a sane program name but does no real
   filesystem walk. Sufficient for parsing (path config is only consumed when
   the interpreter imports, which the natpy bridge does not do). */
PyStatus
_PyConfig_InitPathConfig(PyConfig *config, int compute_path_config)
{
    (void)compute_path_config;
    config->pathconfig_warnings = 0;
    return _PyStatus_OK();
}

#ifdef MS_WINDOWS
#ifndef WIN32_LEAN_AND_MEAN
#  define WIN32_LEAN_AND_MEAN
#endif
#include <windows.h>

/* Modules/posixmodule.c (the `os` module) is dropped from the curated set,
 * but Python/fileutils.c's _Py_abspath() calls this Windows-only helper
 * directly (outside any `os` module machinery). Same GetFullPathNameW-based
 * implementation as upstream's _PyOS_getfullpathname. */
int
_PyOS_getfullpathname(const wchar_t *path, wchar_t **abspath_p)
{
    wchar_t woutbuf[MAX_PATH], *woutbufp = woutbuf;
    DWORD result;

    result = GetFullPathNameW(path, Py_ARRAY_LENGTH(woutbuf), woutbuf, NULL);
    if (!result) {
        return -1;
    }

    if (result >= Py_ARRAY_LENGTH(woutbuf)) {
        if ((size_t)result <= (size_t)PY_SSIZE_T_MAX / sizeof(wchar_t)) {
            woutbufp = PyMem_RawMalloc((size_t)result * sizeof(wchar_t));
        }
        else {
            woutbufp = NULL;
        }
        if (!woutbufp) {
            *abspath_p = NULL;
            return 0;
        }

        result = GetFullPathNameW(path, result, woutbufp, NULL);
        if (!result) {
            PyMem_RawFree(woutbufp);
            return -1;
        }
    }

    if (woutbufp != woutbuf) {
        *abspath_p = woutbufp;
        return 0;
    }

    *abspath_p = _PyMem_RawWcsdup(woutbufp);
    return 0;
}

/* Modules/signalmodule.c (the `_signal` module) is dropped from the curated
 * set, but Python/parking_lot.c and Parser/myreadline.c call this directly
 * to wait on the Ctrl-C event alongside their real wait handle. Upstream's
 * real event is created by _signal module init and set by its SIGINT
 * handler; the natpy bridge never installs Windows console handlers (see
 * _PySignal_Init above), so there is no event to wait on. NULL is a safe
 * return: parking_lot.c null-checks it before use, and myreadline.c's
 * WaitForSingleObjectEx(NULL, ...) returns WAIT_FAILED rather than
 * misbehaving, which its callers already handle as "not interrupted". */
void *
_PyOS_SigintEvent(void)
{
    return NULL;
}
#endif

#if defined(__EMSCRIPTEN__)
/* Python/emscripten_signal.c polls the page for Ctrl+C; natpy only parses, so nothing is ever pending. */
int Py_EMSCRIPTEN_SIGNAL_HANDLING = 0;
int _Py_emscripten_signal_clock = 0;
void _Py_CheckEmscriptenSignals(void) {}
void _Py_CheckEmscriptenSignalsPeriodically(void) {}
#endif
