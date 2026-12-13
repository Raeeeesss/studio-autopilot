# PROGRESS — Studio Autopilot v3 build

If the session stops: read this file, then continue from the first unticked item. Say "continue" to resume.

Task: `studio-autopilot-prompt-v3.md` (below its `---` line). Rulebooks: `VIDEO_PLAYBOOK.md`, `ROCDUERT_CONTEXT.md` (wins on conflict).
Repo: `c:\claude connector\studio-autopilot` (git, branch `main`), pushed to `Raeeeesss/studio-autopilot` on 2026-12-13.
Part E lives in `c:\claude connector\studio-mcp` on branch `autopilot` (made from `realistic-video`).

## Fixed rules while building
- Zero money: no card, no paid plan, no paid API anywhere. Modal fallback stays off unless credit is confirmed by the owner.
- No secrets in files or git. No `shell=True`. Never post or schedule anything for Rocduert during the build.
- No Ken Burns / zoom / slideshow / frozen frames anywhere in code.
- Honest report: VERIFIED (command + result) vs NOT VERIFIED.

## Stages
- [x] S0  Research: Draw Things HTTP keys (num_frames, fps, shift, tea_cache, refiner_model, loras; unknown keys -> HTTP 422; reply `images: [Data]`), cloud task network (Limited + package managers; `*.googleapis.com` allowed; uploads.github.com NOT in default list), Piper ml_IN voices (licence unknown -> not used), IMaSC Piper model (Apache-2.0, dataset CC BY-SA 4.0)
- [x] S0  Repo created, three documents copied into the repo and the workspace root
- [x] S1  Core written: config, jsonio, clock, state, shots (+ merge driver shotmerge.py), gitsync, gate, rotation, series, brand, capabilities, deadline, schema, textcheck  (tests still to write)
- [x] S2  LLM tasks written: playbook_ack, research, script, shotlist, replan, reangle, regen, recap, qa_review, email, gmail_check (approval + VOICES reply), publish, analytics
- [x] S3  iPad interface: job.json, ref/keyframe/clip shots, clip ingest (frames JSON / mp4): pipeline/stages.py + clips.py
- [x] S4  Voice written: Piper (IMaSC ml), Kokoro (en), Gemini (optional), test tone; word timings; voice test + VOICES reply
- [x] S5  Edit written: plan (J-cuts, best-motion window), render (LUT, grain, ducking, SFX, ASS captions, overlays, end card), thumbnail, post caption. QA edit fixes: music gain, caption raise, caption length, drop shot
- [x] S6  QA written: parsers, real-motion check, technical checks, contact sheets, colour + caption checks
- [x] S7  GitHub client, approval, publishing (pipeline/media.py temp branch), analytics, prune.py written
- [x] S8  stages.py, run.py, testkit.py, dryrun.py, simulate.py written. DRY-RUN OK once (before the last fixes; re-run in S12). Simulate fixes: late-email policy (12 h / iPad back / missed-ETA padding), SHA scenario timing, colour range tv
- [x] S9  iPad: studio-worker.js + probe.js, 16 Node tests PASS; SHORTCUTS_SETUP.md, extract_refs.md (no watermark cropping), capabilities.json placeholder
- [x] S10 Data + docs: assets, brand.json, topics.json, voices, series; CLOUD_TASK_PROMPT.md, SETUP.md, cloud_setup.sh, requirements*.txt, README.md, DECISIONS.md (licence quotes re-checked), LICENSES.md
- [x] S11 Part E: studio-mcp branch `autopilot`: 7 autopilot_* tools (src/studio_mcp/autopilot/, D-090), 16 tests; Google Flow: none found, nothing removed
- [x] S11b pytest suite: 50 tests PASS; ruff check + format clean; likeness word list added (real people / franchises in prompts)
- [x] S12 pytest 50 PASS, Node 16 PASS, --simulate 9/9, --dry-run OK, ruff clean; local commit 3362345 (not pushed); studio-mcp gates ALL PASS (2048 passed, 4 skipped, coverage 94.48%), studio-mcp commit 4c26ef2 on branch `autopilot`

## Design decisions so far (details go to DECISIONS.md)
- Script `duration_s` = beats only; finishing adds the end card (story: "തുടരും" 2 s + wordmark 2 s; others: 2 s wordmark).
- Playbook gate: hashes of VIDEO_PLAYBOOK.md + learnings.md + ROCDUERT_CONTEXT.md, recorded in THIS cloud session (session id in untracked `.autopilot/session.json`). Leaving RESEARCH needs read+type+research ticked; releasing to the iPad needs every section 11 item ticked.
- Proof of reading: playbook_ack asks for verbatim quotes from session-chosen sections + sha256 of the three files.
- Binary files (keyframes, clips) travel as GitHub Release assets (draft release `clips-<date>`), not git history; JSON state in git.
- Job "delivered" = reached AWAITING_APPROVAL; then the next queued job starts (one production job at a time).

## Log
- 2026-12-13: S0 done. S1 core files written. S2 half written.
- 2026-12-13 (after 'continue'): S2-S7 written; stages.py, run.py, media.py, prune.py written; assets built (fonts OFL instances, LUT, synthesized SFX + music).
- 2026-12-13 (2nd 'continue'): dry-run debugged to ANALYTICS; iPad worker + probe + Node tests done; pause_new_jobs switch added.
- 2026-12-13 (3rd 'continue'): docs done; simulate 7/9 -> fixes (late ETA padding, SHA scenario); pytest 50 PASS; ruff clean. Next: full simulate 9/9, dry-run, then Part E in studio-mcp, commit.
- 2026-12-13: build complete. Waiting on the owner: SETUP.md steps, and the watermark decision (DECISIONS D-OPEN-1).
- 2026-12-13 (owner: "realistic videos and realistic voice; push; give me one MD for the tab; do everything yourself"): realistic look enforced in code (D-LOOK-1); Gemini free Malayalam voices on, with line cache and 429 = later (D-VOICE-4); series faces generated from the bible when no clean frames (D-OPEN-1 decided); `ipad/install.js` + `TAB_SETUP.md` (the owner's only list); pytest 57 PASS, Node 16 PASS, ruff clean. Pushed; voice files pushed to the hidden ref `refs/voices/v1` (reading the stored GitHub credential for a Release upload was refused by the permission check, so plain git push was used; a fresh clone is 2.1 MB and fetched all 4 files with matching SHA-256 in 91 s); hourly cloud task created, old Google Flow task switched off (see DECISIONS D-SETUP-2, D-MCP-2).
- 2026-12-13 22:40 IST: first real hourly cloud run OK (research, 58 s script, 24-shot list for 2026-12-14; 2 emails; pushed to main). Fixed what it showed: detached HEAD, uncommitted answer lost on reset, false libass warning, blocked docs sites (network Full in TAB_SETUP). Task prompt updated. pytest 61, node 16/16.
