/* Fixture driven by tests/harness/test_project_mode_e2e.py, check 14 (macOS only): an Objective-C source of the
   variant `gamma`, compiled with its `objcflags` (-fobjc-arc) and linked with `-framework Foundation`. On the MSVC
   toolchain the variant `msvc-objc` names it only to be refused. */
#import <Foundation/Foundation.h>

#include "natpy_e2e_glue.h"

@interface NatpyE2EObj : NSObject
+ (int)seven;
@end

@implementation NatpyE2EObj
+ (int)seven {
    return 7;
}
@end

int natpy_e2e_objc_seven(void) {
    return [NatpyE2EObj seven];
}
