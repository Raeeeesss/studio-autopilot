# Studio Autopilot: setup in simple steps

One real-motion video a day, made while you sleep. You only reply to one email a day.
Everything is free: no card, no paid plan, no trial, anywhere.

How it works in one picture:

    Claude cloud task (every hour)  <-- GitHub repo (private) -->  iPad (Draw Things + Scriptable, every hour)
       plans, voices, edits, QA,          jobs, shots, queue,          makes keyframes and real motion clips
       emails you, posts after APPROVE    clips as Release files

Total time: about 2 hours, once. Do the steps in order.

---

## Step 1. Make the private GitHub repo (5 min)

1. On github.com: **+** (top right) > **New repository**.
2. Name: `studio-autopilot`. Choose **Private**. Do not add a README. **Create repository**.
3. On your PC, open a new PowerShell window and paste:

```powershell
cd "C:\claude connector\studio-autopilot"
git remote add origin https://github.com/Raeeeesss/studio-autopilot.git
git push -u origin main
```

The media repo `Raeeeesss/rocduert-media` (already yours) is only used for a few minutes per video: the files sit
on a temporary branch while Metricool/Buffer fetch them, then the branch is deleted.

## Step 2. Make two GitHub tokens (10 min)

GitHub website > your photo > **Settings > Developer settings > Personal access tokens > Fine-grained tokens >
Generate new token**. Make two:

| Token | Repository access | Permissions | Where it goes |
|---|---|---|---|
| `ipad-autopilot` | only `studio-autopilot` | Contents: **Read and write** | iPad Keychain (Step 4) |
| `cloud-autopilot` | `studio-autopilot` **and** `rocduert-media` | Contents: **Read and write** | Claude cloud environment (Step 6) |

Expiration: 1 year; put a calendar reminder to renew. Copy each token when GitHub shows it.
Never paste a token into a file, a chat or an email. If one leaks: GitHub > the token > **Delete**, make a new one.

## Step 3. Put the free voice files on GitHub (10 min, on the PC)

The Malayalam (IMaSC) and English (Kokoro) voice models are downloaded once and kept as a Release in your repo,
so the cloud can use them. In a new PowerShell window:

```powershell
cd "C:\claude connector\studio-autopilot"
$s = Read-Host "Paste the cloud-autopilot token" -AsSecureString
$env:AUTOPILOT_GITHUB_TOKEN = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))
.venv\Scripts\python.exe scripts\fetch_voices.py --upload
```

You should see `OK ...` four times, then `uploaded ...` (or `already on the Release ...`) for each file.
Close the window afterwards (the token disappears with it).

## Step 4. Set up the iPad (45 min)

Follow **`ipad/SHORTCUTS_SETUP.md`** step by step: download the models in Draw Things, turn on its API server,
save the `ipad-autopilot` token in Scriptable's Keychain, copy the two scripts, make the Split View, run the
probe once, and make the hourly automations.

The probe must end with `REAL MOTION CONFIRMED: YES`. Until then the autopilot makes no videos (it emails you once).

## Step 5. Story series: character pictures (20 min)

Your series "ഒന്നര ലക്ഷത്തിന്റെ സ്വപ്നം" (Parts 1-2) is already imported: characters, places, look, what happened,
and the Part 3 script and Part 4 plan are in `series/onnara-lakshathinte-swapnam/`.
To keep the same faces, follow **`ipad/extract_refs.md`** and upload clean face pictures of Arjun, Raghavan,
Sreedevi and Fathima. Until then story days are skipped and other videos continue.

## Step 6. Make the Claude cloud environment (10 min)

On claude.ai > **Code** > environments (the cloud environment settings):

1. **New environment**, name it `autopilot`.
2. **Network access**: Custom. Keep the default list (GitHub, package managers) and **add `uploads.github.com`**
   (needed to upload rendered videos to your Release).
3. **Environment variables**: add `AUTOPILOT_GITHUB_TOKEN` = the `cloud-autopilot` token from Step 2.
4. **Setup script**: paste the whole content of `scripts/cloud_setup.sh` (it installs ffmpeg and the Python packages).
5. Connect GitHub when asked and give Claude access to `studio-autopilot`. Allow it to **push to the main branch**
   (by default the cloud only pushes to `claude/...` branches; the autopilot needs `main`).

