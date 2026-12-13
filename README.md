# Studio Autopilot

Makes one short Rocduert video every day, by itself, for free. You only read one email and answer
**APPROVE**, **REGEN** or **REJECT**.

- **Cloud brain:** a Claude scheduled task that runs every hour. It plans the video, writes the script, makes the
  voice, edits, checks quality, emails you, and posts after you approve.
- **iPad muscle:** Draw Things makes the pictures and the moving clips on the iPad itself (no paid GPU).
  A Scriptable script, started every hour by Shortcuts, picks up work and uploads the results.
- They talk only through this GitHub repo: small JSON files in git, pictures and clips as Release files.

Owner setup (iPad, give it to Claude there): **[TAB_SETUP.md](TAB_SETUP.md)**. Everything else: **[SETUP.md](SETUP.md)**.
Look: realistic live-action video only; voice: Gemini's free Malayalam voices (DECISIONS D-LOOK-1, D-VOICE-4).

## A normal day
1. After 21:30 IST a new job is made for the next day (type from the weekly rhythm in `topics.json`).
2. The cloud researches, writes the script and the shot list, and puts shots in `ipad/queue.json`.
3. The iPad makes a keyframe for each shot, then a real moving clip from it. Each clip is checked: a clip that
   does not really move is made again (new seed, simpler motion, new angle).
4. The cloud makes the voice, edits the reel (45-60 s) and the full cut, runs QA, and emails you the video
   link, the title, description, hashtags and the QA report.
5. You reply **APPROVE** (post it), **REGEN what to change** (edit again) or **REJECT** (drop the day).
6. After APPROVE the files are checked again (SHA-256) and posted through Metricool and Buffer.

If the iPad is off or slow, the deadline ladder speeds things up and re-plans to fewer, longer shots. If the video
still cannot be ready by 22:00 IST, you get one honest "video will be late" email with an ETA. It never fills
the gap with still pictures or zooms.

## Folders
| Folder | What is in it |
|---|---|
| `pipeline/` | the cloud brain (Python) |
| `ipad/` | `studio-worker.js`, `probe.js`, iPad setup guides, `queue.json`, `status.json`, `capabilities.json` |
| `jobs/<date>/` | one folder per day: script, shot list, one JSON per shot, state, QA, approval |
| `playbook/` | `brand.json` (colours, fonts, end card), `learnings.md` (lessons from analytics) |
| `series/` | the story series: bible, characters, episodes, reference pictures |
| `voices/` | voice list and the voices you approved |
| `assets/` | fonts, LUT, music and sound effects |
| `scripts/` | cloud setup, voice download, asset maker |
| `tests/` | Python tests and iPad script tests |

## Commands (on the PC, in this folder)
```
python -m pipeline.run --begin          start of each hourly run: pull, make/start jobs, heavy work, push
python -m pipeline.run                  one more pass (after the writing tasks)
python -m pipeline.run --next-llm-task  the next writing task for Claude, as JSON (or NO_TASK)
python -m pipeline.run --validate PATH  check and apply the answer Claude wrote to PATH
python -m pipeline.run --simulate       9 failure scenarios with a fake iPad (about 15 minutes)
python -m pipeline.run --dry-run        one whole job end to end, offline, with real ffmpeg and a real voice
python -m pytest -q                     Python tests
node --test "tests/js/*.test.js"        iPad script tests
```

Rules, licences and the reasons behind choices: [DECISIONS.md](DECISIONS.md), [LICENSES.md](LICENSES.md).
Rulebooks the brain must read every session: `VIDEO_PLAYBOOK.md`, `ROCDUERT_CONTEXT.md` (wins on conflict).
