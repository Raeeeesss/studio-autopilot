// Studio Autopilot: iPad worker for Scriptable. ONE file, no imports.
//
// Every hour a Shortcuts automation opens Draw Things, waits 10 s and runs this script (ipad/SHORTCUTS_SETUP.md).
// It reads ipad/queue.json from the private GitHub repo, claims pending shots (status "running"), makes the
// keyframe and the real-motion clip with Draw Things on 127.0.0.1:7860, uploads both to the job's draft
// Release, and marks the shot "done". Budget: 50 minutes per run. It updates itself from the repo after each run. Draw Things is called on localhost ONLY.
//
// Secrets: the fine-grained GitHub token (this repo only, Contents read/write) lives in the Scriptable
// Keychain under "autopilot_github_token". It is never written to a file, a log or the repo.
// Keychain keys: autopilot_github_token (required), autopilot_repo ("owner/name", required),
//                autopilot_branch (optional, default "main").

const CFG = {
  drawThings: "http://127.0.0.1:7860", // localhost only, never a remote address
  api: "https://api.github.com",
  uploads: "https://uploads.github.com",
  budgetMs: 50 * 60 * 1000, // one hourly wake: start nothing whose estimate would run past ~50 min (probe: ~26 s/frame)
  heartbeatMs: 10 * 60 * 1000,
  worker: "ipad-drawthings",
  build: "2026-12-24a", // shown in ipad/status.json so the cloud can see which worker version ran
  minFrames: 5,
};

class DrawThingsDown extends Error {}
class Conflict extends Error {}
class HttpError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

function makeIO(g) {
  return {
    Request: g.Request, Data: g.Data, Image: g.Image, DrawContext: g.DrawContext, Size: g.Size, Rect: g.Rect,
    Keychain: g.Keychain, Timer: g.Timer, now: () => new Date(), log: (m) => console.log(m),
  };
}

function iso(date) {
  return date.toISOString().replace(/\.\d{3}Z$/, "Z");
}

// ------------------------------------------------------------------------------------------- GitHub
class GitHub {
  constructor(io, token, repo, branch) {
    this.io = io;
    this.token = token;
    this.repo = repo;
    this.branch = branch;
    this.written = {}; // path -> {sha, text} of our own last successful write (GitHub may serve a stale GET)
  }

  _req(url, method, accept) {
    const req = new this.io.Request(url);
    req.method = method;
    req.timeoutInterval = 300;
    req.headers = {
      Authorization: `Bearer ${this.token}`,
      Accept: accept || "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "studio-autopilot-ipad",
      "Cache-Control": "no-cache", // iOS caches GETs: a stale file sha makes every write conflict
    };
    return req;
  }

  async json(method, path, body) {
    const req = this._req(`${CFG.api}${path}`, method);
    if (body !== undefined) {
      req.headers = Object.assign({}, req.headers, { "Content-Type": "application/json" }); // Scriptable ignores in-place header edits
      req.body = JSON.stringify(body);
    }
    let out;
    try {
      out = await req.loadJSON();
    } catch (err) {
      out = null; // empty body (204) or not JSON
    }
    const status = req.response ? req.response.statusCode : 0;
    if (status === 409 || (status === 422 && method === "PUT")) throw new Conflict(`${path}: ${status}`);
    if (status < 200 || status >= 300) {
      throw new HttpError(status, `GitHub ${method} ${path} -> ${status} ${out && out.message ? out.message : ""}`);
    }
    return out;
  }

  // A JSON file from the repo: {data, sha} or null when it does not exist.
  async getFile(path) {
    try {
      const out = await this.json("GET", `/repos/${this.repo}/contents/${path}?ref=${this.branch}&t=${Date.now()}`);
      const text = this.io.Data.fromBase64String(String(out.content || "").replace(/\n/g, "")).toRawString();
      return { data: JSON.parse(text), sha: out.sha };
    } catch (err) {
      if (err instanceof HttpError && err.status === 404) return null;
      throw err;
    }
  }

