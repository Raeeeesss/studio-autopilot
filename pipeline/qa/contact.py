"""Contact sheets for Claude's visual review: 1 fps sheets of a cut, and the hook (first 3 s) at full frame rate.

Each tile is labelled with its time and shot id so Claude can name failing shots.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from PIL import Image, ImageDraw

from pipeline import ff

TILE_W = 216
COLS = 6
ROWS = 4


def _frames(video: Path, folder: Path, vf: str, limit_s: float | None = None) -> list[Path]:
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    args: list[str | Path] = ["-i", video]
    if limit_s is not None:
        args += ["-t", f"{limit_s:.3f}"]
    # no -vsync/-fps_mode: the first was removed in ffmpeg 7+, the second is missing in Ubuntu 22.04's 4.4;
    # the filters here give constant-rate output, so the default (one image per output frame) is exact.
    args += ["-vf", vf, folder / "f%05d.png"]
    ff.run(args)
    return sorted(folder.glob("f*.png"))


def _label_for(t: float, spans: list[tuple[str, float, float]]) -> str:
    for shot_id, start, end in spans:
        if start <= t < end:
            return f"{t:5.2f}s {shot_id}"
    return f"{t:5.2f}s end"


def _sheets(
    frames: list[Path], times: list[float], spans: list[tuple[str, float, float]], dest: Path, title: str
) -> list[Path]:
    out: list[Path] = []
    per = COLS * ROWS
    for page in range(0, len(frames), per):
        chunk = frames[page : page + per]
        first = Image.open(chunk[0])
        tile_h = int(first.height * TILE_W / first.width)
        sheet = Image.new("RGB", (COLS * TILE_W, ROWS * (tile_h + 18) + 24), (17, 23, 20))
        draw = ImageDraw.Draw(sheet)
        draw.text((6, 4), f"{title}  (page {page // per + 1})", fill=(245, 245, 240))
        for i, path in enumerate(chunk):
            img = Image.open(path).convert("RGB").resize((TILE_W, tile_h))
            x = (i % COLS) * TILE_W
            y = 24 + (i // COLS) * (tile_h + 18)
            sheet.paste(img, (x, y))
            draw.text((x + 4, y + tile_h + 2), _label_for(times[page + i], spans), fill=(181, 213, 138))
        name = dest.with_name(f"{dest.stem}-{page // per + 1:02d}.jpg")
        name.parent.mkdir(parents=True, exist_ok=True)
        sheet.save(name, quality=85)
        out.append(name)
    return out


def make(
    video: Path, spans: list[tuple[str, float, float]], out_dir: Path, cut: str, scratch: Path
) -> dict[str, list[Path]]:
    info = ff.probe(video)
    fps = ff.fps_of(info) or 30.0
    total = float(info["format"]["duration"])
    one = _frames(video, scratch / f"{cut}-1fps", "fps=1,scale=432:-2")
    one_times = [i + 0.5 for i in range(len(one))]
    hook = _frames(video, scratch / f"{cut}-hook", "scale=432:-2", limit_s=min(3.0, total))
    hook_times = [i / fps for i in range(len(hook))]
    sheets = _sheets(one, one_times, spans, out_dir / f"{cut}-1fps", f"{cut} cut, 1 frame per second")
    hooks = _sheets(hook, hook_times, spans, out_dir / f"{cut}-hook", f"{cut} cut, hook 0-3 s, every frame")
    shutil.rmtree(scratch / f"{cut}-1fps", ignore_errors=True)
    shutil.rmtree(scratch / f"{cut}-hook", ignore_errors=True)
    return {"sheets": sheets, "hook": hooks}
