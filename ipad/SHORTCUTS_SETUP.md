# iPad setup (one time, about 45 minutes)

The iPad makes the pictures and clips. Every hour a Shortcuts automation opens Draw Things and runs a
Scriptable script that asks GitHub for work, makes the clips with Draw Things, and uploads them.
Everything here is free. No card, no subscription.

You need: the iPad on charger and Wi-Fi, the free apps **Draw Things** and **Scriptable** (App Store), and
**Shortcuts** (already on the iPad).

---

## 1. Download the models in Draw Things

Open Draw Things > the model picker > download these. All are Apache-2.0 (business use allowed; see DECISIONS.md).
Pick the quantized versions (names with `q8p` or `q6p`) if Draw Things offers them: they need less memory.

| Use | Model in Draw Things | Notes |
|---|---|---|
| Video, normal shots | **Wan 2.2 TI2V 5B** | 24 fps. The everyday clip model. |
| Video, hook and climax shots | **Wan 2.2 I2V A14B** | 16 fps. Slower, better. Skip it if the iPad runs out of memory. |
| Keyframe pictures | **FLUX.1 [schnell]** | Fast text-to-image. |
| Keep faces the same | **Qwen Image Edit 2509** | Makes new pictures from your character reference frames. |
| Optional speed-up | **Wan 2.2 Lightning** LoRA (lightx2v) | Fewer steps for video. Try it only after everything works. |
| Optional lip-sync test | **Wan 2.2 S2V 14B** | Only if it appears in Draw Things. The probe tells you if it works. |

Do NOT use FLUX.1 Kontext [dev] or any model whose licence says "non-commercial".

For each model, note its **file name** (Draw Things shows it in the model manager, it ends in `.ckpt`).
The probe asks for these names in step 6.

## 2. Turn on the Draw Things API server

Draw Things > Settings > look for **API Server**. Turn it on with:

- Protocol: **HTTP**
- Port: **7860**
- Only on this device / localhost (if there is such an option; never share it on the network)

The worker talks to `127.0.0.1:7860` only.

## 3. Make the GitHub token and save it in Scriptable's Keychain

On GitHub (website): your photo > **Settings > Developer settings > Personal access tokens > Fine-grained tokens >
Generate new token**.

- Name: `ipad-autopilot`
- Expiration: 1 year (put a reminder in your calendar)
- Repository access: **Only select repositories** > `studio-autopilot`
- Permissions > Repository permissions > **Contents: Read and write** (Metadata read-only is added automatically)
- Generate, then copy the token (it starts with `github_pat_`).

Never paste the token into a file, a chat or an email.

In Scriptable, tap **+** to make a new script, name it `autopilot-keychain`, paste this, and run it once:

```js
const a = new Alert();
a.title = "Studio Autopilot setup";
a.message = "The token is stored only in this iPad's Keychain.";
a.addSecureTextField("GitHub token (github_pat_...)", "");
a.addTextField("repo (owner/name)", "Raeeeesss/studio-autopilot");
a.addAction("Save");
a.addCancelAction("Cancel");
if (await a.present() === 0) {
  Keychain.set("autopilot_github_token", a.textFieldValue(0).trim());
  Keychain.set("autopilot_repo", a.textFieldValue(1).trim());
  const done = new Alert(); done.title = "Saved"; done.addAction("OK"); await done.present();
}
Script.complete();
```

After it says Saved, delete this little script (the token stays in the Keychain).

## 4. Put the two scripts into Scriptable

In the GitHub app or website, open `ipad/studio-worker.js` in the repo > **Raw** > select all > copy.
In Scriptable tap **+**, paste, name it exactly `studio-worker`. Do the same for `ipad/probe.js` > name it `probe`.

When the repo gets a new version of a script, copy it again the same way.

## 5. Split View (important)

iPadOS pauses an app that is not on screen, and a paused Draw Things cannot answer. So the two apps must
share the screen:

1. Open Draw Things.
2. Tap the three dots at the top of the screen > **Split View** > choose **Scriptable**.
3. Now both apps are visible side by side. Leave them paired: when either app opens, the pair comes back.

(With Stage Manager on, put both windows in the same stage instead.)

## 6. Run the probe once (by hand)

With the Split View from step 5, run `probe` in Scriptable. Type the model file names from step 1 (leave a
field empty to use the model that is selected in Draw Things right now) and tap **Probe**.

It takes 10 to 30 minutes. At the end it shows a summary and saves `ipad/capabilities.json` to the repo:

- `REAL MOTION CONFIRMED: YES` means the autopilot can start making videos.
- `NO` means Draw Things did not return a real moving clip. Check the model names, update Draw Things, and
  run the probe again. The autopilot never fakes motion with a still picture or a zoom.

Run the probe again whenever you download or delete models.

## 7. The hourly automation

iPadOS has no "every hour" option, so make one automation per hour you want the iPad to work (nights are best,
for example 22:05, 23:05, 00:05 ... 07:05). For each time:

1. Shortcuts > **Automation** > **+** > **Time of Day**.
2. Pick the time, **Daily**, then choose **Run Immediately** and turn **Notify When Run** off.
3. Next > **New Blank Automation** > add these actions:
   1. **Open App** > Draw Things
   2. **Wait** > 10 seconds
   3. **Run Script** (Scriptable) > `studio-worker` > turn **Run In App** ON
4. Done.

Tip: make the first one, then use **Duplicate** on it and only change the time.

Extra (optional): one more automation with **Charger > Is Connected** and the same three actions, so the iPad
starts work as soon as you plug it in at night.

## 8. Night checklist (every night)

- [ ] iPad on the charger, Wi-Fi on
- [ ] Draw Things and Scriptable open together in Split View
- [ ] Settings > Display & Brightness > **Auto-Lock: Never** (a locked iPad cannot work; set it back in the morning if you like)
- [ ] Low Power Mode **off**
- [ ] Brightness low (saves heat), volume does not matter

## What happens if something goes wrong

- Draw Things closed or crashed: the worker writes `drawthings_down` in `ipad/status.json`, the shot goes back to the
  queue, and the next hour tries again. A shot stuck in "running" for 50 minutes goes back to the queue by itself.
- The iPad was off all night: the autopilot speeds up, re-plans fewer longer shots, and if the deadline cannot be met
  it emails you a "late" note with an honest ETA. It never fills the gap with stills or zooms.
- To see what the iPad did: open `ipad/status.json` in the repo (last run, last success, done shots, errors).