  async putFile(path, data, sha, message) {
    const content = this.io.Data.fromString(JSON.stringify(data, null, 2) + "\n").toBase64String();
    const body = { message, content, branch: this.branch };
    if (sha) body.sha = sha;
    const out = await this.json("PUT", `/repos/${this.repo}/contents/${path}`, body);
    if (out && out.content && out.content.sha) this.written[path] = { sha: out.content.sha, data: JSON.parse(JSON.stringify(data)) };
    return out;
  }

  async pause(ms) {
    if (!this.io.Timer) return;
    await new Promise((resolve) => {
      const t = new this.io.Timer();
      t.timeInterval = ms;
      t.repeats = false;
      t.schedule(resolve);
    });
  }

  // Read-modify-write with the file's sha: a conflict (the cloud pushed meanwhile) re-reads and re-applies.
  // On a conflict it first retries from our own last write of the file (GitHub's GET can lag a few seconds
  // behind a PUT), then re-reads after a growing pause.
  async update(path, mutate, message) {
    let useOwn = false;
    for (let attempt = 0; attempt < 8; attempt++) {
      if (attempt >= 2) await this.pause(Math.min(2000 * (attempt - 1), 10000));
      const own = this.written[path];
      const file = useOwn && own ? { data: JSON.parse(JSON.stringify(own.data)), sha: own.sha } : await this.getFile(path);
      useOwn = !useOwn && !!own;
      const data = file ? file.data : null;
      const next = mutate(data);
      if (next === null || next === undefined) return null;
      try {
        await this.putFile(path, next, file ? file.sha : undefined, message);
        return next;
      } catch (err) {
        if (!(err instanceof Conflict)) throw err;
      }
    }
    throw new Error(`could not update ${path}: it kept changing`);
  }

  async rawFile(path) {
    const req = this._req(`${CFG.api}/repos/${this.repo}/contents/${path}?ref=${this.branch}`, "GET",
      "application/vnd.github.raw");
    const data = await req.load();
    if (!req.response || req.response.statusCode !== 200) throw new Error(`reference ${path} not found`);
    return data;
  }

  async downloadAsset(assetId) {
    // GitHub answers with a redirect to a signed URL; follow it WITHOUT the token.
    const req = this._req(`${CFG.api}/repos/${this.repo}/releases/assets/${assetId}`, "GET", "application/octet-stream");
    let location = null;
    req.onRedirect = (next) => {
      location = next.url;
      return null;
    };
    const data = await req.load();
    if (location) {
      const plain = new this.io.Request(location);
      plain.timeoutInterval = 300;
      return plain.load();
    }
    if (!req.response || req.response.statusCode !== 200) throw new Error(`asset ${assetId} download failed`);
    return data;
  }

  // The cloud may not create releases (its GitHub proxy refuses), so the iPad creates the job's clips
  // release (a draft) the first time it needs one, and reuses it after that.
  async releaseIdFor(tag) {
    for (let page = 1; page <= 10; page++) {
      const list = await this.json("GET", `/repos/${this.repo}/releases?per_page=100&page=${page}`);
      if (!Array.isArray(list) || list.length === 0) break;
      const hit = list.find((r) => r.tag_name === tag);
      if (hit) return hit.id;
    }
    const made = await this.json("POST", `/repos/${this.repo}/releases`, {
      tag_name: tag, name: tag, body: "iPad keyframes and clips (pruned after 14 days)", draft: true, prerelease: true,
    });
    return made.id;
  }

