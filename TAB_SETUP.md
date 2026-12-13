# TAB_SETUP — what to do on the iPad (one time, about 1 hour)

> **ഈ ഫയൽ ടാബിലെ Claude-ന് കൊടുക്കുക.** Claude ഓരോ step-ഉം മലയാളത്തിൽ ഒന്നൊന്നായി പറഞ്ഞുതരും.
> Token-ഉം key-ഉം ഒരിക്കലും chat-ൽ paste ചെയ്യരുത്: ഈ ഫയൽ പറയുന്ന box-ൽ മാത്രം.

Everything else is already done from the PC: the code is on GitHub (`Raeeeesss/studio-autopilot`), the free voice
files are on GitHub, and the hourly cloud task "Rocduert Studio Autopilot (hourly)" is already created in claude.ai.
The old daily task that used Google Flow is switched off. Nothing here costs money: never add a card, a trial or a
paid plan anywhere.

---

## For Claude (the assistant reading this file)

You are helping the owner set up their iPad for Studio Autopilot. Rules:

- Talk in Malayalam script, with the English names of buttons and menus exactly as written here.
- Give ONE step at a time and wait until the owner says it is done (or sends a screenshot) before the next step.
- Never ask for, accept or repeat the GitHub token or the Gemini key. If the owner pastes one into the chat, tell
  them to delete that message and make a new token/key (the old one must be deleted on GitHub / AI Studio).
- Never suggest paying, a card, a free trial, a paid plan or a second account.
- Never post, schedule or publish anything, and do not change the code. Only guide these steps.
- If a screen looks different from what is written here (apps change), help the owner find the same setting.

---

## Step 1. Install two free apps (5 min)

From the App Store: **Draw Things** and **Scriptable**. (Shortcuts is already on the iPad.)

## Step 2. Put the setup script into Scriptable (3 min)

1. Open **Scriptable** > tap **+** (new script).
2. Copy the whole code block at the end of this file (**Appendix: autopilot-setup**) and paste it.
3. Tap the script's title at the top and rename it to `autopilot-setup`. Tap **Done**. Do not run it yet.

## Step 3. Make the GitHub token (5 min, in Safari)

1. Safari > **github.com** > sign in > your photo (top right) > **Settings**.
2. Scroll down > **Developer settings** > **Personal access tokens** > **Fine-grained tokens** > **Generate new token**.
3. Fill in:
   - Token name: `autopilot`
   - Expiration: **366 days** (or the longest offered). Put a reminder in Calendar for next year.
   - Repository access: **Only select repositories** > choose **studio-autopilot** and **rocduert-media**.
   - Permissions > Repository permissions > **Contents**: **Read and write**. (Metadata: read-only is added by itself.)
4. **Generate token** > tap the **copy** icon next to the new token (it starts with `github_pat_`).
   GitHub shows it only once, so do Step 4 and Step 5 right now.

## Step 4. Give the token to the iPad (1 min)

1. Open **Scriptable** > tap **autopilot-setup** (it runs).
2. In the box **GitHub token**: paste. Leave the repo box as it is (`Raeeeesss/studio-autopilot`).
3. Tap **Save and install**. It says **Installed** and two new scripts appear: `studio-worker` and `probe`.

(Later, to update these scripts, just run `autopilot-setup` again and leave the token box empty.)

## Step 5. Give the token to the cloud task (5 min, in Safari)

1. Safari > **claude.ai/code** > sign in.
2. Under the message box, tap the **environment** selector (it says **Default**) > the settings/edit icon next to
   **Default**.
3. **Environment variables**: add this line (type the name, then paste the token after `=`, no spaces):

       AUTOPILOT_GITHUB_TOKEN=paste-the-token-here

4. **Network access**: choose **Full**. (The cloud needs it to read documentation websites for research and to
   upload the finished videos to GitHub. The first test run on 2026-12-13 could not open MDN or web.dev with the
   default "Limited" setting.)
5. **Save changes**.

## Step 6. The free Gemini key for natural Malayalam voices (5 min, in Safari)

1. Safari > **aistudio.google.com/apikey** > sign in with your Google account.
2. **Create API key** (choose any project, or let it make one). Copy the key.
   Never click anything about billing, upgrading or a paid tier: the free tier is enough.
