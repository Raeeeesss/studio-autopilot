// Studio Autopilot test: GitHub may serve a stale file (old sha) right after a write; update() must still succeed.
const test = require("node:test");
const assert = require("node:assert");
const crypto = require("crypto");
const { GitHub } = require("../../ipad/studio-worker.js");

function makeIO() {
  let file = { text: JSON.stringify({ n: 0 }), sha: "s0" };
  let prev = null; // what a stale GET returns
  let staleReads = 0;
  class Req {
    constructor(url) { this.url = url; this.headers = {}; }
    async loadJSON() {
      const u = new URL(this.url);
      if (this.method === "GET") {
        const f = staleReads > 0 && prev ? prev : file;
        if (staleReads > 0) staleReads--;
        this.response = { statusCode: 200 };
        return { content: Buffer.from(f.text).toString("base64"), sha: f.sha };
      }
      const body = JSON.parse(this.body);
      if (body.sha !== file.sha) { this.response = { statusCode: 409 }; return { message: "conflict" }; }
      prev = file;
      const text = Buffer.from(body.content, "base64").toString();
      file = { text, sha: crypto.createHash("sha1").update(text).digest("hex") };
      staleReads = 5; // the next 5 GETs still show the old version
      this.response = { statusCode: 200 };
      return { content: { sha: file.sha } };
    }
  }
  const Data = {
    fromBase64String: (b) => ({ toRawString: () => Buffer.from(b, "base64").toString() }),
    fromString: (t) => ({ toBase64String: () => Buffer.from(t).toString("base64") }),
  };
  return { io: { Request: Req, Data, Timer: null, now: () => new Date(), log: () => {} }, get: () => JSON.parse(file.text) };
}

test("update survives stale reads after its own write", async () => {
  const { io, get } = makeIO();
  const gh = new GitHub(io, "t", "o/r", "main");
  await gh.update("x.json", (d) => ({ n: d.n + 1 }), "one");
  await gh.update("x.json", (d) => ({ n: d.n + 1 }), "two");
  await gh.update("x.json", (d) => ({ n: d.n + 1 }), "three");
  assert.deepStrictEqual(get(), { n: 3 });
});