  async uploadAsset(releaseId, name, data, contentType) {
    if (!releaseId) throw new Error(`upload of ${name} failed: no clips release id`);
    let size = -1;
    try {
      if (data && typeof data.getBytes === "function") size = data.getBytes().length;
    } catch (ignored) {
      size = -1;
    }
    if (size === 0 || !data) throw new Error(`upload of ${name} failed: Draw Things gave an empty file`);
    for (let attempt = 0; attempt < 3; attempt++) {
      const label = attempt === 0 ? name : name.replace(/(\.[a-z0-9]+)$/i, `-${Date.now() % 100000}$1`);
      const req = this._req(`${CFG.uploads}/repos/${this.repo}/releases/${releaseId}/assets?name=${encodeURIComponent(label)}`, "POST");
      req.headers = Object.assign({}, req.headers, { "Content-Type": contentType }); // Scriptable ignores in-place header edits
      req.body = data;
      req.timeoutInterval = 600;
      let out = null;
      try {
        out = await req.loadJSON();
      } catch (err) {
        out = null;
      }
      const status = req.response ? req.response.statusCode : 0;
      if (status === 201 && out && out.id) return { asset_id: out.id, name: out.name };
      const why = out ? `${out.message || ""} ${JSON.stringify(out.errors || "")}`.slice(0, 160) : "no body";
      const taken = status === 422 && /already_exists/.test(JSON.stringify(out || {}));
      if (!taken) throw new Error(`upload of ${label} failed: HTTP ${status} (${why}; ${size} bytes, release ${releaseId})`);
    }
    throw new Error(`upload of ${name} failed: name already used`);
  }
}

// -------------------------------------------------------------------------------------- Draw Things
class DrawThings {
  constructor(io) {
    this.io = io;
  }

  async ping() {
    const req = new this.io.Request(`${CFG.drawThings}/`);
    req.timeoutInterval = 10;
    try {
      await req.loadString();
    } catch (err) {
      throw new DrawThingsDown(`Draw Things API server is not answering on ${CFG.drawThings}: ${err}`);
    }
    return true; // any HTTP answer means the server is up
  }

  async call(endpoint, body) {
    if (!/^\/sdapi\/v1\/(txt2img|img2img)$/.test(endpoint)) throw new Error(`endpoint ${endpoint} is not allowed`);
    const req = new this.io.Request(`${CFG.drawThings}${endpoint}`);
    req.method = "POST";
    req.headers = { "Content-Type": "application/json" };
    req.body = JSON.stringify(body);
    req.timeoutInterval = 3 * 3600;
    let out;
    try {
      out = await req.loadJSON();
    } catch (err) {
      if (!req.response || !req.response.statusCode) {
        throw new DrawThingsDown(`Draw Things stopped answering during ${endpoint}: ${err}`);
      }
      throw new Error(`Draw Things ${endpoint} returned HTTP ${req.response.statusCode} (not JSON)`);
    }
    const status = req.response ? req.response.statusCode : 200;
    if (status !== 200) {
      throw new Error(`Draw Things ${endpoint} -> HTTP ${status}: ${JSON.stringify(out).slice(0, 300)}`);
    }
    if (!out || !Array.isArray(out.images) || out.images.length === 0) {
      throw new Error(`Draw Things ${endpoint} returned no images`);
    }
    return out.images;
  }
}

// ----------------------------------------------------------------------------------------- helpers
function isVideo(io, data) {
  const bytes = data.getBytes().slice(4, 8);
  return String.fromCharCode(...bytes) === "ftyp";
}

function genSize(shot) {
  const params = (shot.gen && shot.gen.params) || {};
  const kparams = (shot.plan.keyframe_gen && shot.plan.keyframe_gen.params) || {};
  // Draw Things works in multiples of 64; any other size is rounded by the app and then the
  // init image no longer matches width x height exactly, which img2img answers with 422.
  const r64 = (n) => Math.max(64, Math.round(n / 64) * 64);
  return {
    width: r64(Number(params.width || kparams.width || 448)),
    height: r64(Number(params.height || kparams.height || 832)),
  };
}

// Draw Things needs the init image at exactly the generation size: scale to cover, centre crop.
function fitImage(io, data, width, height) {
  const img = io.Image.fromData(data);
  if (!img) throw new Error("reference image could not be read");
  const scale = Math.max(width / img.size.width, height / img.size.height);
  const w = img.size.width * scale;
  const h = img.size.height * scale;
  const ctx = new io.DrawContext();
  ctx.size = new io.Size(width, height);
  ctx.opaque = true;
  ctx.respectScreenScale = false;
  ctx.drawImageInRect(img, new io.Rect((width - w) / 2, (height - h) / 2, w, h));
  return io.Data.fromPNG(ctx.getImage());
}

