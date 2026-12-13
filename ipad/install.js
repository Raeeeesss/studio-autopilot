// Studio Autopilot: ONE-TIME SETUP for Scriptable (and the updater: run it again to get new script versions).
//
// Paste this whole file into a new Scriptable script named "autopilot-setup" and run it.
// 1. It asks for the GitHub token ONCE and keeps it only in this iPad's Keychain (never in a file or the repo).
// 2. It downloads ipad/studio-worker.js and ipad/probe.js from the private repo and saves them as the Scriptable
//    scripts "studio-worker" and "probe" (replacing older versions).
// Network: api.github.com only. No other site, no Draw Things call, nothing is posted anywhere.

const REPO_DEFAULT = "Raeeeesss/studio-autopilot";
const FILES = [
  { path: "ipad/studio-worker.js", script: "studio-worker" },
  { path: "ipad/probe.js", script: "probe" },
];

async function say(title, message) {
  const a = new Alert();
  a.title = title;
  a.message = message;
  a.addAction("OK");
  await a.present();
}

async function askToken() {
  const have = Keychain.contains("autopilot_github_token");
  const a = new Alert();
  a.title = "Studio Autopilot setup";
  a.message = have
    ? "A GitHub token is already saved. Leave the box empty to keep it, or paste a new one."
    : "Paste the GitHub token (it starts with github_pat_). It is stored only in this iPad's Keychain.";
  a.addSecureTextField("GitHub token", "");
  a.addTextField("repo (owner/name)", Keychain.contains("autopilot_repo") ? Keychain.get("autopilot_repo") : REPO_DEFAULT);
  a.addAction("Save and install");
  a.addCancelAction("Cancel");
  if ((await a.present()) !== 0) return false;
  const token = a.textFieldValue(0).trim();
  const repo = a.textFieldValue(1).trim() || REPO_DEFAULT;
  if (!token && !have) {
    await say("No token", "Nothing was saved. Run autopilot-setup again and paste the token.");
    return false;
  }
  if (token) Keychain.set("autopilot_github_token", token);
  Keychain.set("autopilot_repo", repo);
  return true;
}

async function download(path) {
  const token = Keychain.get("autopilot_github_token");
  const repo = Keychain.get("autopilot_repo");
  const branch = Keychain.contains("autopilot_branch") ? Keychain.get("autopilot_branch") : "main";
  const req = new Request(`https://api.github.com/repos/${repo}/contents/${path}?ref=${encodeURIComponent(branch)}`);
  req.headers = {
    Authorization: `Bearer ${token}`,
    Accept: "application/vnd.github.raw+json",
    "X-GitHub-Api-Version": "2022-11-28",
    "User-Agent": "studio-autopilot-ipad-setup",
  };
  req.timeoutInterval = 60;
  const text = await req.loadString();
  const status = req.response ? req.response.statusCode : 0;
  if (status !== 200) {
    if (status === 401 || status === 403) throw new Error("GitHub refused the token (check that it has Contents: Read and write on studio-autopilot).");
    if (status === 404) throw new Error(`Not found: ${repo} / ${path} (check the repo name and the token's repository access).`);
    throw new Error(`GitHub answered ${status} for ${path}.`);
  }
  if (!text || text.indexOf("Studio Autopilot") < 0) throw new Error(`${path} did not look like an autopilot script.`);
  return text;
}

function scriptsFolder() {
  // Scriptable keeps scripts next to this one (iCloud Drive/Scriptable or "On My iPad"/Scriptable)
  const here = module.filename;
  const dir = here.substring(0, here.lastIndexOf("/"));
  const fm = here.indexOf("Mobile Documents") >= 0 ? FileManager.iCloud() : FileManager.local();
  return { fm, dir };
}

async function main() {
  if (!(await askToken())) return;
  const { fm, dir } = scriptsFolder();
  const done = [];
  for (const f of FILES) {
    const code = await download(f.path);
    fm.writeString(fm.joinPath(dir, `${f.script}.js`), code);
    done.push(f.script);
  }
  await say(
    "Installed",
    `Saved: ${done.join(", ")}.\n\nNext: open Draw Things and Scriptable side by side (Split View), then run "probe" once.`
  );
}

try {
  await main();
} catch (e) {
  await say("Setup problem", String(e && e.message ? e.message : e));
}
Script.complete();
