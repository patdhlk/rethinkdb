#include <string>

#include "cjson/cJSON.hpp"
#include "unittest/gtest.hpp"

namespace unittest {

// CVE-2016-4303: a high surrogate followed by an incomplete \u escape made the
// parser run past the buffer it had sized for the string.
TEST(CJSONTest, TruncatedSurrogatePairIsRejected) {
    std::string input = "\"\\ud800\\u\"" + std::string(4096, 'A') + "\"";
    cJSON *json = cJSON_Parse(input.c_str());
    EXPECT_EQ(nullptr, json);
    if (json != nullptr) {
        cJSON_Delete(json);
    }
}

// The string ends in the middle of an escape. The parser must stop at the
// terminator instead of carrying on into whatever follows it in memory.
TEST(CJSONTest, TrailingBackslashIsRejected) {
    const char input[] = "\"abc\\\0def\"";
    cJSON *json = cJSON_Parse(input);
    EXPECT_EQ(nullptr, json);
    if (json != nullptr) {
        cJSON_Delete(json);
    }
}

// An invalid second half of a surrogate pair must not move the parser past the
// end of the string. Text after the terminator shows whether it did.
TEST(CJSONTest, IncompleteSecondSurrogateIsRejected) {
    const char *const inputs[] = {
        "\"\\ud800\\uDC0\"",
        "\"\\ud800\\uDC0\0\"",
        "\"\\ud800\\u123\\\\\0\"",
    };
    for (const char *input : inputs) {
        cJSON *json = cJSON_Parse(input);
        EXPECT_EQ(nullptr, json) << input;
        if (json != nullptr) {
            cJSON_Delete(json);
        }
    }
}

TEST(CJSONTest, ValidSurrogatePairIsDecoded) {
    cJSON *json = cJSON_Parse("\"\\ud83d\\ude00\"");
    ASSERT_NE(nullptr, json);
    EXPECT_STREQ("\xF0\x9F\x98\x80", json->valuestring);
    cJSON_Delete(json);
}

}  // namespace unittest
