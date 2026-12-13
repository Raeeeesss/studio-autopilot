# Character reference frames for the story series (one time, about 20 minutes)

**Optional.** Without frames, the first story episode makes a photorealistic reference sheet of each character on
the iPad from the locked description in `bible.json`, and keeps it in `refs/` so every later episode shows the same
face (2026-12-13: the Part 1/2 frames carry the Google Flow watermark, which is never cropped or covered).
Frames you add here win over the generated sheets. The iPad's image-edit model (Qwen Image Edit) makes every
story keyframe from these reference pictures.

Characters: **Arjun, Raghavan, Sreedevi, Fathima** (all fictional, from your own Parts 1-2).

## Steps (iPhone or iPad)

1. Open your own Part 1 or Part 2 video file in the Photos app.
2. Play and pause where the character's face is **clear, well lit, looking at the camera or three-quarter**, mouth
   closed, no motion blur, no subtitle or text over the face.
3. Take a screenshot (top button + volume up).
4. Tap the screenshot > crop so the picture shows **one person** (head and shoulders, some background is fine).
   Keep it at least 768 px tall.
5. Save. Make 1-3 pictures per character: front, three-quarter, side if you have them.
6. Name them so the name **starts with the character**: `arjun-front.png`, `arjun-side.png`, `raghavan-front.png`,
   `sreedevi-front.png`, `fathima-front.png` (lower case is fine, PNG or JPG).
7. Upload: GitHub website or app > repo `studio-autopilot` > folder `series/onnara-lakshathinte-swapnam/refs/` >
   **Add file > Upload files** > choose the pictures > **Commit changes**.

## Watermarks (important)

Do **not** crop away, blur, paint over or cover a provider's watermark. Our rule is that a watermark a tool adds is
never removed. So:

- Use a frame where **no watermark is in the picture** (for example an original export without the visible mark,
  if you have one).
- If every copy of your Part 1/2 video shows the watermark, do not upload refs yet. Reply to the autopilot's
  "series refs needed" email (or tell Claude in studio-mcp) and decide how to continue; see the note in the
  final build report. Until then the autopilot makes skill, product and brand videos and skips story days.

## Rules

- Only your own fictional characters. Never a real person's photo, never a celebrity look-alike.
- No text, logos or subtitles over the face.
- One person per picture.

## Check

After uploading, studio-mcp's `autopilot_status` (or the next cloud run) reports "story refs: ready" for each
character. The first story job after that starts Part 3.
