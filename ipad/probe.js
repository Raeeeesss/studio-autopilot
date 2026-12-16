// Studio Autopilot: Draw Things capability probe for Scriptable. Run it BY HAND once (and again after you
// download or remove models). It tests what Draw Things on this iPad can really do through its HTTP API
// on 127.0.0.1:7860 and writes the answer to ipad/capabilities.json in the private repo.
//
// What it tests, in order:
//   1. the API server answers (and which settings it reports)
//   2. image   : txt2img keyframe              -> capabilities.image
//   3. edit    : img2img from that keyframe    -> capabilities.edit
//   4. video   : image-to-video for EACH model you list (a short 17-frame clip), counts distinct frames
//   5. speech-to-video / lip-sync (S2V) if you name an S2V model
//   6. alternatives: gRPC port 7859, Draw Things JS scripting, Shortcuts actions (reported, see notes)
// Nothing here is faked: a model counts as "ok" only when Draw Things returned several different frames
// (or a real video file). The cloud also measures motion on every real clip later.
//
// Model names: type the exact model file names from Draw Things (Models > Manage > the file name, e.g. the
// name ending in .ckpt). Leave a name empty to use whatever model is selected in Draw Things right now.

const PROBE = {
  drawThings: "http://127.0.0.1:7860", // localhost only
  grpcPort: 7859,
  size: { width: 448, height: 832 }, // multiples of 64: Draw Things rounds other sizes, and img2img answers 422 when init_images do not match width/height exactly
  testFrames: 17,
  image: { model: "", steps: 8 },
  edit: { model: "", steps: 8, strength: 0.6 },
  video: [
    { name: "wan_a14b", model: "", fps: 16, steps: 20, role: "hero" },
    { name: "wan_5b", model: "", fps: 24, steps: 20, role: "standard" },
  ],
  s2v: { model: "" },
  optionalKeys: ["shift", "tea_cache", "fps"], // dropped one by one if Draw Things answers 422 (unknown key)
};

function iso(date) {
  return date.toISOString().replace(/\.\d{3}Z$/, "Z");
}

function makeIO(g) {
  return {
    Request: g.Request, Data: g.Data, Keychain: g.Keychain, Alert: g.Alert, Device: g.Device,
    Image: g.Image, DrawContext: g.DrawContext, Size: g.Size, Rect: g.Rect,
    now: () => new Date(), log: (m) => console.log(m), interactive: typeof g.config !== "undefined" && g.config.runsInApp,
  };
}

async function dtCall(io, endpoint, body) {
  const req = new io.Request(`${PROBE.drawThings}${endpoint}`);
  req.method = "POST";
  req.headers = { "Content-Type": "application/json" };
  req.body = JSON.stringify(body);
  req.timeoutInterval = 3 * 3600;
  const t0 = io.now().getTime();
  let out = null;
  let error = null;
  try {
    out = await req.loadJSON();
  } catch (err) {
    error = String(err);
  }
  const status = req.response ? req.response.statusCode : 0;
  return { status, out, error, seconds: (io.now().getTime() - t0) / 1000 };
}

// Call, and on 422 drop optional keys one at a time. Returns {ok, res, body, dropped}.
async function tolerantCall(io, endpoint, body) {
  const dropped = [];
  let current = Object.assign({}, body);
  for (let i = 0; i <= PROBE.optionalKeys.length; i++) {
    const res = await dtCall(io, endpoint, current);
    if (res.status === 200 && res.out && Array.isArray(res.out.images) && res.out.images.length) {
      return { ok: true, res, body: current, dropped };
    }
    if (res.status !== 422) return { ok: false, res, body: current, dropped };
    const key = PROBE.optionalKeys.find((k) => k in current);
    if (!key) return { ok: false, res, body: current, dropped };
    delete current[key];
    dropped.push(key);
  }
  return { ok: false, res: { status: 422 }, body: current, dropped };
}

// Draw Things' img2img answers 422 unless init_images are exactly width x height: scale to cover, centre crop.
function fitB64(io, b64, width, height) {
  if (!io.Image || !io.DrawContext || !io.Size || !io.Rect) return b64;
  const img = io.Image.fromData(io.Data.fromBase64String(b64));
  if (!img) return b64;
  if (img.size.width === width && img.size.height === height) return b64;
  const scale = Math.max(width / img.size.width, height / img.size.height);
  const w = img.size.width * scale;
  const h = img.size.height * scale;
  const ctx = new io.DrawContext();
  ctx.size = new io.Size(width, height);
  ctx.opaque = true;
  ctx.respectScreenScale = false;
  ctx.drawImageInRect(img, new io.Rect((width - w) / 2, (height - h) / 2, w, h));
  return io.Data.fromPNG(ctx.getImage()).toBase64String();
}

