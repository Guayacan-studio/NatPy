// Unit tests of the runtime's process-wide services (runtime/include/natpy_rt/process.h): the intern registry (one
// `make` per key, free to wait for another thread interning another key) and natpy_process_static behind
// shared-libraries.md I2, the import lock, and the reference-counted process lifecycle of I6. Built once per memory backend, with tests/unit/rt_state_tu.cpp as the state's owner.
#include <mutex>
#include <string>
#include <thread>

#include "natpy_rt/atexit_native.h"
#include "natpy_rt/natpy.h"
#include "natpy_rt/sys_native.h"
#include "test_check.h"

// A tag's registry key is its own `natpy_registry_key()` (process.h).
namespace runtime_process_test {
struct TagA {
    static constexpr uint64_t natpy_registry_key() { return NatPy::rt::natpy_type_hash("runtime_process_test.TagA"); }
};
struct TagB {
    static constexpr uint64_t natpy_registry_key() { return NatPy::rt::natpy_type_hash("runtime_process_test.TagB"); }
};
}  // namespace runtime_process_test

namespace {

using runtime_process_test::TagA;
using runtime_process_test::TagB;

int makes = 0;

void* make_counted() {
    ++makes;
    return new int(42);
}

void test_intern_makes_once_per_key() {
    void* first = NatPy::rt::natpy_rt_intern(NatPy::rt::natpy_type_hash("runtime_process_test.key"), &make_counted);
    void* second = NatPy::rt::natpy_rt_intern(NatPy::rt::natpy_type_hash("runtime_process_test.key"), &make_counted);
    NATPY_CHECK(first == second);
    NATPY_CHECK_EQ(makes, 1);
    NATPY_CHECK_EQ(*static_cast<int*>(first), 42);
    void* other = NatPy::rt::natpy_rt_intern(NatPy::rt::natpy_type_hash("runtime_process_test.other"), &make_counted);
    NATPY_CHECK(other != first);
    NATPY_CHECK_EQ(makes, 2);
}

// A `make` runs user code, which may wait for another thread that interns a different key.
void test_make_may_wait_for_another_key() {
    void* outer = NatPy::rt::natpy_rt_intern(NatPy::rt::natpy_type_hash("runtime_process_test.outer"), []() -> void* {
        void* inner = nullptr;
        std::thread([&inner] {
            inner = NatPy::rt::natpy_rt_intern(NatPy::rt::natpy_type_hash("runtime_process_test.inner"), []() -> void* { return new int(2); });
        }).join();
        return inner;
    });
    NATPY_CHECK(outer != nullptr);
    NATPY_CHECK(outer == NatPy::rt::natpy_rt_intern(NatPy::rt::natpy_type_hash("runtime_process_test.inner"), &make_counted));
}

void test_process_static_is_one_object_per_tag() {
    int& a = NatPy::rt::natpy_process_static<TagA, int>([] { return 7; });
    int& again = NatPy::rt::natpy_process_static<TagA, int>([] { return 8; });
    int& b = NatPy::rt::natpy_process_static<TagB, int>();
    NATPY_CHECK(&a == &again);
    NATPY_CHECK_EQ(a, 7);
    NATPY_CHECK(&a != &b);
    NATPY_CHECK_EQ(b, 0);
    // Reached through the registry by key, as another image would.
    void* registered = NatPy::rt::natpy_rt_intern(NatPy::rt::natpy_registry_key<TagA>(), &make_counted);
    NATPY_CHECK(registered == &a);
}

void test_import_lock_is_recursive_and_exclusive() {
    std::lock_guard<std::recursive_mutex> outer(NatPy::rt::natpy_rt_import_lock());
    NATPY_CHECK(NatPy::rt::natpy_rt_import_lock().try_lock());
    NatPy::rt::natpy_rt_import_lock().unlock();
    bool other_thread_got_it = true;
    std::thread([&] {
        other_thread_got_it = NatPy::rt::natpy_rt_import_lock().try_lock();
        if (other_thread_got_it) NatPy::rt::natpy_rt_import_lock().unlock();
    }).join();
    NATPY_CHECK(!other_thread_got_it);
}

// Last: the final shutdown stops the collector.
void test_only_the_last_shutdown_ends_the_process() {
    char arg0[] = "first";
    char* argv[] = {arg0, nullptr};
    char other0[] = "second";
    char* other_argv[] = {other0, nullptr};
    NatPy::rt::natpy_rt_process_init(1, argv);
    NatPy::rt::natpy_rt_process_init(1, other_argv);
    NATPY_CHECK_EQ(NatPy::rt::natpy_rt_argv_count(), int64_t{1});
    NATPY_CHECK_EQ(std::string(NatPy::rt::natpy_rt_argv_at(0)), std::string("first"));

    int ran = 0;
    NatPy::rt::atexit_rt::add([&ran] { ++ran; });
    NatPy::rt::natpy_rt_process_shutdown();
    NATPY_CHECK_EQ(ran, 0);
    NatPy::rt::natpy_rt_process_shutdown();
    NATPY_CHECK_EQ(ran, 1);
    // Unmatched by an init: a no-op.
    NatPy::rt::natpy_rt_process_shutdown();
    NATPY_CHECK_EQ(ran, 1);
}

}  // namespace

int main() {
    test_intern_makes_once_per_key();
    test_make_may_wait_for_another_key();
    test_process_static_is_one_object_per_tag();
    test_import_lock_is_recursive_and_exclusive();
    test_only_the_last_shutdown_ends_the_process();
    return natpy::test::finish("runtime_process_test");
}
