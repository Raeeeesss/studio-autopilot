# VIDEO_PLAYBOOK.md — Rocduert Studio Autopilot

**Every run must read this whole file (plus `playbook/learnings.md`) BEFORE research, script or any generation starts.** The pipeline refuses to move past RESEARCH unless `state.json` contains `playbook_read: <sha256 of this file>`.

---

## 0. Non-negotiable rules

1. **Real animation only.** Every shot is a real generated motion clip (Wan image-to-video / text-to-video). **No still image with zoom/pan (Ken Burns). No slideshow. No frozen frames.** If a shot can't be generated as real motion, it is regenerated, re-planned, or the video is delivered late. It is never faked.
2. **No watermark, no logo garbage, no copied characters, no real people's faces.**
3. **One video = one idea.** Never mix CRM + app + website in the same video.
4. **Research before script, every time.** No research file = no script.
5. **The first 3 seconds decide the video.** The hook is written, generated and QA'd first, and gets the most attempts.
6. **QA must pass** (section 9) before the video is called complete.

---

## 1. Content rotation (videos must not be the same every day)

The scheduler picks today's type from this rotation and from `topics.json`. Never the same type two days in a row.

| Type | Goal | Length | Pace |
|---|---|---|---|
| `skill` | Teach ONE new skill/tool/concept fast (AI tool, dev trick, productivity, tech concept) | 45–75 s | Fast: cut every 2–3 s |
| `product_crm` | Promote ONE product: CRM | 60–90 s | Medium-fast |
| `product_app` | Promote ONE product: mobile/web app | 60–90 s | Medium-fast |
| `product_website` | Promote ONE service: website development | 60–90 s | Medium-fast |
| `product_other` | Promote ONE other software (SaaS, automation, AI agent…) | 60–90 s | Medium-fast |
| `brand` | Rocduert as a software company: vision, how it thinks, who it helps. **No product names, no feature lists.** | 45–75 s | Cinematic, emotional |
| `story` | Story series episode (cinematic, researched, non-promotional), continues existing series | 60–110 s | Cinematic with fast climax |

Default weekly rhythm (editable in `topics.json`): Mon skill · Tue product · Wed story · Thu skill · Fri brand or product · Sat story · Sun skill.
Product videos rotate through CRM → app → website → other, never repeating the same product within 7 days.

---

## 2. What the research says (and how we apply it)

- **Viewers decide in about 1.5–2.5 seconds.** One analysis of ~850 viral shorts measured the scroll decision at ~1.4 s on Reels, ~1.7 s on TikTok, ~2.3 s on YouTube Shorts, and found 91% of top videos used a clear hook archetype before 3 s. → Something must move and something must be promised in frame 1.
- **Most videos lose 60–70% of viewers in the first 30 seconds.** → The first 30 s must feel like a trailer for the rest.
- **The #1 reason for 80%+ early drop is a weak or unclear hook**, not bad visuals. → Hook quality is checked separately in QA.
- **A hook makes a promise the viewer must keep watching to collect.** If line 1 answers the question, there's no reason to stay. → Never answer the hook in the first sentence.
- **Never open with "So today I'm going to show you…"** — that pattern lost ~38% by second 2 in a real example. → Start mid-action, mid-sentence, mid-conflict.
- **"You" beats "I".** Diary-style "I did X" hooks retain worse than hooks about the viewer's problem.
- **Explainers that work explain the problem, not the product.** Problem → solution → proof. Feature dumps fail.
- **Pacing:** short-form top creators change the picture every 1–3 s; the biggest YouTube creators every 2–4 s; educational videos 5–10 s. Flat pacing = steady mid-video decline. → Visual change at least every 3 s (skill/product), every 4–5 s (story calm parts).
- **First major drop zone ~25–35 s.** → Put a deliberate re-hook there ("But here's the part nobody tells you…", twist, reveal, sound hit).
- **Pattern interrupts must have meaning.** Constant random effects tire viewers. Every interrupt = new information, new angle, or emotional beat.
- **Audio matters as much as visuals.** Clean narration, music ducking, no sudden tone changes. Check on a phone speaker.

## 3. Hook archetypes (pick one per video, rotate)