function isVideo(io, b64) {
  const bytes = io.Data.fromBase64String(b64.slice(0, 64)).getBytes();
  return String.fromCharCode(...bytes.slice(4, 8)) === "ftyp";
}

function distinctFrames(images) {
  return new Set(images.map((b64) => `${b64.length}:${b64.slice(-200)}`)).size;
}

function withModel(body, model) {
  if (model) body.model = model;
  return body;
}

async function probeServer(io) {
  const req = new io.Request(`${PROBE.drawThings}/`);
  req.timeoutInterval = 15;
  try {
    const text = await req.loadString();
    let keys = [];
    let current = null;
    try {
      const cfg = JSON.parse(text);
      keys = Object.keys(cfg).slice(0, 80);
      current = cfg.model || null;
    } catch (err) {
      // not JSON: still proves the server is up
    }
    return { ok: true, status: req.response ? req.response.statusCode : 0, config_keys: keys, current_model: current };
  } catch (err) {
    return { ok: false, error: String(err) };
  }
}

async function probeImage(io) {
  const body = withModel({
    prompt: "a steel tea tumbler on a wooden table beside a window, soft morning light, photographic",
    negative_prompt: "text, watermark, blurry",
    seed: 1234, steps: PROBE.image.steps, width: PROBE.size.width, height: PROBE.size.height,
  }, PROBE.image.model);
  const call = await tolerantCall(io, "/sdapi/v1/txt2img", body);
  if (!call.ok) return { entry: { ok: false, status: call.res.status, error: call.res.error || "" }, keyframe: null };
  const params = Object.assign({}, call.body);
  ["prompt", "negative_prompt", "seed", "model"].forEach((k) => delete params[k]);
  return {
    entry: { ok: true, model: PROBE.image.model || null, endpoint: "/sdapi/v1/txt2img", params, seconds: call.res.seconds },
    keyframe: call.res.out.images[0],
  };
}

async function probeEdit(io, keyframe) {
  if (!keyframe) return { ok: false, error: "no keyframe from the image test" };
  const body = withModel({
    prompt: "the same tea tumbler, now with steam rising, soft morning light",
    negative_prompt: "text, watermark", seed: 99, steps: PROBE.edit.steps, strength: PROBE.edit.strength,
    width: PROBE.size.width, height: PROBE.size.height,
    init_images: [fitB64(io, keyframe, PROBE.size.width, PROBE.size.height)],
  }, PROBE.edit.model);
  const call = await tolerantCall(io, "/sdapi/v1/img2img", body);
  if (!call.ok) return { ok: false, status: call.res.status, error: call.res.error || "" };
  const params = Object.assign({}, call.body);
  ["prompt", "negative_prompt", "seed", "model", "init_images"].forEach((k) => delete params[k]);
  return { ok: true, model: PROBE.edit.model || null, endpoint: "/sdapi/v1/img2img", params, seconds: call.res.seconds };
}

async function probeVideo(io, spec, keyframe) {
  if (!keyframe) return { ok: false, error: "no keyframe from the image test" };
  const body = withModel({
    prompt: "steam rises slowly from the tea tumbler; camera: fixed camera",
    negative_prompt: "static, still image, frozen, text, watermark",
    seed: 4321, steps: spec.steps, width: PROBE.size.width, height: PROBE.size.height,
    num_frames: PROBE.testFrames, fps: spec.fps, shift: 5, tea_cache: true,
    init_images: [fitB64(io, keyframe, PROBE.size.width, PROBE.size.height)],
  }, spec.model);
  const call = await tolerantCall(io, "/sdapi/v1/img2img", body);
  if (!call.ok) {
    return { ok: false, model: spec.model || null, status: call.res.status, error: call.res.error || "", dropped_keys: call.dropped };
  }
  const images = call.res.out.images;
  const params = Object.assign({}, call.body);
  ["prompt", "negative_prompt", "seed", "model", "init_images"].forEach((k) => delete params[k]);
  delete params.num_frames; // the cloud sets the frame count per shot
  let output = null;
  let ok = false;
  let why = "";
  if (images.length === 1 && isVideo(io, images[0])) {
    output = "video";
    ok = true;
  } else if (images.length >= 5) {
    const distinct = distinctFrames(images);
    output = "frames";
    ok = distinct >= Math.min(5, images.length);
    why = ok ? "" : `only ${distinct} different frames out of ${images.length}: no real motion`;
  } else {
    why = `${images.length} image(s) came back for ${PROBE.testFrames} frames: this endpoint/model does not make video`;
  }
  return {
    ok, why, model: spec.model || null, role: spec.role, fps: spec.fps, endpoint: "/sdapi/v1/img2img", params, output,
    frames_returned: images.length, seconds: call.res.seconds,
    seconds_per_frame: Math.round((call.res.seconds / PROBE.testFrames) * 10) / 10, dropped_keys: call.dropped,
  };
}

