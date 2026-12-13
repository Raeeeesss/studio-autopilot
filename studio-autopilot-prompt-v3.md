# Claude Code prompt v3: Studio Autopilot — iPad + Claude Cloud, real animation only

Paste everything below the line into Claude Code, opened in the root folder of my existing `studio` project. Put `VIDEO_PLAYBOOK.md` and `ROCDUERT_CONTEXT.md` in the project root before running. The laptop is used **only to build and set up**. Daily runs must work with the laptop off.

---

You are working in my existing project **studio** (a local MCP server I use from Claude Desktop on Windows, with voice generation and video assembly). Read the whole codebase first and reuse its voice/script/assembly logic where possible. Read `VIDEO_PLAYBOOK.md` fully — it is the creative rulebook and the pipeline must enforce it. Read `ROCDUERT_CONTEXT.md` fully — it holds my company details, brand colours, standing rules, posting tools and the active story series; **where it differs from this prompt or the playbook, ROCDUERT_CONTEXT.md wins.** Copy both files into the new repo and make the playbook gate hash both.

## The problem

I want one finished, quality-checked, **truly animated** video every day, without my laptop being on. Devices:
- **iPad Pro M4, 16 GB RAM** with **Draw Things** (local image models, image editing models like Qwen Image Edit, Wan 2.2 video models, LoRAs, HTTP API server on port 7860). On charger + home Wi-Fi at night, often also in the day.
- **Claude scheduled tasks** run in Anthropic's cloud (Linux, Python, ffmpeg, git/GitHub, web search; most other sites blocked from its shell; connectors available: Gmail, Buffer, social analytics). No laptop needed.
- Laptop: only for building today.

iPadOS can't run a server or ffmpeg in the background, so the system has two halves that talk **only through a private GitHub repo**:

```
CLOUD BRAIN (Claude scheduled task, hourly)              iPAD MUSCLE (Shortcuts + Scriptable, hourly)
playbook → research → script → shot list → job.json  ──►  pull job → Draw Things (localhost) → keyframes → Wan clips
edit/finish ← voice ← pull clips                      ◄──  push clips + timings
QA → (bad shots back to iPad) → approval email → publish → analytics → learnings
```

Both halves are **stateless runners**: read state from the repo, do the next pending step, commit, exit. Hourly re-runs = automatic resume after usage limits, network loss, crashes, iPad sleep. Nobody ever types "continue".

## Hard rules

1. **Real animation only.** Every shot in the final video must be a real generated motion clip. **Ken Burns / image + zoom / slideshow / frozen frames are forbidden everywhere in the code — no fallback may produce them.** Add a QA check that fails any shot whose frame-to-frame motion is below a threshold (use ffmpeg `freezedetect` + mean frame difference) unless the shot is marked `hold` and ≤ 1.0 s.
2. Zero money: no paid API, no card, no paid GPU. Modal free credits are an optional fallback, only when remaining credit is confirmed; never add billing.
3. No secrets in code or git history. Cloud tokens via the scheduled-task environment / a secrets file outside the repo; iPad GitHub token in Scriptable Keychain; **fine-grained PAT, this repo only, Contents read/write**.
4. Draw Things calls only to `127.0.0.1` / `localhost` from the iPad.
5. Never publish without my approval of that exact file (SHA-256 match).
6. Never call a video complete unless it passed QA (playbook section 9); the approval email includes the QA report.
7. No copyrighted characters, logos, or real people's faces.
8. **Playbook gate:** the pipeline refuses to leave RESEARCH unless `state.json` has `playbook_read` = sha256 of `VIDEO_PLAYBOOK.md` and of `playbook/learnings.md` for this run, plus the pre-generation checklist (playbook section 11) fully ticked.

## Part A — Repo `studio-autopilot` (private)

