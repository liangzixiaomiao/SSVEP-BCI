// 协议核心 native 单元测试（不接触硬件）：pio test -e native
#include <string.h>

#include <unity.h>

#include "car_types.h"
#include "core.h"
#include "protocol.h"

using namespace carapi;

namespace {

RuntimeConfig testConfig() {
  RuntimeConfig cfg;
  cfg.max_linear = 0.4f;
  cfg.max_angular = 1.5f;
  cfg.max_accel_linear = 1.2f;
  cfg.max_accel_angular = 4.0f;
  cfg.watchdog_ms = 800;
  cfg.action_duration_ms = 800;
  cfg.action_speed = 0.5f;
  cfg.wheel_base_m = 0.16f;
  return cfg;
}

Command driveCmd(int seq, float linear, float angular, int ttl) {
  Command cmd;
  cmd.type = CmdType::Drive;
  cmd.seq = seq;
  cmd.ttl_ms = (uint16_t)ttl;
  cmd.linear = linear;
  cmd.angular = angular;
  return cmd;
}

Command stopCmd(int seq, const char *reason) {
  Command cmd;
  cmd.type = CmdType::Stop;
  cmd.seq = seq;
  copyReason(cmd.reason, sizeof(cmd.reason), reason);
  return cmd;
}

Command actionCmd(int seq, ActionKind kind, int duration, int ttl) {
  Command cmd;
  cmd.type = CmdType::Action;
  cmd.seq = seq;
  cmd.ttl_ms = (uint16_t)ttl;
  cmd.action = kind;
  cmd.has_duration = true;
  cmd.duration_ms = (uint16_t)duration;
  return cmd;
}

}  // namespace

void test_parse_drive_ok() {
  const char *json = "{\"v\":1,\"seq\":7,\"type\":\"drive\",\"ttl_ms\":300,"
                     "\"params\":{\"linear\":0.5,\"angular\":-0.25}}";
  Command cmd;
  char err[64] = {0};
  TEST_ASSERT_EQUAL(ErrCode::Ok, parseCommand(json, strlen(json), cmd, nullptr, err, sizeof(err)));
  TEST_ASSERT_EQUAL_INT32(7, cmd.seq);
  TEST_ASSERT_EQUAL(CmdType::Drive, cmd.type);
  TEST_ASSERT_FLOAT_WITHIN(0.001f, 0.5f, cmd.linear);
  TEST_ASSERT_EQUAL_UINT16(300, cmd.ttl_ms);
}

void test_parse_rejects_bad_version() {
  const char *json = "{\"v\":2,\"seq\":1,\"type\":\"drive\",\"ttl_ms\":300,"
                     "\"params\":{\"linear\":0,\"angular\":0}}";
  Command cmd;
  char err[64] = {0};
  TEST_ASSERT_EQUAL(ErrCode::UnsupportedVersion,
                    parseCommand(json, strlen(json), cmd, nullptr, err, sizeof(err)));
}

void test_parse_rejects_missing_ttl() {
  const char *json = "{\"v\":1,\"seq\":1,\"type\":\"drive\",\"params\":{\"linear\":0,\"angular\":0}}";
  Command cmd;
  char err[64] = {0};
  TEST_ASSERT_EQUAL(ErrCode::BadRequest,
                    parseCommand(json, strlen(json), cmd, nullptr, err, sizeof(err)));
}

void test_parse_unknown_type() {
  const char *json = "{\"v\":1,\"seq\":1,\"type\":\"jump\"}";
  Command cmd;
  char err[64] = {0};
  TEST_ASSERT_EQUAL(ErrCode::UnknownType,
                    parseCommand(json, strlen(json), cmd, nullptr, err, sizeof(err)));
}

void test_drive_sets_target_and_ramps() {
  CarCore core;
  core.begin(testConfig(), 0);
  HandleResult res = core.handle(driveCmd(1, 0.5f, 0.0f, 300), 0);
  TEST_ASSERT_TRUE(res.ok());
  TEST_ASSERT_FLOAT_WITHIN(0.001f, 0.2f, res.target_linear);
  core.tick(100);
  MotionStatus st = core.status(100);
  TEST_ASSERT_FLOAT_WITHIN(0.005f, 0.12f, st.linear);  // 1.2 m/s^2 * 0.1s
  TEST_ASSERT_FALSE(st.stopped);
}

void test_ttl_expiry_stops() {
  CarCore core;
  core.begin(testConfig(), 0);
  core.handle(driveCmd(1, 0.5f, 0.0f, 300), 0);
  core.tick(299);
  TEST_ASSERT_FALSE(core.stopped());
  core.tick(300);
  MotionStatus st = core.status(300);
  TEST_ASSERT_TRUE(st.stopped);
  TEST_ASSERT_EQUAL_STRING("ttl_expired", st.stop_reason);
}

void test_watchdog_stops() {
  CarCore core;
  core.begin(testConfig(), 0);
  core.handle(driveCmd(1, 0.5f, 0.0f, 2000), 0);
  core.tick(799);
  TEST_ASSERT_FALSE(core.stopped());
  core.tick(800);
  MotionStatus st = core.status(800);
  TEST_ASSERT_TRUE(st.stopped);
  TEST_ASSERT_EQUAL_STRING("watchdog", st.stop_reason);
  TEST_ASSERT_EQUAL_UINT32(1, st.watchdog_stops);
}

