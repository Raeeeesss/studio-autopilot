"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const path = require("node:path");
const { makeEnv, png, JPEG_MAGIC } = require("./fakes");
const worker = require(path.join(__dirname, "..", "..", "ipad", "studio-worker.js"));

const JOB = "2026-12-15";

function clipShot(id, extra) {
  return Object.assign({
    id, job: JOB, kind: "clip", order: 1, owner: "ipad", status: "pending", attempts: 0, seed: 777, rev: 1, history: [],
    tier: "standard", depends_on: [], result: null,
    plan: {
      id, gen_frames: 17, negative_prompt: "blurry",
      keyframe: { mode: "txt2img", prompt: "a tea tumbler on a desk", refs: [] },
      motion: { prompt: "steam rises", camera: "fixed camera" },
      keyframe_gen: { mode: "txt2img", model: "img.ckpt", endpoint: "/sdapi/v1/txt2img", params: { steps: 8 } },
      ref_sources: [],
    },
    gen: { model: "wan_5b.ckpt", endpoint: "/sdapi/v1/img2img", params: { steps: 20, num_frames: 17, width: 448, height: 832 },
      fps: 24, seconds_per_frame: 12 },
  }, extra || {});
}

function setup(shots, opts) {
  const env = makeEnv(opts);
  env.gh.releases.set("555", new Map());
  for (const s of shots) env.gh.setJSON(`jobs/${JOB}/shots/${s.id}.json`, s);
  env.gh.setJSON("ipad/queue.json", { jobs: [{ job: JOB, deadline: "2026-12-15T16:30:00Z", clips_release_id: 555, shots: shots.map((s) => s.id) }] });
  return env;
}

test("a pending clip becomes done with a keyframe and a frame pack in the clips release", async () => {
  const env = setup([clipShot("s01")]);
  const result = await worker.main(env.io);
  assert.equal(result, "ok");
  const shot = env.gh.json(`jobs/${JOB}/shots/s01.json`);
  assert.equal(shot.status, "done");
  assert.equal(shot.updated_by, "ipad");
  assert.equal(shot.result.seed, 777);
  assert.match(shot.result.keyframe.name, /^s01-777-a0-key\.png$/);
  assert.match(shot.result.clip.name, /^s01-777-a0\.json$/);
  assert.equal(shot.result.clip.frames, 17);
  assert.equal(shot.result.clip.fps, 24);
  const pack = JSON.parse(env.gh.releases.get("555").get(shot.result.clip.name).toString("utf8"));
  assert.equal(pack.frames.length, 17);
  assert.equal(pack.format, "jpeg");
  assert.deepEqual([pack.width, pack.height], [448, 832]);
  assert.ok(Buffer.from(pack.frames[0], "base64").subarray(0, 3).equals(JPEG_MAGIC));
  const video = env.dt.calls.find((c) => c.body.num_frames);
  assert.equal(video.body.model, "wan_5b.ckpt");
  assert.equal(video.body.init_images.length, 1);
  assert.equal(video.body.seed, 777);
  const status = env.gh.json("ipad/status.json");
  assert.equal(status.state, "ok");
  assert.ok(status.last_ok);
  assert.deepEqual(status.done, ["s01"]);
});

test("Draw Things is only ever called on 127.0.0.1", async () => {
  const env = setup([clipShot("s01")]);
  const seen = [];
  const Base = env.io.Request;
  env.io.Request = class extends Base {
    constructor(url) { super(url); seen.push(new URL(url).hostname); }
  };
  await worker.main(env.io);
  const hosts = new Set(seen);
  for (const host of hosts) assert.ok(["127.0.0.1", "api.github.com", "uploads.github.com", "objects.example"].includes(host), host);
  assert.equal(worker.CFG.drawThings, "http://127.0.0.1:7860");
});

test("a shot whose reference shot is not done is skipped", async () => {
  const ref = clipShot("ref-dev", { kind: "ref", status: "running" });
  const s = clipShot("s03", { depends_on: ["ref-dev"] });
  const env = setup([ref, s]);
  await worker.main(env.io);
  assert.equal(env.gh.json(`jobs/${JOB}/shots/s03.json`).status, "pending");
});

test("edit keyframes use the repo reference, fitted to the generation size", async () => {
  const s = clipShot("s03");
  s.plan.keyframe = { mode: "edit", prompt: "Dev at a desk", refs: ["Dev"] };
  s.plan.keyframe_gen = { mode: "edit", model: "edit.ckpt", endpoint: "/sdapi/v1/img2img", params: { steps: 8 } };
  s.plan.ref_sources = [{ type: "repo", path: "series/x/refs/dev-front.png", character: "Dev" }];
  const env = setup([s]);
  env.gh.setRaw("series/x/refs/dev-front.png", png("dev-ref"));
  await worker.main(env.io);
  const first = env.dt.calls[0];
  assert.equal(first.path, "/sdapi/v1/img2img");
  assert.equal(first.body.strength, 0.6);
  assert.match(Buffer.from(first.body.init_images[0], "base64").toString("latin1"), /fit-448x832/);
  assert.equal(env.gh.json(`jobs/${JOB}/shots/s03.json`).status, "done");
});