async function probeS2V(io, keyframe) {
  if (!PROBE.s2v.model) {
    return { ok: false, tested: false, why: "no speech-to-video model named; dialogue stays re-blocked (no lip-sync)" };
  }
  // A 1-second silent WAV as the audio input. Draw Things' HTTP API may not accept audio at all: then 422.
  const wav = "UklGRiQAAABXQVZFZm10IBAAAAABAAEAQB8AAIA+AAACABAAZGF0YQAAAAA=";
  const body = { prompt: "a person talks calmly", seed: 7, steps: 8, width: PROBE.size.width, height: PROBE.size.height,
    num_frames: PROBE.testFrames, init_images: [keyframe], audio: wav, model: PROBE.s2v.model };
  const res = await dtCall(io, "/sdapi/v1/img2img", body);
  const images = (res.out && res.out.images) || [];
  if (res.status === 200 && images.length >= 5) {
    return { ok: true, tested: true, model: PROBE.s2v.model, note: "frames came back; check lip movement by eye before relying on it" };
  }
  return { ok: false, tested: true, model: PROBE.s2v.model, status: res.status,
    why: res.status === 422 ? "the HTTP API rejected the audio input (unknown key)" : (res.error || `HTTP ${res.status}`) };
}

async function probeAlternatives(io) {
  const grpc = new io.Request(`http://127.0.0.1:${PROBE.grpcPort}/`);
  grpc.timeoutInterval = 8;
  let open = false;
  try {
    await grpc.loadString();
    open = true;
  } catch (err) {
    open = Boolean(grpc.response && grpc.response.statusCode);
  }
  return {
    grpc: { port: PROBE.grpcPort, port_answers: open, usable_from_scriptable: false,
      note: "gRPC needs HTTP/2 + protobuf, which Scriptable cannot speak; only useful from a Mac/PC client" },
    js_scripting: { usable_from_scriptable: false,
      note: "Draw Things' own JavaScript scripts run inside Draw Things; they cannot be started from Scriptable" },
    shortcuts: { probed: false,
      note: "open the Shortcuts app, search actions for 'Draw Things'; if image/video actions exist they are a manual fallback" },
  };
}

function pickTiers(models) {
  const ok = Object.entries(models).filter(([, m]) => m.ok);
  const byRole = (role) => ok.find(([, m]) => m.role === role);
  const hero = byRole("hero") || byRole("standard") || ok[0];
  const standard = byRole("standard") || hero;
  const tiers = {};
  if (hero) tiers.hero = hero[0];
  if (standard) {
    tiers.standard = standard[0];
    const base = models[standard[0]];
    const fastSteps = Math.max(4, Math.round(Number(base.params.steps || 20) / 2.5));
    models[`${standard[0]}_fast`] = Object.assign({}, base, {
      params: Object.assign({}, base.params, { steps: fastSteps }),
      seconds_per_frame: Math.round((base.seconds_per_frame * fastSteps / Number(base.params.steps || 20)) * 10) / 10,
      derived: `fewer steps (${fastSteps}) of ${standard[0]}; same real-motion model`,
    });
    tiers.fast = `${standard[0]}_fast`;
  }
  return tiers;
}

async function askModelNames(io) {
  if (!io.interactive || !io.Alert) return;
  const stored = io.Keychain.contains("autopilot_probe_models") ? JSON.parse(io.Keychain.get("autopilot_probe_models")) : {};
  const alert = new io.Alert();
  alert.title = "Draw Things model file names";
  alert.message = "Exact file names from Draw Things. Empty = the model selected in Draw Things now.";
  alert.addTextField("image model", stored.image || PROBE.image.model);
  alert.addTextField("edit model", stored.edit || PROBE.edit.model);
  PROBE.video.forEach((v) => alert.addTextField(`video ${v.name} (${v.role})`, stored[v.name] || v.model));
  alert.addTextField("speech-to-video model (optional)", stored.s2v || PROBE.s2v.model);
  alert.addAction("Probe");
  alert.addCancelAction("Cancel");
  if ((await alert.present()) === -1) throw new Error("cancelled");
  let i = 0;
  PROBE.image.model = alert.textFieldValue(i++).trim();
  PROBE.edit.model = alert.textFieldValue(i++).trim();
  PROBE.video.forEach((v) => { v.model = alert.textFieldValue(i++).trim(); });
  PROBE.s2v.model = alert.textFieldValue(i++).trim();
  const save = { image: PROBE.image.model, edit: PROBE.edit.model, s2v: PROBE.s2v.model };
  PROBE.video.forEach((v) => { save[v.name] = v.model; });
  io.Keychain.set("autopilot_probe_models", JSON.stringify(save));
}

