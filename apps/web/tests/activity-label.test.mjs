import test from "node:test";
import assert from "node:assert/strict";
import { activityState, activityPriority } from "../helpers/activity-label.ts";
import { calculateTimeAgo, renderFormattedDate } from "@plane/utils";
import { STATE_GROUPS } from "@plane/constants";

test("历史状态保留自定义名称", () => {
  assert.equal(activityState("Done"), "已完成");
  assert.equal(activityState("In Progress"), "进行中");
  assert.equal(activityState("待联调"), "待联调");
  assert.equal(STATE_GROUPS.cancelled.label, "已取消");
});
test("优先级兼容大小写和空值", () => {
  assert.equal(activityPriority("High"), "高");
  assert.equal(activityPriority("none"), "无");
  assert.equal(activityPriority(null), "无");
});
test("默认日期和相对时间使用中文", () => {
  assert.equal(renderFormattedDate("2026-12-24"), "2026年12月24日");
  assert.match(calculateTimeAgo(new Date(Date.now() - 7200000)), /2\s*小时前/);
});