function toJpegBase64(io, b64) {
  const img = io.Image.fromData(io.Data.fromBase64String(b64));
  if (!img) throw new Error("Draw Things returned a frame that is not an image");
  return io.Data.fromJPEG(img).toBase64String();
}

function shotPath(job, id) {
  return `jobs/${job}/shots/${id}.json`;
}

// How long this run may keep claiming shots. Night runs share the hour with the next automatic wake, so they get
// ~50 min. Nothing wakes the iPad between noon and 10:05 PM IST, so a run started by hand then keeps going until
// 9:50 PM and one tap is enough for the whole afternoon.
function runBudgetMs(started) {
  const ist = new Date(started + 5.5 * 3600 * 1000);
  const minute = ist.getUTCHours() * 60 + ist.getUTCMinutes();
  const end = 21 * 60 + 50;
  if (minute < 12 * 60 || minute >= end) return CFG.budgetMs;
  return Math.max(CFG.budgetMs, (end - minute) * 60 * 1000);
}

function costMs(shot) {
  // The cloud's own estimate is in shot.estimate_s when present; otherwise frames x seconds/frame.
  if (shot.estimate_s) return Number(shot.estimate_s) * 1000;
  if (shot.kind === "ref") return 120 * 1000;
  const frames = Number((shot.gen && shot.gen.params && shot.gen.params.num_frames) || shot.plan.gen_frames || 81);
  const perFrame = Number((shot.gen && shot.gen.seconds_per_frame) || 20);
  return (frames * perFrame + 90) * 1000;
}

// --------------------------------------------------------------------------------------- the worker
class Worker {
  constructor(io, gh, dt) {
    this.io = io;
    this.gh = gh;
    this.dt = dt;
    this.started = io.now().getTime();
    this.budgetMs = runBudgetMs(this.started);
    this.done = [];
    this.failed = [];
    this.reachedDrawThings = false;
  }

  async clipsRelease(entry) {
    if (entry.clips_release_id) return entry.clips_release_id;
    const tag = entry.clips_tag || `clips-${entry.job}`;
    entry.clips_release_id = await this.gh.releaseIdFor(tag);
    return entry.clips_release_id;
  }

  elapsed() {
    return this.io.now().getTime() - this.started;
  }

  async status(state, extra) {
    const now = iso(this.io.now());
    await this.gh.update("ipad/status.json", (old) => {
      const next = Object.assign({}, old || {}, { state, last_run: now, worker: CFG.worker, build: CFG.build }, extra || {});
      if (this.reachedDrawThings && state !== "drawthings_down") next.last_ok = now;
      return next;
    }, `ipad: ${state}`);
  }

  async setShot(job, id, mutate, message) {
    const now = iso(this.io.now());
    return this.gh.update(shotPath(job, id), (shot) => {
      if (!shot) return null;
      const next = mutate(shot);
      if (!next) return null;
      next.rev = Number(next.rev || 0) + 1;
      next.updated_by = "ipad";
      next.updated_at = now;
      return next;
    }, message);
  }

  async claim(job, id) {
    const now = iso(this.io.now());
    return this.setShot(job, id, (shot) => {
      if (shot.status !== "pending" || shot.owner !== "ipad") return null; // someone else changed it
      shot.status = "running";
      shot.running_since = now;
      shot.heartbeat_at = now;
      shot.worker = CFG.worker;
      return shot;
    }, `ipad: ${id} running`);
  }