async function runProbe(io) {
  const caps = { _help: "written by ipad/probe.js; the cloud reads it before releasing shots", probed_at: iso(io.now()) };
  caps.server = await probeServer(io);
  if (!caps.server.ok) {
    caps.real_motion_path = { confirmed: false, via: null, why: "Draw Things API server not reachable on 127.0.0.1:7860" };
    return caps;
  }
  const image = await probeImage(io);
  caps.image = image.entry;
  caps.edit = await probeEdit(io, image.keyframe);
  const models = {};
  for (const spec of PROBE.video) {
    io.log(`probing video model ${spec.name} ...`);
    models[spec.name] = await probeVideo(io, spec, image.keyframe);
  }
  caps.video = { models, tiers: pickTiers(models) };
  caps.speech_to_video = await probeS2V(io, image.keyframe);
  caps.alternatives = await probeAlternatives(io);
  const working = Object.values(models).some((m) => m.ok);
  caps.real_motion_path = working
    ? { confirmed: true, via: "ipad-http", why: "image-to-video returned several different frames (or a video)" }
    : { confirmed: false, via: null, why: "no model returned a real motion clip over the HTTP API; see video.models" };
  return caps;
}

async function saveToRepo(io, caps) {
  const token = io.Keychain.get("autopilot_github_token");
  const repo = io.Keychain.get("autopilot_repo");
  const branch = io.Keychain.contains("autopilot_branch") ? io.Keychain.get("autopilot_branch") : "main";
  const url = `https://api.github.com/repos/${repo}/contents/ipad/capabilities.json`;
  const headers = { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28" };
  const get = new io.Request(`${url}?ref=${branch}`);
  get.headers = headers;
  let sha;
  try {
    const old = await get.loadJSON();
    if (get.response && get.response.statusCode === 200) sha = old.sha;
  } catch (err) {
    sha = undefined;
  }
  const put = new io.Request(url);
  put.method = "PUT";
  put.headers = Object.assign({ "Content-Type": "application/json" }, headers);
  const content = io.Data.fromString(JSON.stringify(caps, null, 2) + "\n").toBase64String();
  put.body = JSON.stringify(Object.assign({ message: "ipad: capabilities probe", content, branch }, sha ? { sha } : {}));
  await put.loadJSON();
  const status = put.response ? put.response.statusCode : 0;
  if (status !== 200 && status !== 201) throw new Error(`saving capabilities.json failed: HTTP ${status}`);
}

async function main(io) {
  if (!io.Keychain.contains("autopilot_github_token") || !io.Keychain.contains("autopilot_repo")) {
    io.log("Missing Keychain entries: run autopilot-setup first (TAB_SETUP.md step 4).");
    return null;
  }
  await askModelNames(io);
  const caps = await runProbe(io);
  await saveToRepo(io, caps);
  const lines = [
    `server: ${caps.server.ok ? "ok" : "NOT reachable"}`,
    `image: ${caps.image && caps.image.ok ? "ok" : "no"}   edit: ${caps.edit && caps.edit.ok ? "ok" : "no"}`,
    ...Object.entries((caps.video && caps.video.models) || {}).map(([n, m]) => `video ${n}: ${m.ok ? `ok, ${m.seconds_per_frame} s/frame` : `no (${m.why || m.error || m.status})`}`),
    `lip-sync (S2V): ${caps.speech_to_video && caps.speech_to_video.ok ? "ok" : "no"}`,
    `REAL MOTION CONFIRMED: ${caps.real_motion_path.confirmed ? "YES" : "NO"}`,
  ];
  io.log(lines.join("\n"));
  if (io.interactive && io.Alert) {
    const done = new io.Alert();
    done.title = "Probe finished";
    done.message = lines.join("\n");
    done.addAction("OK");
    await done.present();
  }
  return caps;
}

// Scriptable also defines `module.exports` (for importModule), so detect Scriptable FIRST by its own
// `Script` global; otherwise the probe would only export and silently do nothing on the iPad.
// Scriptable's globals are not guaranteed to be properties of globalThis, so pass them explicitly.
if (typeof Script !== "undefined" && typeof Keychain !== "undefined") {
  const scriptableGlobals = {
    Request, Data, Keychain, Alert, Device, Image, DrawContext, Size, Rect,
    config: typeof config !== "undefined" ? config : undefined,
  };
  main(makeIO(scriptableGlobals))
    .catch(async (err) => {
      const msg = String(err && err.message ? err.message : err);
      console.error(`probe failed: ${msg}`);
      if (msg !== "cancelled") {
        const a = new Alert();
        a.title = "Probe problem";
        a.message = msg;
        a.addAction("OK");
        await a.present();
      }
    })
    .then(() => Script.complete());
} else if (typeof module !== "undefined" && module.exports) {
  module.exports = { main, runProbe, pickTiers, makeIO, PROBE, distinctFrames };
}