test("Draw Things not answering: status drawthings_down, last_ok untouched, shots stay pending", async () => {
  const env = setup([clipShot("s01")]);
  env.gh.setJSON("ipad/status.json", { state: "ok", last_ok: "2026-12-14T20:00:00Z" });
  env.dt.mode = "down";
  const result = await worker.main(env.io);
  assert.equal(result, "drawthings_down");
  const status = env.gh.json("ipad/status.json");
  assert.equal(status.state, "drawthings_down");
  assert.equal(status.last_ok, "2026-12-14T20:00:00Z");
  assert.equal(env.gh.json(`jobs/${JOB}/shots/s01.json`).status, "pending");
});

test("Draw Things dying mid-clip puts the shot back to pending without counting an attempt", async () => {
  const env = setup([clipShot("s01")]);
  env.dt.mode = "die_on_video";
  const result = await worker.main(env.io);
  assert.equal(result, "drawthings_down");
  const shot = env.gh.json(`jobs/${JOB}/shots/s01.json`);
  assert.equal(shot.status, "pending");
  assert.equal(shot.attempts, 0);
  assert.equal(shot.history.at(-1).event, "drawthings_down");
  assert.ok(shot.result.keyframe, "the keyframe made before the crash is kept for the retry");
  assert.equal(env.gh.json("ipad/status.json").state, "drawthings_down");
});

test("a single still image for a video request is never uploaded as a clip", async () => {
  const env = setup([clipShot("s01")]);
  env.dt.mode = "still_video";
  await worker.main(env.io);
  const shot = env.gh.json(`jobs/${JOB}/shots/s01.json`);
  assert.equal(shot.status, "pending");
  assert.equal(shot.attempts, 1);
  assert.match(shot.history.at(-1).error, /still image instead of a clip/);
  const names = [...env.gh.releases.get("555").keys()];
  assert.ok(names.every((n) => n.endsWith("-key.png")), names.join(","));
});

test("a conflicting push from the cloud is re-read and merged, not overwritten", async () => {
  const env = setup([clipShot("s01")]);
  env.gh.conflictOnce.add(`jobs/${JOB}/shots/s01.json`);
  await worker.main(env.io);
  const shot = env.gh.json(`jobs/${JOB}/shots/s01.json`);
  assert.equal(shot.status, "done");
  assert.equal(shot.cloud_touch, 1, "the cloud's change survived");
});

test("the 50-minute budget stops claiming new shots", async () => {
  const shots = ["s01", "s02", "s03", "s04"].map((id) => clipShot(id, { gen: Object.assign({}, clipShot(id).gen, { params: { steps: 20, num_frames: 81, width: 448, height: 832 } }) }));
  const env = setup(shots);
  env.dt.secondsPerFrame = 12; // 81 frames = ~16 min per clip
  await worker.main(env.io);
  const done = shots.map((s) => env.gh.json(`jobs/${JOB}/shots/${s.id}.json`).status);
  assert.deepEqual(done, ["done", "done", "pending", "pending"]); // 2 x ~16 min fit, a third would pass 50 min
});

test("a daytime run (IST) lasts until 9:50 PM, a night run 50 minutes", () => {
  const at = (s) => worker.runBudgetMs(new Date(s).getTime()) / 60000;
  assert.equal(at("2026-12-24T17:50:00+05:30"), 240);
  assert.equal(at("2026-12-24T22:05:00+05:30"), 50);
  assert.equal(at("2026-12-25T03:05:00+05:30"), 50);
  assert.equal(at("2026-12-25T09:05:00+05:30"), 50);
  assert.equal(at("2026-12-24T21:30:00+05:30"), 50);
});

test("missing Keychain entries stop the worker before any network call", async () => {
  const env = setup([clipShot("s01")], { keychain: {} });
  assert.equal(await worker.main(env.io), "setup_needed");
  assert.equal(env.dt.calls.length, 0);
});

test("the token never lands in a repo file or a log line", async () => {
  const env = setup([clipShot("s01")]);
  await worker.main(env.io);
  for (const [name, f] of env.gh.files) assert.ok(!String(f.text).includes("TEST-TOKEN-123"), name);
  for (const line of env.logs.concat(env.gh.log)) assert.ok(!line.includes("TEST-TOKEN-123"));
});

test("generation sizes are rounded to multiples of 64 (Draw Things answers 422 otherwise)", () => {
  const { genSize } = require("../../ipad/studio-worker.js");
  assert.deepEqual(genSize({ plan: {}, gen: { params: { width: 480, height: 830 } } }), { width: 512, height: 832 });
  assert.deepEqual(genSize({ plan: {} }), { width: 448, height: 832 });
});