```
studio-autopilot/
  VIDEO_PLAYBOOK.md
  playbook/learnings.md       # grows from analytics
  playbook/brand.json         # colours, fonts, logo path, website
  pipeline/                   # Python 3.11, run by the cloud task
  ipad/                       # Scriptable JS + Shortcuts guide + probe
  assets/audio/               # royalty-free music + SFX (I add these)
  assets/luts/  assets/fonts/
  voices/                     # open TTS model files (<100 MB each) or via GitHub Releases
  series/<name>/bible.json  refs/  episodes/<n>/recap.json
  topics.json                 # my queue + rotation settings
  jobs/<YYYY-MM-DD>/          # state.json, job.json, shots/<id>.json, research/, renders/, qa/
  CLOUD_TASK_PROMPT.md
  SETUP.md
```

Final videos/previews go to **GitHub Releases** (tag `job-YYYY-MM-DD`), not git history. Per-job clips are pruned after 14 days (`pipeline/prune.py`).

### State machine

Stages: `PLAYBOOK → TYPE_PICK → RESEARCH → SCRIPT → SHOTLIST → REFS → WAIT_IPAD → VOICE → EDIT → QA → AWAITING_APPROVAL → PUBLISHING → DONE → ANALYTICS(later)`

- One JSON file per shot (`shots/<id>.json`) so cloud and iPad never overwrite each other. Fields: status, owner, attempts, seed history, model used, seconds taken, QA notes.
- `running` older than 50 min = crashed → pending.
- Each run: `git pull --rebase` → do its own next steps → commit → push; on conflict pull-rebase and retry.
- Job day = 22:00 IST → next 22:00 IST. New job created at the first cloud run after 21:30.

## Part B — Cloud pipeline (`pipeline/`)

Entry: `python -m pipeline.run` (idempotent, exits within ~40 min after saving progress). LLM work is done by the Claude session itself: `python -m pipeline.run --next-llm-task` prints the exact task + JSON schema; Claude does it; `--validate` checks it.

1. **PLAYBOOK** — Claude reads `VIDEO_PLAYBOOK.md` + `learnings.md`; pipeline records hashes.
2. **TYPE_PICK** — rotation from playbook section 1 + `topics.json`. Never the same type two days running; never the same product within 7 days; `brand` videos never name products; `story` continues the active series.
3. **RESEARCH** — Claude with web search: ≥ 5 reliable sources with URLs for facts; plus a "craft research" section: at least 3 strong existing videos of the same type and what they do (hook archetype, pace, shot types, structure, climax). No invented facts or stats. For `story`: research real places/jobs/eras so the world feels real; read `series/<name>/` bible + all previous `recap.json`.
4. **SCRIPT** — follows the type's framework in playbook section 4. Hook archetype named, ≤ 12 words before 3 s, re-hook at 25–35 s, climax = visual peak.
5. **SHOTLIST** — per shot: id, beat, duration in edit, generation length (frames 4n+1), keyframe prompt, motion prompt (one motion + one camera move), negative prompt, model tier (`hero` = Wan 2.2 A14B I2V, `standard` = Wan 2.2 TI2V-5B), character refs, on-screen text (added in finishing, never inside generated images). Re-plan risky actions per playbook section 6.
6. **REFS** — for new characters: create reference-sheet jobs for the iPad first; later keyframes are made by image-editing from refs.
7. **WAIT_IPAD** — monitor progress, run the deadline ladder.
8. **VOICE** — free open TTS on CPU in the cloud (Piper/Kokoro class; port my studio voice code if pure Python). Models only from this repo / its Releases. Word timestamps for captions. Voice style per type (energetic for skill, warm for brand, cinematic for story).
9. **EDIT** — ffmpeg finishing per playbook section 8: pace map, J/L cuts, cut on motion, SFX + music ducking −12 dB, music swell at climax, word-level captions in brand font, LUT grade, upscale, 24/30 fps, ≤ 2 s end card. Vertical 1080×1920. Produce a 45–60 s Reel cut, plus a full cut (≤ ~110 s) when the story is longer. Screens/UI/text are rendered overlays, never generated. Also render the custom thumbnail (film-poster style, brand palette only) and write the English captions + hashtags + both links per ROCDUERT_CONTEXT.md.
10. **QA** — playbook section 9: technical checks + Claude visual review (1 fps contact sheets + the hook at full frame rate as a separate sheet) + the real-motion check. Fail → only bad shots go back to the iPad (new seed → simpler motion → new angle), re-edit, re-QA. No limit on loops except the deadline ladder.
11. **AWAITING_APPROVAL** — final + preview to a private GitHub Release; email me via the Gmail connector: title, description, hashtags, type, hook archetype, QA scores, link. I reply `APPROVE <date>`, `REGEN <date> <note>`, or `REJECT <date>`. Check Gmail every run. Never auto-post. Reminders max 09:00 and 18:00.
12. **PUBLISHING** — follow ROCDUERT_CONTEXT.md section 3 rule 11: Metricool (Instagram, Facebook Page, Threads, YouTube) and/or Windsor.ai, Buffer for the LinkedIn Company Page; free plans only. Host the approved original-quality file temporarily in my public repo `Raeeeesss/rocduert-media` on a temporary branch, post, then delete that branch/file right after posting. SHA-256 check before posting. Attach the custom thumbnail. Post the 45–60 s Reel cut to Instagram/Facebook/Threads/LinkedIn and the full cut to YouTube when both exist. If a tool can't take the file → email me the download link, mark `NEEDS_MANUAL_UPLOAD`.
13. **ANALYTICS** — 48 h and 7 days after posting, pull retention stats via the available analytics connector (3 s hold, 30 s hold, average % viewed, drop points). Write concrete findings + one rule change into `playbook/learnings.md`.

