"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { makeEnv } = require("./fakes");
const probe = require(path.join(__dirname, "..", "..", "ipad", "probe.js"));

test("real motion is confirmed only when a model returns several different frames", async () => {
  const env = makeEnv();
  const caps = await probe.main(env.io);
  assert.equal(caps.server.ok, true);
  assert.equal(caps.image.ok, true);
  assert.equal(caps.edit.ok, true);
  assert.equal(caps.real_motion_path.confirmed, true);
  assert.equal(caps.real_motion_path.via, "ipad-http");
  const models = caps.video.models;
  assert.equal(models.wan_a14b.ok, true);
  assert.equal(models.wan_a14b.output, "frames");
  assert.equal(models.wan_a14b.fps, 16);
  assert.equal(models.wan_5b.fps, 24);
  assert.deepEqual(caps.video.tiers, { hero: "wan_a14b", standard: "wan_5b", fast: "wan_5b_fast" });
  assert.ok(models.wan_5b_fast.params.steps < models.wan_5b.params.steps);
  assert.equal(caps.speech_to_video.ok, false);
  assert.equal(caps.speech_to_video.tested, false);
  const saved = env.gh.json("ipad/capabilities.json");
  assert.equal(saved.real_motion_path.confirmed, true);
});

test("a single still image is not a video model", async () => {
  const env = makeEnv();
  env.dt.mode = "still_video";
  const caps = await probe.main(env.io);
  assert.equal(caps.video.models.wan_5b.ok, false);
  assert.match(caps.video.models.wan_5b.why, /does not make video/);
  assert.equal(caps.real_motion_path.confirmed, false);
  assert.deepEqual(caps.video.tiers, {});
});

test("unknown keys (HTTP 422) are dropped one by one and recorded", async () => {
  const env = makeEnv();
  env.dt.mode = "reject_shift";
  const caps = await probe.main(env.io);
  assert.equal(caps.video.models.wan_5b.ok, true);
  assert.deepEqual(caps.video.models.wan_5b.dropped_keys, ["shift"]);
  assert.equal("shift" in caps.video.models.wan_5b.params, false);
});

test("Draw Things not reachable: nothing confirmed", async () => {
  const env = makeEnv();
  env.dt.mode = "down";
  const caps = await probe.main(env.io);
  assert.equal(caps.server.ok, false);
  assert.equal(caps.real_motion_path.confirmed, false);
  assert.equal(env.gh.json("ipad/capabilities.json").real_motion_path.confirmed, false);
});

test("alternatives are reported honestly", async () => {
  const env = makeEnv();
  const caps = await probe.main(env.io);
  assert.equal(caps.alternatives.grpc.usable_from_scriptable, false);
  assert.equal(caps.alternatives.js_scripting.usable_from_scriptable, false);
  assert.equal(caps.alternatives.shortcuts.probed, false);
});
