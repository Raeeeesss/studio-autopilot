# DECISIONS — Studio Autopilot v3

Why things are the way they are. Each entry: the decision, the reason, and (for outside providers) the licence or
terms checked, with a short quote and the page it came from. "Checked" = read on 2026-12-13 during the build.

---

## Architecture

**D-ARCH-1. GitHub is the only link between the cloud brain and the iPad.**
JSON state (jobs, shots, queue, status) lives in git; pictures and clips travel as GitHub Release assets
(draft release `clips-<date>`, final release `job-<date>`; voice model files in `voices-v1` or, since 2026-12-13, the
hidden git ref `refs/voices/v1`, which a normal clone does not download). Git history stays small and
clips older than 14 days are pruned (`pipeline/prune.py`).

**D-ARCH-2. One JSON file per shot, merged field by field.**
The iPad and the cloud both write shot files, so `pipeline/shotmerge.py` merges them (status order, attempts =
max, history = union). A shot "running" for more than 50 minutes goes back to `pending` (the iPad crashed or slept).

**D-ARCH-3. Clips arrive as "frame packs".**
Scriptable cannot encode video, so when Draw Things returns separate frames the worker uploads them as one JSON file
of JPEG frames; the cloud turns them into an mp4 with ffmpeg. JPEG frames are full-range, so every encode forces
TV range (`out_range=tv`, `-color_range tv`); without this, technical QA failed with `yuvj420p`.

**D-ARCH-4. The LLM work is a queue of small tasks.**
`python -m pipeline.run --next-llm-task` prints one task (prompt + where to write the JSON answer + the command to
run after). The hourly cloud task does them one by one. One open LLM task per job; tasks survive a usage limit
because everything is in files.

**D-ARCH-5. Emails go through an outbox with keys.**
Every email has a key; a key that was already sent is never sent again (`state.notices`). This stopped the
email repeats seen while building.

## Hard rules, how they are enforced

**D-RULE-1. Real animation only.** Each clip is measured before use: ffmpeg `freezedetect` (-50 dB, 1.0 s) and
the mean frame difference (`tblend=difference` + `signalstats`, minimum 0.6 on a 0-255 scale, and no more than half
of the frame pairs near-still). Only a planned hold of at most 1.0 s is exempt. The final cut is measured again.
The end card is animated too (drifting glow, light sweep, particles: mean difference 1.5-1.9, no freeze).
No zoompan / Ken Burns code exists anywhere (a test greps for it). The deadline ladder never "fixes" lateness with
still images.

**D-RULE-2. Zero money.** No card, no paid plan, no paid API. Modal (deadline level 3) is never switched on by the
code (`modal_ready` is always False) because using it needs the owner to confirm free credit first.

**D-RULE-3. No secrets in git.** The iPad token sits in the Scriptable Keychain; the cloud token is an environment
variable of the cloud environment. Git error messages are cleaned of tokens (also the base64 form).

**D-RULE-4. Publish only after approval with a SHA-256 match.** The approval email lists the SHA-256 of every
file. Before hosting, every file is hashed again; a mismatch withdraws the approval, nothing is posted, and the
job goes back to EDIT for a new render and a new approval (tested in `--simulate sha_mismatch_blocks_publishing`).

**D-RULE-5. Playbook gate.** Each cloud session must prove it read `VIDEO_PLAYBOOK.md`, `playbook/learnings.md`
and `ROCDUERT_CONTEXT.md` (hashes + quotes from sections the session picks) before it may write research or a script.