## Step 7. Connect the tools the task uses (5 min)

In claude.ai > Settings > Connectors, make sure these are connected (free plans):

- **Gmail**: sends you the approval email and reads your APPROVE / REGEN / REJECT reply.
- **Metricool**: posts to Instagram, Facebook, Threads and YouTube (only after your APPROVE).
- **Buffer**: posts to LinkedIn (only after your APPROVE).
- **Windsor.ai** (optional): reads the stats 48 hours and 7 days after posting.
- Web search is built in (used for research).

## Step 8. Create the hourly scheduled task (5 min)

In Claude Code (or claude.ai > Code > Scheduled tasks): **new scheduled task**.

- Repository: `studio-autopilot`; environment: `autopilot` (Step 6).
- Schedule: **every hour**.
- Connectors: Gmail, Metricool, Buffer, Windsor.ai.
- Prompt: copy everything between the two lines in **`CLOUD_TASK_PROMPT.md`**.

Run it once by hand ("Run now") and check that `jobs/` appears in the repo.

## Step 9. Your settings (10 min)

Edit on github.com (pencil icon) or ask Claude with studio-mcp:

- **`topics.json`**
  - `email.owner`: leave empty (it uses the Gmail you connected) or type your address.
  - `queue`: add topics you want (type `skill`, `product_<line>`, `brand` or `story`; optional `date`).
  - `rotation.weekly_rhythm`: which type each weekday (never the same type two days in a row).
  - `publishing.posting_time_ist`: default 19:00.
  - `pause_new_jobs`: `true` for holidays (running jobs still finish).
- **`playbook/brand.json`**: your colours and fonts are already filled from ROCDUERT_CONTEXT. Add a logo path only
  if you have a logo file in the repo.

## Step 10. The voice test (once, 5 min)

Soon after the first hourly run, the autopilot emails "voice test" with Malayalam samples (A1-A8). Listen, then reply
with one line:

    VOICES Arjun=A3 Raghavan=A5 Sreedevi=A2 Fathima=A8

or `VOICES NONE` if none is good enough (story videos then wait; others continue).

## Every day

You get one email: "APPROVE? <title>" with the video link, caption, hashtags, QA scores and the file fingerprints.
Reply with one line:

- `APPROVE 2026-12-15`: it is posted at the proposed time.
- `REGEN 2026-12-15 music quieter, captions higher`: it fixes and sends a new version.
- `REJECT 2026-12-15`: nothing is posted for that day.

Reminders come at most at 09:00 and 18:00. Nothing is ever posted without your APPROVE, and only the exact files
you approved (SHA-256 checked) are posted. Every night: the iPad checklist in `ipad/SHORTCUTS_SETUP.md` step 8.

## Optional: studio-mcp on your laptop

studio-mcp has tools to look at and steer the autopilot from Claude Desktop: `autopilot_status`,
`autopilot_add_topic`, `autopilot_set_rotation`, `autopilot_qa_report`, `autopilot_approve`, `autopilot_reject`,
`autopilot_series_import`. They read and write the same repo files.

To switch them on, open a **new PowerShell window** and run (use the copy button; it asks for the
`cloud-autopilot` token from Step 2 and does not show it):

```powershell
[Environment]::SetEnvironmentVariable("STUDIO_AUTOPILOT_REPO", "Raeeeesss/studio-autopilot", "User")
$t = Read-Host "Paste the cloud-autopilot token" -AsSecureString
[Environment]::SetEnvironmentVariable("AUTOPILOT_GITHUB_TOKEN", [System.Net.NetworkCredential]::new("", $t).Password, "User")
```

Then quit Claude Desktop fully and open it again. To approve from Claude, say for example
"approve the 2026-12-15 video, reel SHA-256 4b0913835681": copy the SHA-256 of the reel from the approval email.

## Test it on the PC (no GitHub, no iPad needed)

```powershell
cd "C:\claude connector\studio-autopilot"
.venv\Scripts\python.exe -m pipeline.run --dry-run
.venv\Scripts\python.exe -m pipeline.run --simulate
.venv\Scripts\python.exe -m pytest
node --test tests/js/worker.test.js tests/js/probe.test.js
```

`DRY-RUN OK` and `SIMULATE: 9/9 scenarios passed` mean the whole chain works with fake clips and a fake LLM.
