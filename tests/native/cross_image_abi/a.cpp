#define PROBE_BUILDING_a
#include "a.h"

#include <filesystem>
#include <format>
#include <functional>
#include <locale>
#include <new>
#include <optional>
#include <stdexcept>
#include <system_error>
#include <typeinfo>
#include <variant>
#include <vector>

namespace probe::a {

void A::key_function() {}

void AError::key_function() {}

alignas(std::string) static unsigned char greeting_storage[sizeof(std::string)];
std::string& greeting = *reinterpret_cast<std::string*>(greeting_storage);

void init_module() { new (greeting_storage) std::string("hello"); }

object* make_a() { return new A(); }

object* make_leaf() { return new Leaf(); }

object* make_box_int(int value) {
    auto* box = new Box<int>();
    box->value = value;
    return box;
}

uint64_t type_id_of(const object* o) { return o->type_id(); }

void throw_value_error(const char* message) { raise(new ValueError(message)); }

void throw_a_error(const char* message) { raise(new AError(message)); }

void throw_box_error(int payload) {
    auto* error = new BoxError<int>("box");
    error->payload = payload;
    raise(error);
}

void throw_std_out_of_range() { (void)std::string().at(5); }

void throw_std_invalid_argument() { (void)std::stoi(greeting + "?"); }

void throw_std_bad_alloc() {
    volatile std::size_t size = std::size_t(1) << 62;
    void* volatile p = ::operator new(size);
    ::operator delete(p);
}

void throw_std_length_error() {
    std::vector<int> v;
    volatile std::size_t size = v.max_size() + 1;
    v.reserve(size);
}

namespace {
struct Tagged {
    virtual ~Tagged() = default;
    int tag = 7;
};
struct NativeError : Tagged, virtual std::runtime_error {
    explicit NativeError(const char* message) : std::runtime_error(message) {}
};
}  // namespace

void throw_native_error(const char* message) { throw NativeError(message); }

void throw_int() { throw 42; }

void throw_filesystem_error() { (void)std::filesystem::file_size(std::filesystem::path("/nonexistent-natpy-probe/f")); }

void throw_system_error(int errc) { throw std::system_error(std::make_error_code(static_cast<std::errc>(errc))); }

void throw_bad_optional_access() { (void)std::optional<int>().value(); }

void throw_overflow_error() { throw std::overflow_error("over"); }

void throw_underflow_error() { throw std::underflow_error("under"); }

void throw_domain_error() { throw std::domain_error("domain"); }

void throw_range_error() { throw std::range_error("range"); }

void throw_format_error() {
    const std::string spec = greeting.empty() ? "{}" : "{";
    (void)std::vformat(spec, std::make_format_args());
}

void throw_bad_function_call() { std::function<void()>()(); }

namespace {
struct MissingFacet : std::locale::facet {
    static std::locale::id id;
};
std::locale::id MissingFacet::id;
}  // namespace

void throw_bad_cast() { (void)std::use_facet<MissingFacet>(std::locale::classic()); }

void throw_bad_typeid() { throw std::bad_typeid(); }

void throw_bad_variant_access() {
    std::variant<int, float> v(1);
    (void)std::get<float>(v);
}

void throw_runtime_error() { throw std::runtime_error("plain"); }

uint64_t descriptor_key() { return box_descriptor_key<int>(); }

int& descriptor() { return box_descriptor<int>(); }

int& naive() { return naive_singleton<int>(); }

}  // namespace probe::a