void test_stop_bypasses_stale_seq() {
  CarCore core;
  core.begin(testConfig(), 0);
  core.handle(driveCmd(50, 0.5f, 0.0f, 2000), 0);
  HandleResult res = core.handle(stopCmd(3, "estop"), 10);
  TEST_ASSERT_TRUE(res.ok());
  TEST_ASSERT_TRUE(core.stopped());
  TEST_ASSERT_EQUAL_STRING("estop", res.reason);
}

void test_stop_is_idempotent() {
  CarCore core;
  core.begin(testConfig(), 0);
  for (int seq = 1; seq <= 3; seq++) {
    HandleResult res = core.handle(stopCmd(seq, "repeat"), seq * 10);
    TEST_ASSERT_TRUE(res.ok());
    TEST_ASSERT_TRUE(res.stopped);
  }
  TEST_ASSERT_TRUE(core.stopped());
}

void test_stale_seq_rejected() {
  CarCore core;
  core.begin(testConfig(), 0);
  core.handle(driveCmd(5, 0.2f, 0.0f, 300), 0);
  HandleResult res = core.handle(driveCmd(4, 0.2f, 0.0f, 300), 10);
  TEST_ASSERT_FALSE(res.ok());
  TEST_ASSERT_EQUAL(ErrCode::StaleSeq, res.code);
}

void test_duplicate_seq_replay() {
  CarCore core;
  core.begin(testConfig(), 0);
  core.handle(driveCmd(1, 0.2f, 0.0f, 300), 0);
  HandleResult res = core.handle(driveCmd(1, 0.2f, 0.0f, 300), 100);
  TEST_ASSERT_TRUE(res.ok());
  TEST_ASSERT_TRUE(res.replayed);
}

void test_out_of_range_clamped() {
  CarCore core;
  core.begin(testConfig(), 0);
  HandleResult res = core.handle(driveCmd(1, 3.0f, -2.0f, 300), 0);
  TEST_ASSERT_TRUE(res.ok());
  TEST_ASSERT_TRUE(res.clamped_linear);
  TEST_ASSERT_TRUE(res.clamped_angular);
  TEST_ASSERT_FLOAT_WITHIN(0.001f, 1.0f, res.linear);
  TEST_ASSERT_FLOAT_WITHIN(0.001f, -1.0f, res.angular);
}

void test_action_left_maps_positive_angular() {
  CarCore core;
  core.begin(testConfig(), 0);
  HandleResult res = core.handle(actionCmd(1, ActionKind::Left, 200, 300), 0);
  TEST_ASSERT_TRUE(res.ok());
  TEST_ASSERT_TRUE(res.target_angular > 0.0f);
  core.tick(200);
  MotionStatus st = core.status(200);
  TEST_ASSERT_TRUE(st.stopped);
  TEST_ASSERT_EQUAL_STRING("action_done", st.stop_reason);
}

void test_config_patch_and_readonly() {
  CarCore core;
  core.begin(testConfig(), 0);
  Command cmd;
  cmd.type = CmdType::ConfigSet;
  cmd.seq = 1;
  cmd.patch.addNumber("watchdog_ms", 600.0f);
  HandleResult res = core.handle(cmd, 0);
  TEST_ASSERT_TRUE(res.ok());
  TEST_ASSERT_EQUAL_UINT16(600, core.config().watchdog_ms);

  Command bad;
  bad.type = CmdType::ConfigSet;
  bad.seq = 2;
  bad.patch.addNumber("pin_ena", 5.0f);
  HandleResult res2 = core.handle(bad, 10);
  TEST_ASSERT_FALSE(res2.ok());
  TEST_ASSERT_EQUAL(ErrCode::InvalidParams, res2.code);

  Command badRange;
  badRange.type = CmdType::ConfigSet;
  badRange.seq = 3;
  badRange.patch.addNumber("max_linear", 99.0f);
  TEST_ASSERT_EQUAL(ErrCode::InvalidParams, core.handle(badRange, 20).code);
}

void test_rate_limit() {
  CarCore core;
  core.begin(testConfig(), 0);
  bool limited = false;
  for (int i = 0; i < 60; i++) {
    HandleResult res = core.handle(driveCmd(i, 0.1f, 0.0f, 300), i * 10);
    if (res.code == ErrCode::RateLimited) limited = true;
  }
  TEST_ASSERT_TRUE(limited);
}

int main(int, char **) {
  UNITY_BEGIN();
  RUN_TEST(test_parse_drive_ok);
  RUN_TEST(test_parse_rejects_bad_version);
  RUN_TEST(test_parse_rejects_missing_ttl);
  RUN_TEST(test_parse_unknown_type);
  RUN_TEST(test_drive_sets_target_and_ramps);
  RUN_TEST(test_ttl_expiry_stops);
  RUN_TEST(test_watchdog_stops);
  RUN_TEST(test_stop_bypasses_stale_seq);
  RUN_TEST(test_stop_is_idempotent);
  RUN_TEST(test_stale_seq_rejected);
  RUN_TEST(test_duplicate_seq_replay);
  RUN_TEST(test_out_of_range_clamped);
  RUN_TEST(test_action_left_maps_positive_angular);
  RUN_TEST(test_config_patch_and_readonly);
  RUN_TEST(test_rate_limit);
  return UNITY_END();
}
