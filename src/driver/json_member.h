// json_member.h -- reading a JSON document natpy wrote itself (a build state, a bundle manifest): a member that is
// absent, or of another type, reads as the empty value of the type asked for (json.h's as_* accessors), so a reader
// needs no test per member and a damaged document yields empty fields its own validation rejects.
#pragma once

#include <string>
#include <vector>

#include "../frontend/json.h"

namespace natpy::driver {

inline const frontend::json::JsonValue& member(const frontend::json::JsonValue& object, const std::string& key) {
    static const frontend::json::JsonValue absent;
    const frontend::json::JsonValue* value = object.find(key);
    return value != nullptr ? *value : absent;
}

inline std::string string_member(const frontend::json::JsonValue& object, const std::string& key) {
    return member(object, key).as_string();
}

inline std::vector<std::string> string_list(const frontend::json::JsonValue& object, const std::string& key) {
    std::vector<std::string> out;
    for (const frontend::json::JsonValue& item : member(object, key).as_array()) out.push_back(item.as_string());
    return out;
}

}  // namespace natpy::driver
