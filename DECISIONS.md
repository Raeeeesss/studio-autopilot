# DECISIONS — Studio Autopilot v3

Why things are the way they are. Each entry: the decision, the reason, and (for outside providers) the licence or
terms checked, with a short quote and the page it came from. "Checked" = read on 2026-12-13 during the build.

---

## Architecture

**D-ARCH-1. GitHub is the only link between the cloud brain and the iPad.**
JSON state (jobs, shots, queue, status) lives in git; pictures and clips travel as GitHub Release assets
(draft release `clips-<date>`, final release `job-<date>`, voices in `voices-v1`). Git history stays small and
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

**D-VOICE-4. Gemini TTS is off** (`gemini_enabled: false`). Its free-tier terms were NOT checked in this build;
read Google's Gemini API terms (free tier) before switching it on. No paid tier, ever.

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

**D-OPEN-1. Watermark on the series reference frames.** ROCDUERT_CONTEXT section 4 says to "crop away the corner
watermark" of the generator that made the old series frames. This build does not do that and the docs do not ask
for it: the standing rule is never to remove, crop, blur or cover a watermark that a provider adds or requires.
`ipad/extract_refs.md` asks for frames where no watermark is visible. If none exist, the story days stay skipped
until the owner decides (for example: re-create the character refs fresh with FLUX.1 schnell on the iPad).

## Studio-mcp (Part E)

**D-MCP-1.** The `autopilot_*` tools only read and write this repo's JSON files through the GitHub API
(studio-mcp D-090). `autopilot_approve` asks for the reel's SHA-256 from the approval email (at least 12
characters), refuses if it does not match what is waiting, and writes `approval.json` with every file's exact
SHA-256; the pipeline accepts it only with an exact match, like an email APPROVE.
**D-MCP-2. Google Flow.** The v3 prompt asks to remove Google Flow integrations from studio-mcp. A full search
found none (searched for "google flow", "labs.google", "veo"); the only related line is a planning note in
`REALISM_PLAN.md` (line 68) that names Google's Veo as a closed system. Nothing was removed.
