# Studio Autopilot: setup

One realistic video a day, made while you sleep. You only reply to one email a day.
Everything is free: no card, no paid plan, no trial, anywhere.

    Claude cloud task (every hour)  <-- GitHub repo (private) -->  iPad (Draw Things + Scriptable, at night)
       plans, voices, edits, QA,          jobs, shots, queue,          makes realistic pictures and real motion clips
       emails you, posts after APPROVE    clips as Release files

## What you do: only `TAB_SETUP.md`

Open **`TAB_SETUP.md`** on the iPad and give it to Claude there. It is the only list of things left for you:
two free apps, one GitHub token, one free Gemini key, the Draw Things models, the probe, and the night automations.

## Already done from the PC (2026-12-13)

| What | Where |
|---|---|
| Code pushed | `Raeeeesss/studio-autopilot`, branch `main` |
| Voice model files (IMaSC Malayalam, Kokoro English), SHA-256 checked | hidden git ref `refs/voices/v1` of the repo (a normal clone does not download it; the pipeline fetches it when it needs a voice) |
| Hourly cloud scheduled task "Rocduert Studio Autopilot (hourly)": this repo, environment **Default**, connectors Gmail, Metricool, Buffer, Windsor.ai, prompt = `CLOUD_TASK_PROMPT.md` | claude.ai/code/routines |
| Old daily task "Rocduert daily story video (Malayalam)" (it used Google Flow) switched off, not deleted | claude.ai/code/routines |

The cloud task installs ffmpeg and the Python packages by itself (`scripts/cloud_setup.sh`) when they are missing.
It waits politely until `AUTOPILOT_GITHUB_TOKEN` is in the environment (TAB_SETUP step 5).

## Your settings (optional, any time)

Edit on github.com (pencil icon), or ask Claude with studio-mcp:

- **`topics.json`**: `queue` (topics you want: type `skill`, `product_<line>`, `brand` or `story`, optional `date`),
  `rotation.weekly_rhythm`, `publishing.posting_time_ist` (default 19:00), `pause_new_jobs` (`true` for holidays),
  `voice.gemini_enabled` (`false` = offline voices only).
- **`playbook/brand.json`**: colours and fonts from ROCDUERT_CONTEXT (already filled).

## Every day

You get one email: "APPROVE? <title>" with the video link, caption, hashtags, QA scores and the file fingerprints.
Reply with one line: `APPROVE 2026-12-15`, `REGEN 2026-12-15 <what to change>` or `REJECT 2026-12-15`.
Nothing is ever posted without your APPROVE, and only the exact files you approved (SHA-256 checked) are posted.

## Redo a PC step (only if something was lost)

Voice files to the `voices-v1` Release (optional: the hidden ref above is enough; a new PowerShell window; it asks
for a token with Contents read/write on the repo and does not show it):

```powershell
cd "C:\claude connector\studio-autopilot"
$s = Read-Host "Paste the GitHub token" -AsSecureString
$env:AUTOPILOT_GITHUB_TOKEN = [System.Net.NetworkCredential]::new("", $s).Password
.venv\Scripts\python.exe -I scripts\fetch_voices.py --upload
```

The hourly task: claude.ai/code > Scheduled tasks > new: repository `studio-autopilot`, environment Default, every
hour, connectors Gmail, Metricool, Buffer, Windsor.ai, prompt = everything between the two lines of
`CLOUD_TASK_PROMPT.md`.

## Optional: studio-mcp on your laptop

studio-mcp has tools to look at and steer the autopilot from Claude Desktop: `autopilot_status`,
`autopilot_add_topic`, `autopilot_set_rotation`, `autopilot_qa_report`, `autopilot_approve`, `autopilot_reject`,
`autopilot_series_import`. To switch them on, open a **new PowerShell window** and run (use the copy button; it asks
for a GitHub token and does not show it):

```powershell
[Environment]::SetEnvironmentVariable("STUDIO_AUTOPILOT_REPO", "Raeeeesss/studio-autopilot", "User")
$t = Read-Host "Paste the GitHub token" -AsSecureString
[Environment]::SetEnvironmentVariable("AUTOPILOT_GITHUB_TOKEN", [System.Net.NetworkCredential]::new("", $t).Password, "User")
```

Then quit Claude Desktop fully and open it again.

## Test it on the PC (no GitHub, no iPad needed)

```powershell
cd "C:\claude connector\studio-autopilot"
.venv\Scripts\python.exe -m pipeline.run --dry-run
.venv\Scripts\python.exe -m pipeline.run --simulate
.venv\Scripts\python.exe -m pytest
node --test tests/js/worker.test.js tests/js/probe.test.js
```

`DRY-RUN OK` and `SIMULATE: 9/9 scenarios passed` mean the whole chain works with fake clips and a fake LLM.
