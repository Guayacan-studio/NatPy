// Fixture driven by tests/harness/test_project_mode_e2e.py, check 14 (macOS only): an Objective-C++ source of the
// variant `gamma`; an Objective-C method that uses std::string and a C++ lambda, so it needs the C++ standard
// and the Objective-C flags together.
#import <Foundation/Foundation.h>

#include <string>

#include "natpy_e2e_glue.h"

@interface NatpyE2EObjCxx : NSObject
+ (int)doubledLength:(const char*)text;
@end

@implementation NatpyE2EObjCxx
+ (int)doubledLength:(const char*)text {
    const std::string value(text);
    const auto doubled = [](const std::string& s) { return static_cast<int>(s.size()) * 2; };
    return doubled(value);
}
@end

extern "C" int natpy_e2e_objcxx_value(void) {
    return [NatpyE2EObjCxx doubledLength:"abc"];
}