3. Back to **claude.ai/code** > environment **Default** > edit > Environment variables > add a second line:

       GEMINI_API_KEY=paste-the-key-here

4. **Save changes**.

## Step 7. Download the models in Draw Things (30-60 min, on Wi-Fi, iPad on charger)

Open **Draw Things** > tap the model name > download these (all free, business use allowed):

| What it does | Model in Draw Things |
|---|---|
| Realistic video, normal shots | **Wan 2.2 TI2V 5B** |
| Realistic video, the best shots | **Wan 2.2 I2V A14B** (skip it if the iPad says it has too little memory) |
| Realistic pictures | **FLUX.1 [schnell]** |
| Same face in every shot | **Qwen Image Edit 2509** |

If Draw Things offers a smaller version of a model (names with `q8p` or `q6p`), take that one.
Do NOT download FLUX.1 [dev], FLUX.1 Kontext [dev] or anything that says "non-commercial".

## Step 8. Switch on the Draw Things API server (2 min)

Draw Things > **Settings** > **API Server** > turn it **On**: Protocol **HTTP**, Port **7860**.
If there is an option like "only this device" or "localhost", choose it (never share it on the network).

## Step 9. Split View (2 min)

1. Open **Draw Things**.
2. Tap the three dots (**···**) at the top of the screen > **Split View** > choose **Scriptable**.
3. Both apps are now side by side. Leave them like this. (With Stage Manager: put both in the same stage.)

## Step 10. Run the probe once (10-30 min)

In Scriptable (inside the Split View) tap **probe** > type the model names if it asks (or leave a box empty to use the
model selected in Draw Things) > **Probe**. Wait until it shows the summary:

- `REAL MOTION CONFIRMED: YES` = ready. The autopilot starts making videos.
- `NO` = Draw Things did not give real moving video. Update Draw Things, check the models from Step 7, run `probe`
  again. (The autopilot never fakes motion with a still picture or a zoom.)

## Step 11. The night automations (10 min)

The iPad works at night, one run per hour. iPadOS has no "every hour" switch, so make one automation per hour
(for example 22:05, 23:05, 00:05, 01:05, 02:05, 03:05, 04:05, 05:05, 06:05, 07:05):

1. **Shortcuts** > **Automation** > **+** > **Time of Day** > pick the time > **Daily** > **Run Immediately**
   > turn **Notify When Run** off > **Next**.
2. **New Blank Automation** > add these actions:
   1. **Open App** > Draw Things
   2. **Wait** > 10 seconds
   3. **Run Script** (Scriptable) > `studio-worker` > turn **Run In App** on
3. **Done**. For the other hours: long-press the automation > **Duplicate** > change only the time.

## Every night (30 seconds)

- iPad on the charger, Wi-Fi on, Low Power Mode off.
- Draw Things and Scriptable open together in Split View.
- Settings > Display & Brightness > **Auto-Lock: Never** (a locked iPad cannot work).

## The emails you will get (Gmail)

1. **Voice test** (once): Malayalam samples G1-G8 (Gemini, most natural) and A1-A8 (offline). Listen, then reply
   with ONE line that gives a voice to each person, for example:

       VOICES Arjun=G4 Raghavan=G8 Sreedevi=G7 Fathima=G3 Narrator=G2

2. **Every day: "APPROVE? ..."** with the video link. Watch it, then reply with one line:
   - `APPROVE 2026-12-15` = it is posted at the planned time.
   - `REGEN 2026-12-15 what to change` = it makes a new version.
   - `REJECT 2026-12-15` = nothing is posted that day.

Nothing is ever posted without your APPROVE.

## Optional: your own face frames for the story characters

The story characters (Arjun, Raghavan, Sreedevi, Fathima) get realistic faces made on the iPad from the series
bible, and the same face is kept for every later part. Frames from the Part 1/2 videos carry the Google Flow
watermark, and a watermark is never cropped or covered, so they are not used. If you ever have a frame with no
watermark at all, see `ipad/extract_refs.md`.

---

## Appendix: autopilot-setup

Copy everything inside the box (from the first `//` line to `Script.complete();`) into the Scriptable script of Step 2.

```js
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
```