  heartbeat(job, id) {
    if (!this.io.Timer) return () => {};
    let chain = Promise.resolve();
    const timer = new this.io.Timer();
    timer.timeInterval = CFG.heartbeatMs;
    timer.repeats = true;
    timer.schedule(() => {
      chain = chain.then(() => this.setShot(job, id, (shot) => {
        if (shot.status !== "running") return null;
        shot.heartbeat_at = iso(this.io.now());
        return shot;
      }, `ipad: ${id} heartbeat`)).catch(() => {});
    });
    return async () => {
      timer.invalidate();
      await chain;
    };
  }

  async refImage(shot, job) {
    const sources = shot.plan.ref_sources || [];
    if (!sources.length) throw new Error("edit keyframe without a reference image");
    const src = sources[0];
    if (src.type === "repo") return this.gh.rawFile(src.path);
    const dep = await this.gh.getFile(shotPath(job, src.shot));
    const key = dep && dep.data.result && dep.data.result.keyframe;
    if (!key) throw new Error(`reference shot ${src.shot} has no image yet`);
    return this.gh.downloadAsset(key.asset_id);
  }

  async keyframe(shot, job, entry) {
    const old = shot.result && shot.result.keyframe;
    if (old && shot.result.seed === shot.seed) {
      return { asset: old, b64: (await this.gh.downloadAsset(old.asset_id)).toBase64String() };
    }
    const kg = shot.plan.keyframe_gen || {};
    const size = genSize(shot);
    const body = Object.assign({}, kg.params || {}, {
      prompt: shot.plan.keyframe.prompt,
      negative_prompt: shot.plan.negative_prompt || "",
      seed: shot.seed,
      width: size.width,
      height: size.height,
    });
    if (kg.model) body.model = kg.model;
    let endpoint = kg.endpoint || "/sdapi/v1/txt2img";
    if (shot.plan.keyframe.mode === "edit") {
      const ref = await this.refImage(shot, job);
      body.init_images = [fitImage(this.io, ref, size.width, size.height).toBase64String()];
      if (body.strength === undefined) body.strength = 0.6;
      endpoint = kg.endpoint || "/sdapi/v1/img2img";
    }
    const images = await this.dt.call(endpoint, body);
    this.reachedDrawThings = true;
    const png = this.io.Data.fromBase64String(images[0]);
    const asset = await this.gh.uploadAsset(await this.clipsRelease(entry), `${shot.id}-${shot.seed}-a${shot.attempts || 0}-key.png`, png, "image/png");
    await this.setShot(job, shot.id, (s) => {
      s.result = { seed: shot.seed, keyframe: asset };
      s.heartbeat_at = iso(this.io.now());
      return s;
    }, `ipad: ${shot.id} keyframe`);
    return { asset, b64: images[0] };
  }

  async clip(shot, keyB64, entry) {
    const gen = shot.gen || {};
    const size = genSize(shot);
    const motion = shot.plan.motion || {};
    const body = Object.assign({}, gen.params || {}, {
      prompt: `${motion.prompt || ""}; camera: ${motion.camera || "fixed camera"}; ${shot.plan.keyframe.prompt}`,
      negative_prompt: shot.plan.negative_prompt || "",
      seed: shot.seed,
      width: size.width,
      height: size.height,
      init_images: [fitImage(this.io, this.io.Data.fromBase64String(keyB64), size.width, size.height).toBase64String()],
    });
    if (gen.model) body.model = gen.model;
    const images = await this.dt.call(gen.endpoint || "/sdapi/v1/img2img", body);
    this.reachedDrawThings = true;
    const base = `${shot.id}-${shot.seed}-a${shot.attempts || 0}`;
    const fps = Number(gen.fps || 16);
    if (images.length === 1) {
      const data = this.io.Data.fromBase64String(images[0]);
      if (!isVideo(this.io, data)) {
        throw new Error("Draw Things returned one still image instead of a clip: no motion, not uploaded");
      }
      const asset = await this.gh.uploadAsset(await this.clipsRelease(entry), `${base}.mp4`, data, "video/mp4");
      return Object.assign(asset, { frames: Number(body.num_frames || 0), fps });
    }
    if (images.length < CFG.minFrames) throw new Error(`only ${images.length} frames came back: not a motion clip`);
    const frames = images.map((b64) => toJpegBase64(this.io, b64));
    const pack = { fps, width: size.width, height: size.height, format: "jpeg", frames };
    const data = this.io.Data.fromString(JSON.stringify(pack));
    const asset = await this.gh.uploadAsset(await this.clipsRelease(entry), `${base}.json`, data, "application/json");
    return Object.assign(asset, { frames: frames.length, fps });
  }