### Deadline ladder (real animation is never compromised)

`pipeline/deadline.py` uses measured iPad seconds-per-clip:
1. **Normal:** hero shots on A14B, rest on TI2V-5B.
2. **Behind schedule (predicted finish > deadline − 6 h):** move remaining `standard` shots to the fastest real-motion setup available on the iPad (TI2V-5B with speed LoRA, fewer steps, 49 frames), and re-plan the script to fewer, longer shots (fewer generations, still real motion). Hero shots keep quality.
3. **iPad unreachable > 3 h or still behind at deadline − 4 h:** Modal free-credit fallback for remaining clips — only if credits confirmed.
4. **Still impossible:** do NOT fake it. Keep working past the deadline, email me "Video will be late: <reason>, ETA", and finish as soon as the iPad is back. Tomorrow's job starts only after today's is delivered (queue them; never two active jobs on the iPad at once).
Log every escalation; include it in the approval email.

## Part C — iPad side (`ipad/`)

### C1. `ipad/studio-worker.js` (Scriptable, free app)
- GitHub token + repo from Keychain (ask once, save).
- Fetch pending shots owned by `ipad` for the active job.
- For each: mark running (commit) → generate with Draw Things at `http://127.0.0.1:7860`:
  - reference sheets and keyframes: `/sdapi/v1/txt2img`; consistency edits from refs: `/sdapi/v1/img2img` with the configured image-edit model (Qwen Image Edit);
  - motion clip: image-to-video with the Wan model given by the shot's tier, using the capabilities discovered by the probe (C3);
  - upload results (frames zip or video file, keyframe, seed, timings) via GitHub contents API; mark done.
- Health checks + backoff; if Draw Things is down write `ipad_status: drawthings_down` and exit cleanly.
- Stop after ~25 min and exit cleanly; the next hourly run continues.
- One file, no external libraries, well commented.

### C2. `ipad/SHORTCUTS_SETUP.md`
Simple step-by-step for the Shortcuts app: Personal Automations **Time of Day** every hour (I choose which hours; default all 24), **Run Immediately**, notifications off. Actions: Open App *Draw Things* → Wait 10 s → Run Script *studio-worker* (Scriptable, Run in App ON). Explain Split View / Stage Manager so Draw Things and Scriptable both stay visible and active. Night checklist: charger, Wi-Fi, Auto-Lock Never, Low Power Mode off, Draw Things → Settings → API Server → Start, Focus mode that allows automations. Also list which Draw Things models/LoRAs to download (image model, Qwen Image Edit, Wan 2.2 A14B I2V, Wan 2.2 TI2V-5B, speed LoRA if available) and recommended settings.