**D-RULE-6. No copyrighted characters or real people.** Every LLM task carries the rule ("No real people,
copyrighted characters, logos or watermarks."). Picture and motion prompts (shot list, re-plan, new angle) are also
checked against a word list (`textcheck.LIKENESS_WORDS`: look-alike phrases, well-known actors and politicians,
studios and franchises); a hit sends the task back. A word list cannot know every name, so the owner watching the video before APPROVE
is the last check. Series characters are the owner's own original characters.

## Deadline ladder

**D-DEAD-1. Job day = 22:00 to 22:00 IST.** A new job is made after 21:30 IST for the next day; the deadline is
22:00 IST of the job date.

**D-DEAD-2. Ladder levels.** 1 normal. 2 speed up (fewer steps, fast tier) and re-plan to fewer, longer shots.
3 Modal, only if credit is confirmed (never automatic, see D-RULE-2). 4 wait for the iPad and send an honest
"video will be late" email with an ETA.

**D-DEAD-3. Honest ETA.** The iPad only works about 25 minutes per hourly run, so its remaining compute time is
divided by 25/60, plus 1.5 h for voice, edit and QA. After an ETA is missed, the next ETA stretches the remaining
time (x2, x3 ...) and is rounded up to a full hour.

**D-DEAD-4. Late emails are rare.** First email when the deadline is at risk. Then: while nothing changes (iPad
still away) at most one email per 12 hours; when the iPad is back, a new email only if the ETA moved 3 h or more
later, or the promised ETA has passed. A job blocked on the owner gets one late email per problem.

## Voices

**D-VOICE-1. Malayalam narration: IMaSC Piper voice (`ml-multi-low`, 8 speakers).**
- Model licence, checked at https://thennal.net/projects/malayalam_tts : "The model is released under the
  Apache 2.0 License."
- Training data licence, checked at https://huggingface.co/datasets/thennal/IMaSC : "The corpus is made available
  under the Creative Commons license (CC BY-SA 4.0)".
- Business use of the audio: allowed (Apache 2.0 model). Credit line kept in LICENSES.md.
- Quality is "low" (16 kHz). ROCDUERT_CONTEXT says Malayalam voices need the owner's approval by ear, so nothing is
  used until the owner answers the voice-test email (`VOICES Arjun=A3 ...`).
- The other Malayalam Piper voices (`ml_IN-*` from the Piper voice list) are NOT used: their licence could not
  be confirmed.

**D-VOICE-2. English narration: Kokoro.**
- Weights, checked at https://huggingface.co/hexgrad/Kokoro-82M : "With Apache-licensed weights, Kokoro can be
  deployed anywhere from production environments to personal projects."
- Runtime package, checked at https://github.com/thewh1teagle/kokoro-onnx : "kokoro-onnx: MIT" and "kokoro model:
  Apache 2.0".

**D-VOICE-3. piper-tts package is GPL-3.0** (https://github.com/OHF-Voice/piper1-gpl, licence "GPL-3.0 license").
It is installed from PyPI and run as a tool; this repo does not copy or ship its code. The GPL covers the program,
not the audio it makes. If this repo is ever made public or shipped to others, keep piper-tts as a separate install.

**D-VOICE-4. Gemini TTS is ON for Malayalam (owner, 2026-12-13: "realistic voice").** The most natural free
Malayalam voice found (studio-mcp D-082 compared IMaSC, svara-TTS, IndicF5, Sarvam, MMS). Checked 2026-12-13 on
aistudio.google.com/docs (the ai.google.dev pages redirect there):
- Speech page, supported-languages table for `gemini-3.8-flash-tts`: "| Malayalam | ✔ | ✔ |"; 30 prebuilt voices;
  the REST call is `POST https://generativelanguage.googleapis.com/v1beta/interactions` (the shape in
  `pipeline/voice/backends.py`), answer "complete WAV (audio/wav) audio with a RIFF header (24 kHz, mono, 16-bit
  signed little-endian PCM)".
- Pricing page: `gemini-3.8-flash-tts` Standard input and output "Free of charge" on the Free tier (this part of the
  page was read through a summary, not word for word).
- Terms (effective March 23, 2026): "for developers building with Google AI models for professional or business
  purposes, not for consumer use"; "Google won't claim ownership over that content"; on unpaid use "Google uses the
  content you submit to the Services and any generated responses" and "human reviewers may read, annotate, and
  process your API input and output". Only script lines (fictional) are sent, never personal data.
- Business use of the audio: allowed. No AI-disclosure or watermark rule found on these pages; every caption says
  "AI-generated visuals" anyway.
- Free-tier rate limits for TTS are not published. So: the voice test reads all its lines in ONE request per voice;
  every line is kept as `voice-<key>.wav` on the job's draft Release and never requested twice; an HTTP 429 is
  `VoiceRateLimited` = "continue in a later hour" (no crash count, never a paid tier, never another account).
- Needs `GEMINI_API_KEY` in the cloud environment (TAB_SETUP step 6). Without it the G voices are listed as
  skipped and the offline IMaSC voices (A1-A8) still work. `voice.gemini_enabled: false` turns it off.
- The script's `delivery` note of each line ("worried, low voice") is passed as the speaking style.
- A "Narrator" voice is picked in the same voice test, for Malayalam narration in skill/product/brand videos.
  Until it exists, research for those videos must use English (`en`).

## Look

**D-LOOK-1. Realistic live-action video only (owner, 2026-12-13).** VIDEO_PLAYBOOK "Style per type" now says
photorealistic for every type. Code enforces it: every keyframe prompt sent to the iPad ends with
`textcheck.REALISM_KEYFRAME` ("photorealistic live-action film still, lifelike original fictional people, natural
skin texture ...") and every motion prompt with `REALISM_MOTION`; the negative baseline adds "cartoon, anime, 3d
render, cgi, illustration, painting, plastic skin, doll face, oversaturated"; prompts asking for a drawn, animated
or rendered look (`textcheck.STYLIZED_WORDS`) are sent back to the LLM (shot list, re-plan, new angle).

## Video and picture models (run on the iPad by Draw Things)

All checked on the Hugging Face model cards. Business use of outputs: allowed for all of these.

| Model | Use | Licence | Quote |
|---|---|---|---|
| Wan 2.2 TI2V 5B | standard clips | Apache-2.0 | "The models in this repository are licensed under the Apache 2.0 License." / "We claim no rights over the your generated contents" |
| Wan 2.2 I2V A14B | hero clips | Apache-2.0 | same Wan 2.2 text as above |
| Qwen-Image-Edit-2509 | keyframes from refs | Apache-2.0 | "Qwen-Image is licensed under Apache 2.0." |
| FLUX.1 schnell | first keyframes | Apache-2.0 | "the model can be used for personal, scientific, and commercial purposes." |
| Wan2.2-Lightning LoRA (optional) | faster clips | Apache-2.0 | model weights Apache 2.0 (its evaluation prompts are CC BY-NC 4.0 and are not used) |
| Wan 2.2 S2V 14B (probe only) | speech-to-video test | Apache-2.0 | Apache 2.0 tag on the model card |

**Not allowed:** FLUX.1 dev and FLUX.1 Kontext dev (non-commercial licence), and any model whose card says
"non-commercial". `ipad/SHORTCUTS_SETUP.md` lists what to download.

**D-MODEL-1. No lip-sync.** No free lip-sync path was verified on the iPad. Dialogue is re-blocked (character seen
from behind, at a distance, or off-screen, with the line as voice-over). The probe tests Wan 2.2 S2V; even if it
answers, it is not used until a real clip is checked.

## Fonts, music, colour

**D-ASSET-1. Fonts:** Manrope and Anek Malayalam, both "licensed under the SIL Open Font License, Version 1.1"
(the licence files are in `assets/fonts/`).
**D-ASSET-2. Music and sound effects:** made by `scripts/make_assets.py` from code (sine/noise synthesis). No
third-party audio, nothing to licence.
**D-ASSET-3. Colour:** only the 16 ROCDUERT hex colours; a test checks the brand file and that no banned hue (gold,
neon, purple, blue, red, orange) appears.

## Posting

**D-POST-1.** Posting is done by the hourly cloud task through its connectors: Metricool (Instagram, Facebook,
Threads, YouTube) and Buffer (LinkedIn), free plans only. Analytics are read-only (Windsor.ai / Metricool). Media
are put on a temporary branch of the media repo for the posting tool to fetch, then deleted. If a connector fails,
the job is marked `needs_manual_upload` and the owner gets an email; nothing is retried with another account.

## Open question for the owner

**D-OPEN-1 (decided 2026-12-13). Series faces without the watermarked frames.** ROCDUERT_CONTEXT section 4 says to
"crop away the corner watermark" of the generator that made Parts 1-2 (Google Flow). That is not done: the standing
rule is never to remove, crop, blur or cover a watermark. Instead, when a series character has no clean frame in
`refs/`, the first story episode makes a photorealistic reference sheet on the iPad from the character's locked
description in `bible.json` (FLUX.1 schnell), and the cloud keeps it as `refs/<name>-generated-<date>.<ext>`, so
every later episode uses the same face. The faces will not be identical to Parts 1-2. Frames the owner adds without
any watermark always win (`series.character_refs` sorts them first).

## Setup

**D-SETUP-1. One fine-grained token, set up from the iPad.** The owner is not a developer, so the setup is one file
(`TAB_SETUP.md`, meant to be given to Claude on the iPad). One fine-grained token (Contents read/write on
`studio-autopilot` and `rocduert-media`) goes into the Scriptable Keychain (by `ipad/install.js`, which also
installs the two scripts) and into the cloud environment. Two separate tokens would limit damage a little more, but
the token is already limited to these two repositories.

**D-SETUP-2. The cloud task was created from the PC (2026-12-13)** (`trig_015sgAiTcXpUw7Gs6ECkVZ99`, every hour at :40
IST, Sonnet 5.5, repositories studio-autopilot + rocduert-media) through the scheduled-task API, on the
**Default** environment (the only one; environments and their variables cannot be made through that API). Docs
checked 2026-12-13 at code.claude.com/docs/en/routines: "Claude pushes its work to a branch prefixed with `claude/`
unless your prompt directs it to push to another branch", so the prompt says to push to `main`. Network: a new
environment is "Limited" with package managers; the default list has github.com, api.github.com,
objects.githubusercontent.com, release-assets.githubusercontent.com, pypi.org, archive.ubuntu.com and
`*.googleapis.com` (so Gemini works), but not `uploads.github.com`. The first real run (2026-12-13 22:40 IST) also
could not open developer.mozilla.org, web.dev or developer.chrome.com for research, so TAB_SETUP step 5 sets the
network to **Full** (the tokens in that environment are limited to two repositories and the free Gemini key). The
setup script is run by the task itself when ffmpeg or a package is missing, so the environment needs no setup
script.

**D-SETUP-3. Fixes from the first real cloud run (2026-12-13 22:40 IST).** That run cloned both repositories,
installed the packages, sent two Gmail notices, wrote research, script and a 24-shot list for 2026-12-14 and pushed
to `main` (4.5 minutes). It showed three problems, now fixed: (1) the checkout starts on a detached HEAD, so
`Git.configure` checks out `main`; (2) `--validate` pulls first, and a pull that could not rebase reset the tree and
threw away the LLM's uncommitted fix of its answer file, so `pull` now uses `--autostash` and puts uncommitted work
back after a reset (`tests/test_gitsync.py`); (3) the setup script's libass check gave a false warning (`pipefail`
with `grep -q`). The first four hourly runs (18:40-21:40 IST) did nothing: the account's 5-hour usage limit was
used up by the build session.

## Studio-mcp (Part E)

**D-MCP-1.** The `autopilot_*` tools only read and write this repo's JSON files through the GitHub API
(studio-mcp D-090). `autopilot_approve` asks for the reel's SHA-256 from the approval email (at least 12
characters), refuses if it does not match what is waiting, and writes `approval.json` with every file's exact
SHA-256; the pipeline accepts it only with an exact match, like an email APPROVE.
**D-MCP-2. Google Flow.** The v3 prompt asks to remove every Google Flow integration. studio-mcp has none (searched
"google flow", "labs.google", "veo"; only a planning note in `REALISM_PLAN.md` line 68 names Google's Veo). The
integrations were the owner's claude.ai scheduled tasks that drive Google Flow in Chrome:
- "Rocduert daily story video (Malayalam)" (daily 10:47 IST, was ON): switched OFF on 2026-12-13 (not deleted; the
  autopilot replaces it; deleting is only possible on claude.ai/code/routines);
- "Mac ഇല്ലാതെ Part 3 (after Flow credit reset)" (one-time, already off);
- "Rocduert daily image post" (already off).
Nothing in this repo calls Google Flow.