1. **Curiosity gap** — "This one setting makes your website load 3× faster. Most developers never touch it."
2. **Pattern interrupt / visual shock** — impossible or striking image in motion in frame 1 + one line.
3. **Bold claim** — "Your CRM is losing you customers every single day."
4. **Relatable pain** — "You open 12 tabs just to answer one customer?"
5. **Cold open** — start at the climax of the story, then "Twelve hours earlier…".
6. **Stakes / countdown** — "In 60 seconds you'll never write a regex by hand again."

Rules: ≤ 12 words spoken before second 3 · on-screen text (≤ 6 words) in frame 1 · real motion in frame 1 · never start with logo, greeting, or black.

## 4. Script frameworks

**skill (45–75 s)**
0–3 s hook (result first) → 3–10 s why it matters (pain) → 10–50 s 3 fast steps, each with a visual demo shot → re-hook at ~30 s ("step 3 is the one that saves hours") → last 5 s payoff + "follow for one new skill every day".

**product (60–90 s)** — problem → agitate → solution → proof → CTA
0–3 s pain hook → 3–15 s day-in-the-life problem shown with a character → 15–20 s turn ("What if…") → 20–60 s product solving it in 3 visual moments (not features, outcomes) → re-hook at ~30 s → 60–80 s result/transformation → CTA: rocduert.com.

**brand (45–75 s)**
Cinematic metaphor (builders, light, city of software, craftsmen) → one belief statement → people being helped (businesses, shops, founders) → "We build the software behind growing businesses." → Rocduert.

**story (60–110 s)** — researched, real-feeling
Cold open at the most intense moment → "Earlier…" → setup with one clear want + one obstacle → rising tension every 15–20 s → twist → **climax must be the visual peak** (best shots, fastest cuts, music swell) → short resolution → cliffhanger for next part. Must stay consistent with `series/<name>/bible.json` and previous episodes' `recap.json`. Research real places, jobs, eras and details so the world feels lived-in.

**Writing rules (all types):** ~140–160 words/min · short spoken sentences · one idea per sentence · concrete numbers and images · no filler ("basically", "in this video") · narration language from topic (default English; Malayalam only when the topic says so).

## 5. Visual design system

- **Format:** 1080×1920 vertical for Reels/Shorts-style, 1920×1080 for YouTube long; generate at the model's native res, upscale in finishing.
- **Style per type (owner, 2026-12-13: realistic videos only):** every type is photorealistic live-action film: lifelike original fictional people, real Kerala places, natural light, real skin texture, cinema lens, shallow depth of field. Never cartoon, anime, 3D render, CGI, illustration or "stylized". skill = real people doing the task in real offices/homes, bright daylight; product = real businesses and people using real devices (UI only as overlays), brand colour accents in set dressing; brand = cinematic, golden hour; story = cinematic film look matching the series bible.
- **Brand colours / fonts:** from `playbook/brand.json` (fill: primary, secondary, accent, font). Use the same subtitle style every video.
- **Composition:** subject in the centre-safe area (avoid top 15% and bottom 20% on vertical — UI overlays). One focal point per shot.
- **Text on screen:** max 6 words, appears with motion, stays ≥ 1.2 s, high contrast.
- **Never** generate UI text inside the AI image (it comes out as garbage). Real text/UI overlays are added in finishing (ffmpeg/drawtext or rendered PNG overlays).

## 6. Shot design for Wan (how to get real, clean motion)

- **Image first, then motion.** Make the keyframe with the best image model on the iPad (FLUX / Qwen Image / Z Image), then image-to-video. The image defines *what*; the video prompt defines *how it moves*.
- **Video prompt = motion + camera (+ speed).** Describe how things move, not what appears. One main motion per shot. Example: "she turns toward the window and smiles slowly, hair moving in a light breeze, camera slow dolly-in, soft natural motion".
- **Camera vocabulary:** slow dolly-in / dolly-out, tracking shot following, orbit around subject, crane up, handheld subtle, whip pan (for transitions), fixed camera (for dialogue/UI moments). Don't combine conflicting moves.
- **Shot length:** generate 3–5 s (frames must be 4n+1: 49, 81, 121). Cut most shots to 1.5–3 s in the edit; keep the best part.
- **Negative prompt baseline:** "blurry, distorted face, extra fingers, deformed hands, warped body, flicker, jitter, morphing, text, watermark, logo, low quality, static image, frozen, cartoon, anime, 3d render, cgi, illustration, painting, plastic skin, doll face, oversaturated".
- **Avoid what breaks:** complex hand actions, fast fights, many people, reading text, mirrors. Re-plan those beats as reaction shots, silhouettes, close-ups, objects.
- **Model choice on iPad M4 16 GB:** hero shots (hook, climax) → Wan 2.2 A14B I2V at 480p with a speed LoRA if installed; normal shots → Wan 2.2 TI2V-5B (faster, but twitchier — keep motion simple). Measure and record speed per model in `ipad/capabilities.json`.
- **Seeds:** record every seed. On a failed shot, change seed first, then simplify motion, then change angle.