### C3. `ipad/probe.js`
Tests via the API: list models, one tiny image, one tiny image-edit, one tiny Wan I2V on each installed Wan model (few frames, 480p). Writes `ipad/capabilities.json` (what works, endpoint + params that worked, seconds per frame). **If Wan video does not work through the HTTP API, the probe must try every documented alternative it can find (other endpoints, gRPC, Draw Things scripting/JavaScript, Shortcuts actions) and report exactly what works.** The pipeline must not start a job until `capabilities.json` confirms a working real-motion path (iPad or Modal).

## Part D — `CLOUD_TASK_PROMPT.md`

Write the exact standalone prompt for an **hourly** Claude scheduled task:
1. Clone/pull `studio-autopilot`.
2. Read `VIDEO_PLAYBOOK.md` and `playbook/learnings.md` completely before anything else.
3. Loop: `python -m pipeline.run --next-llm-task` → do the task (web search, writing, viewing contact sheets) → `--validate`, until no LLM task is pending.
4. `python -m pipeline.run` for non-LLM steps.
5. Gmail: handle my APPROVE / REGEN / REJECT replies.
6. Buffer: publish approved videos.
7. Analytics connector: pull stats for posted videos due for review; update learnings.
8. Commit + push. Exit. Never ask questions; record errors in state and exit (next hour retries).
9. Nothing to do → exit in under a minute.

`SETUP.md` explains creating that hourly scheduled task in Claude and which connectors it needs.

## Part E — Studio MCP changes (laptop, optional use)

Add tools that read/write the same repo: `autopilot_status`, `autopilot_add_topic`, `autopilot_set_rotation`, `autopilot_qa_report`, `autopilot_approve`, `autopilot_reject`, `autopilot_series_import`. Pre-import the active series from ROCDUERT_CONTEXT.md section 4 yourself: create `series/onnara-lakshathinte-swapnam/bible.json` (characters with locked descriptions, sets, camera, grade, continuity, allowed technical claims), `episodes/01/recap.json`, `episodes/02/recap.json`, `episodes/03/script.json` (Part 3 as summarised there) and `episodes/04/outline.json`, and set the series' next episode to 3. Add `ipad/extract_refs.md` telling me how to export clean face frames of the four characters from my Part 1/2 videos into `refs/`. Remove every Google Flow integration and list what you removed.

Also add to the probe (C3): test any speech-to-video / lip-sync model installed in Draw Things, and record the result; add a `voice_test` command in the cloud pipeline that renders the Part 3 Malayalam lines with the chosen free, commercially usable TTS voices and emails me the samples for approval before the first dialogue episode.

## Part F — Tests

- Unit: state resume after crash, per-shot merges, rotation rules, deadline ladder (never produces Ken Burns), QA parsers incl. real-motion check, Gmail reply parser, playbook gate.
- `--simulate`: iPad offline 6 h, Draw Things crash mid-clip, usage-limit gaps, failed QA loops → proves a QA-passed, real-motion video is produced, or a correct "late" email if impossible.
- `--dry-run`: 15-second end-to-end with tiny placeholder clips.
- Run all tests yourself; fix until green.

## Deliverables

1. Files created/changed (short list).
2. `SETUP.md` in simple English: private repo, fine-grained token, Scriptable + scripts, Shortcuts automations, Draw Things models, run `probe.js`, create the Claude scheduled task, fill `topics.json` and `brand.json`, import my existing story series (parts 1–2).
3. Known limitations.

Write complete files, not partial snippets. Don't ask me questions unless truly blocked; choose sensible defaults and list them.