  async runShot(shot, job, entry) {
    const t0 = this.io.now().getTime();
    const stop = this.heartbeat(job, shot.id);
    try {
      const key = await this.keyframe(shot, job, entry);
      const result = { seed: shot.seed, keyframe: key.asset };
      if (shot.kind === "clip") result.clip = await this.clip(shot, key.b64, entry);
      await stop();
      const seconds = Math.round((this.io.now().getTime() - t0) / 100) / 10;
      await this.setShot(job, shot.id, (s) => {
        if (s.status !== "running" || s.seed !== shot.seed) return null; // the cloud moved on meanwhile
        s.status = "done";
        s.result = result;
        s.model_used = (shot.gen && shot.gen.model) || (shot.plan.keyframe_gen && shot.plan.keyframe_gen.model) || null;
        s.seconds_taken = seconds;
        s.heartbeat_at = iso(this.io.now());
        return s;
      }, `ipad: ${shot.id} done`);
      this.done.push(shot.id);
    } catch (err) {
      await stop();
      const down = err instanceof DrawThingsDown;
      await this.setShot(job, shot.id, (s) => {
        if (s.status !== "running") return null;
        s.status = "pending";
        s.running_since = null;
        s.heartbeat_at = null;
        if (!down) s.attempts = Number(s.attempts || 0) + 1;
        s.history = (s.history || []).concat([{ at: iso(this.io.now()), by: "ipad", event: down ? "drawthings_down" : "failed", error: String(err.message || err).slice(0, 300) }]);
        return s;
      }, `ipad: ${shot.id} ${down ? "drawthings down" : "failed"}`).catch(() => {});
      if (down) throw err;
      this.failed.push(`${shot.id}: ${String(err.message || err).slice(0, 120)}`);
    }
  }

  async run() {
    const queueFile = await this.gh.getFile("ipad/queue.json");
    const jobs = (queueFile && queueFile.data.jobs) || [];
    try {
      await this.dt.ping();
      this.reachedDrawThings = true;
    } catch (err) {
      if (err instanceof DrawThingsDown) {
        await this.status("drawthings_down", { error: err.message.slice(0, 300) });
        return "drawthings_down";
      }
      throw err;
    }
    for (const entry of jobs) {
      for (const id of entry.shots || []) {
        if (this.elapsed() > this.budgetMs) break;
        const file = await this.gh.getFile(shotPath(entry.job, id));
        if (!file) continue;
        const shot = file.data;
        if (shot.status !== "pending" || shot.owner !== "ipad") continue;
        let ready = true;
        for (const dep of shot.depends_on || []) {
          const d = await this.gh.getFile(shotPath(entry.job, dep));
          if (!d || d.data.status !== "done") ready = false;
        }
        if (!ready) continue;
        if (this.done.length + this.failed.length > 0 && this.elapsed() + costMs(shot) > this.budgetMs) continue;
        const claimed = await this.claim(entry.job, id);
        if (!claimed) continue;
        try {
          await this.runShot(claimed, entry.job, entry);
        } catch (err) {
          if (err instanceof DrawThingsDown) {
            await this.status("drawthings_down", { error: err.message.slice(0, 300), done: this.done });
            return "drawthings_down";
          }
          throw err;
        }
      }
    }
    await this.status(jobs.length ? "ok" : "idle", { done: this.done, failed: this.failed });
    return "ok";
  }
}

