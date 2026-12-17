#pragma once

#include "a.h"

#if defined(PROBE_BUILDING_b)
#define PROBE_API_b PROBE_EXPORT
#else
#define PROBE_API_b PROBE_IMPORT
#endif

namespace probe::b {

PROBE_API_b object* make_box_int(int value);
PROBE_API_b uint64_t type_id_of(const object* o);
PROBE_API_b bool catches_value_error_from_a();
PROBE_API_b bool catches_a_error_from_a();
PROBE_API_b bool catches_box_error_from_a();
PROBE_API_b bool translates_std_out_of_range_from_a();
PROBE_API_b void throw_box_error(int payload);
PROBE_API_b std::string greeting_seen_by_b();
PROBE_API_b uint64_t descriptor_key();
PROBE_API_b int& descriptor();
PROBE_API_b int& naive();

}  // namespace probe::b