## 7. Character & world consistency

- Every recurring character has a **reference sheet** (front, 3/4, side; neutral light) stored in `series/<name>/refs/`.
- New poses/scenes are made with **image editing models on the iPad (Qwen Image Edit)** from the reference — not from scratch — so face, hair and clothes stay the same.
- Same palette, lens look and time-of-day logic within a scene.
- Previous episodes: read their `recap.json` (plot so far, open threads, character states, visual look) before writing a new episode.

## 8. Editing & finishing (done in the cloud with ffmpeg)

- **Cut on motion and on beats.** J-cuts / L-cuts so audio leads into the next shot.
- **Pace map:** hook (0–3 s) cuts every 1–1.5 s · first 30 s cuts every 2–3 s · middle every 3–5 s · climax every 1–2 s · ending holds 2–3 s.
- **Re-hook** at 25–35 s with a visual + audio interrupt.
- **Sound design:** whoosh on transitions, soft hits on reveals, ambient bed per scene, music ducked −12 dB under voice, music swell at climax. Only royalty-free audio from `assets/audio/`.
- **Captions:** word-level, max 2 lines, brand font, keyword highlighted in accent colour.
- **Colour:** consistent grade per video (LUT from `assets/luts/`).
- **Upscale & frame rate:** upscale to final resolution; output 24 or 30 fps; never output visible stutter.
- **Ending:** no long logo outro. 2 s branded end card max, then cut.

## 9. QA rubric (video is NOT complete until all pass)

Technical (automatic): duration in range · no black > 0.5 s (except planned fades) · **no frozen segment > 1.0 s anywhere** · no silence > 1.2 s in narration · −16 to −13 LUFS · A/V sync ±0.1 s · no repeated identical shots.

Visual (Claude reviews 1 fps contact sheets + the hook at full frame rate): every category ≥ 8/10:
- Hook strength (motion in frame 1, promise is clear, no greeting/logo)
- Real motion in every shot (no still-looking shots)
- Faces/hands/bodies clean (no warping, morphing, extra fingers)
- Character consistency
- Visual design quality (composition, colour, readability)
- Script ↔ picture match
- Factual accuracy vs research
- Climax/payoff is the visual peak
- No watermark, garbage text, or copied IP

Fail → regenerate only the failing shots (seed → simplify motion → new angle), re-edit, re-QA. Repeat.

## 10. Learning loop

After each video is posted, a later run pulls analytics (YouTube + Instagram via the connected analytics connector): 3-second hold, 30-second hold, average % viewed, drop points. Write findings to `playbook/learnings.md`:
- which hook archetype, pace and type performed best,
- where viewers dropped and what was on screen then,
- one concrete rule change for next videos.
Next runs must apply `learnings.md` rules. Never delete old learnings; mark superseded ones.

## 11. Pre-generation checklist (run must tick all, saved in state.json)

- [ ] Read VIDEO_PLAYBOOK.md + learnings.md (sha256 recorded)
- [ ] Today's type chosen by rotation, not same as yesterday
- [ ] Research file has ≥ 5 reliable sources + 3 reference/competitor video patterns for this type
- [ ] Hook written with a named archetype, ≤ 12 words
- [ ] Script follows the type's framework; re-hook placed at 25–35 s
- [ ] Shot list: every shot is real motion, one motion + one camera move each, risky actions re-planned
- [ ] Characters use reference sheets (story/product people)
- [ ] Brand colours/fonts loaded