async function main(io) {
  const kc = io.Keychain;
  if (!kc.contains("autopilot_github_token") || !kc.contains("autopilot_repo")) {
    io.log("Missing Keychain entries: run autopilot-setup first (TAB_SETUP.md step 4).");
    return "setup_needed";
  }
  const branch = kc.contains("autopilot_branch") ? kc.get("autopilot_branch") : "main";
  const gh = new GitHub(io, kc.get("autopilot_github_token"), kc.get("autopilot_repo"), branch);
  const worker = new Worker(io, gh, new DrawThings(io));
  try {
    const result = await worker.run();
    io.log(`worker: ${result}; done ${worker.done.join(", ") || "none"}; failed ${worker.failed.join("; ") || "none"}`);
    return result;
  } catch (err) {
    io.log(`worker error: ${err}`);
    try {
      await worker.status("error", { error: String(err.message || err).slice(0, 300) });
    } catch (ignored) {
      // GitHub itself is unreachable: nothing more to do this hour
    }
    return "error";
  }
}

// Scriptable also defines `module.exports` (for importModule), so detect Scriptable FIRST by its own
// `Script` global; otherwise the worker would only export and silently do nothing on the iPad.
// Scriptable's globals are not guaranteed to be properties of globalThis, so pass them explicitly.
// Self-update: after each run, fetch the latest studio-worker.js and probe.js from the repo and overwrite the
// Scriptable scripts if they changed (takes effect on the next hourly wake). Same download as autopilot-setup,
// api.github.com only; a file is written only if it downloaded fully and looks like an autopilot script.
async function selfUpdate() {
  const token = Keychain.get("autopilot_github_token");
  const repo = Keychain.get("autopilot_repo");
  const branch = Keychain.contains("autopilot_branch") ? Keychain.get("autopilot_branch") : "main";
  const here = module.filename;
  const dir = here.substring(0, here.lastIndexOf("/"));
  const fm = here.indexOf("Mobile Documents") >= 0 ? FileManager.iCloud() : FileManager.local();
  const updated = [];
  for (const f of [{ path: "ipad/studio-worker.js", script: "studio-worker" }, { path: "ipad/probe.js", script: "probe" }]) {
    const req = new Request(`https://api.github.com/repos/${repo}/contents/${f.path}?ref=${encodeURIComponent(branch)}`);
    req.headers = {
      Authorization: `Bearer ${token}`,
      Accept: "application/vnd.github.raw+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "studio-autopilot-ipad-selfupdate",
    };
    req.timeoutInterval = 60;
    const text = await req.loadString();
    const status = req.response ? req.response.statusCode : 0;
    if (status !== 200 || !text || text.indexOf("Studio Autopilot") < 0 || text.length < 2000) continue;
    const target = fm.joinPath(dir, `${f.script}.js`);
    let current = "";
    if (fm.fileExists(target)) {
      if (fm.isFileStoredIniCloud(target) && !fm.isFileDownloaded(target)) await fm.downloadFileFromiCloud(target);
      current = fm.readString(target) || "";
    }
    if (current !== text) {
      fm.writeString(target, text);
      updated.push(f.script);
    }
  }
  return updated;
}

if (typeof Script !== "undefined" && typeof Keychain !== "undefined") {
  const scriptableGlobals = { Request, Data, Image, DrawContext, Size, Rect, Keychain, Timer };
  main(makeIO(scriptableGlobals))
    .then(async (result) => {
      try {
        const updated = await selfUpdate();
        if (updated.length) console.log(`self-update: new ${updated.join(", ")} for the next run`);
      } catch (e) {
        console.log(`self-update skipped: ${String(e && e.message ? e.message : e)}`);
      }
      Script.setShortcutOutput(result);
    })
    .catch((err) => {
      console.error(`studio-worker failed: ${String(err && err.message ? err.message : err)}`);
    })
    .then(() => Script.complete());
} else if (typeof module !== "undefined" && module.exports) {
  module.exports = { main, makeIO, Worker, GitHub, DrawThings, DrawThingsDown, CFG, costMs, genSize, runBudgetMs };
}
