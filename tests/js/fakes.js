// Stubs of the Scriptable globals plus a fake GitHub and a fake Draw Things, for node:test.
"use strict";

const crypto = require("node:crypto");

const PNG_MAGIC = Buffer.from([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
const JPEG_MAGIC = Buffer.from([0xff, 0xd8, 0xff]);

function png(seed) {
  return Buffer.concat([PNG_MAGIC, Buffer.from(`fake-png-${seed}-${"x".repeat(40)}`)]);
}

class FakeData {
  constructor(buf) {
    this.buf = Buffer.from(buf);
  }
  static fromString(s) { return new FakeData(Buffer.from(s, "utf8")); }
  static fromBase64String(b) { return new FakeData(Buffer.from(b, "base64")); }
  static fromJPEG(img) { return new FakeData(Buffer.concat([JPEG_MAGIC, img.buf.subarray(8)])); }
  static fromPNG(img) { return new FakeData(img.buf); }
  toBase64String() { return this.buf.toString("base64"); }
  toRawString() { return this.buf.toString("utf8"); }
  getBytes() { return [...this.buf]; }
}

class FakeImage {
  static fromData(data) {
    const b = data.buf;
    if (!(b.subarray(0, 8).equals(PNG_MAGIC) || b.subarray(0, 3).equals(JPEG_MAGIC))) return null;
    return { buf: b, size: { width: 300, height: 400 } };
  }
}

class FakeDrawContext {
  constructor() { this.drawn = []; }
  drawImageInRect(img, rect) { this.drawn.push(rect); }
  getImage() { return { buf: png(`fit-${this.size.width}x${this.size.height}`), size: this.size }; }
}

class Size { constructor(w, h) { this.width = w; this.height = h; } }
class Rect { constructor(x, y, w, h) { Object.assign(this, { x, y, w, h }); } }

class FakeKeychain {
  constructor(values) { this.map = new Map(Object.entries(values || {})); }
  contains(k) { return this.map.has(k); }
  get(k) { return this.map.get(k); }
  set(k, v) { this.map.set(k, v); }
}

class FakeTimer {
  schedule(cb) { this.id = setInterval(cb, this.timeInterval); }
  invalidate() { clearInterval(this.id); }
}

// A fake clock the Draw Things stub advances by the generation time.
class Clock {
  constructor(start) { this.t = start || Date.parse("2026-12-15T02:00:00Z"); }
  now() { return new Date(this.t); }
  advance(s) { this.t += s * 1000; }
}

function sha(text) { return crypto.createHash("sha1").update(text).digest("hex"); }

class FakeGitHub {
  constructor(repo) {
    this.repo = repo;
    this.files = new Map(); // path -> {text, sha}
    this.releases = new Map(); // id -> Map(name -> Buffer)
    this.assetsById = new Map();
    this.nextAsset = 100;
    this.conflictOnce = new Set();
    this.log = [];
  }
  setJSON(path, data) {
    const text = JSON.stringify(data, null, 2);
    this.files.set(path, { text, sha: sha(text) });
  }
  json(path) { const f = this.files.get(path); return f ? JSON.parse(f.text) : null; }
  setRaw(path, buf) { this.files.set(path, { raw: buf, text: buf.toString("base64"), sha: sha(buf.toString("base64")) }); }

  handle(req) {
    const url = new URL(req.url);
    const auth = (req.headers || {}).Authorization;
    const base = `/repos/${this.repo}`;
    if (url.hostname === "objects.example") {
      const id = Number(url.pathname.split("/").pop());
      return { status: 200, body: this.assetsById.get(id).data };
    }
    if (auth !== "Bearer TEST-TOKEN-123") return { status: 401, body: { message: "bad credentials" } };
    if (url.hostname === "uploads.github.com") {
      const id = url.pathname.split("/")[5];
      const name = url.searchParams.get("name");
      const rel = this.releases.get(String(id));
      if (!rel) return { status: 404, body: {} };
      if (rel.has(name)) return { status: 422, body: { errors: [{ code: "already_exists" }] } };
      const data = req.body instanceof FakeData ? req.body.buf : Buffer.from(String(req.body));
      rel.set(name, data);
      const assetId = this.nextAsset++;
      this.assetsById.set(assetId, { name, data });
      return { status: 201, body: { id: assetId, name } };
    }
    const path = url.pathname;
    if (path.startsWith(`${base}/releases/assets/`)) {
      const id = Number(path.split("/").pop());
      if (!this.assetsById.has(id)) return { status: 404, body: {} };
      return { status: 302, location: `https://objects.example/asset/${id}` };
    }
    if (path.startsWith(`${base}/contents/`)) {
      const file = decodeURIComponent(path.slice(`${base}/contents/`.length));
      if (req.method === "GET") {
        const f = this.files.get(file);
        if (!f) return { status: 404, body: { message: "Not Found" } };
        if ((req.headers.Accept || "").includes("raw")) return { status: 200, body: f.raw || Buffer.from(f.text) };
        const content = f.raw ? f.raw.toString("base64") : Buffer.from(f.text).toString("base64");
        return { status: 200, body: { content: content.replace(/(.{60})/g, "$1\n"), sha: f.sha } };
      }
      if (req.method === "PUT") {
        const body = JSON.parse(req.body);
        const old = this.files.get(file);
        if (this.conflictOnce.has(file)) {
          this.conflictOnce.delete(file);
          // the cloud pushed in between: change the file under the worker's feet
          const data = JSON.parse(old.text);
          data.cloud_touch = (data.cloud_touch || 0) + 1;
          this.setJSON(file, data);
          return { status: 409, body: { message: "conflict" } };
        }
        if (old && body.sha !== old.sha) return { status: 409, body: { message: "sha mismatch" } };
        const text = Buffer.from(body.content, "base64").toString("utf8");
        this.files.set(file, { text, sha: sha(text) });
        this.log.push(`${body.message}`);
        return { status: old ? 200 : 201, body: { content: { sha: sha(text) } } };
      }
    }
    return { status: 404, body: { message: `no route ${req.method} ${path}` } };
  }
}

class FakeDrawThings {
  constructor(clock) {
    this.clock = clock;
    this.mode = "ok"; // ok | down | die_on_video | still_video | reject_shift
    this.calls = [];
    this.secondsPerFrame = 12;
  }
  handle(req) {
    if (this.mode === "down") return { error: "Could not connect to the server." };
    const url = new URL(req.url);
    if (req.method === "GET" || !req.method) return { status: 200, body: { model: "selected_model.ckpt", steps: 20 } };
    const body = JSON.parse(req.body);
    this.calls.push({ path: url.pathname, body });
    if (this.mode === "reject_shift" && "shift" in body) return { status: 422, body: { error: "unknown key shift" } };
    const frames = Number(body.num_frames || 0);
    if (frames > 1) {
      if (this.mode === "die_on_video") return { error: "The network connection was lost." };
      this.clock.advance(frames * this.secondsPerFrame);
      if (this.mode === "still_video") return { status: 200, body: { images: [png("still").toString("base64")] } };
      const images = [];
      for (let i = 0; i < frames; i++) images.push(png(`${body.seed}-frame-${i}`).toString("base64"));
      return { status: 200, body: { images } };
    }
    this.clock.advance(60);
    return { status: 200, body: { images: [png(`${url.pathname}-${body.seed}`).toString("base64")] } };
  }
}

function makeRequestClass(router) {
  return class FakeRequest {
    constructor(url) {
      this.url = url;
      this.method = "GET";
      this.headers = {};
      this.response = null;
    }
    async _send() {
      let res = router(this);
      if (res.status === 302) {
        let follow = { url: res.location };
        if (this.onRedirect) follow = this.onRedirect(follow);
        if (!follow) {
          this.response = { statusCode: 302, headers: { Location: res.location } };
          return Buffer.alloc(0);
        }
        res = router({ url: follow.url, method: "GET", headers: {} });
      }
      if (res.error) {
        this.response = null;
        throw new Error(res.error);
      }
      this.response = { statusCode: res.status, headers: res.headers || {} };
      return res.body;
    }
    async loadJSON() {
      const body = await this._send();
      if (Buffer.isBuffer(body)) return JSON.parse(body.toString("utf8"));
      if (typeof body === "string") return JSON.parse(body);
      return body;
    }
    async loadString() {
      const body = await this._send();
      return Buffer.isBuffer(body) ? body.toString("utf8") : typeof body === "string" ? body : JSON.stringify(body);
    }
    async load() {
      const body = await this._send();
      return new FakeData(Buffer.isBuffer(body) ? body : Buffer.from(typeof body === "string" ? body : JSON.stringify(body)));
    }
  };
}

function makeEnv(opts) {
  const options = opts || {};
  const clock = new Clock();
  const gh = new FakeGitHub("owner/studio-autopilot");
  const dt = new FakeDrawThings(clock);
  const logs = [];
  const Request = makeRequestClass((req) => {
    const host = new URL(req.url).hostname;
    if (host === "127.0.0.1") return dt.handle(req);
    return gh.handle(req);
  });
  const keychain = new FakeKeychain(options.keychain === undefined
    ? { autopilot_github_token: "TEST-TOKEN-123", autopilot_repo: "owner/studio-autopilot" }
    : options.keychain);
  const io = {
    Request, Data: FakeData, Image: FakeImage, DrawContext: FakeDrawContext, Size, Rect, Keychain: keychain,
    Timer: null, now: () => clock.now(), log: (m) => logs.push(m), interactive: false,
  };
  return { io, gh, dt, clock, logs };
}

module.exports = { makeEnv, png, FakeData, PNG_MAGIC, JPEG_MAGIC };
