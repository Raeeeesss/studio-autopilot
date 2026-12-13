"""Render a planned cut with ffmpeg: graded real-motion shots, UI overlays, animated end card, word-level
captions, voice + music (ducked -12 dB under speech, +3 dB swell at the climax) + SFX + room tone, loudness
-14 LUFS, H.264 1080x1920, AI disclosure in the metadata.
"""

from __future__ import annotations

import hashlib
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from PIL import Image

from pipeline import ff
from pipeline.brand import Brand
from pipeline.edit import graphics
from pipeline.edit.ass import AssDoc, colours_in
from pipeline.edit.plan import CutPlan, caption_words
from pipeline.jsonio import read_json, sha256_file

DUCK = 0.251  # -12 dB
SWELL = 1.41  # +3 dB
MUSIC_LEVEL = 0.32
MAX_FILE_MB = 95


@dataclass(frozen=True)
class Profile:
    width: int = 1080
    height: int = 1920
    seg_crf: int = 12
    final_crf: int = 18
    preset: str = "medium"
    grain: bool = True


FULL_HD = Profile()
PREVIEW = Profile(270, 480, 20, 26, "veryfast", False)


def _music(assets: Path, kind: str, seed: str) -> Path | None:
    cat = read_json(assets / "audio" / "music" / "catalog.json", default={})
    tracks = [
        t
        for t in cat.get("tracks", [])
        if kind in t.get("types", [kind]) and (assets / "audio" / "music" / t["file"]).is_file()
    ]
    if not tracks:
        return None
    pick = tracks[int(hashlib.sha256(seed.encode()).hexdigest(), 16) % len(tracks)]
    return assets / "audio" / "music" / pick["file"]


def _sfx(assets: Path, name: str) -> Path | None:
    for ext in (".wav", ".flac", ".m4a", ".mp3"):
        file = assets / "audio" / "sfx" / f"{name}{ext}"
        if file.is_file():
            return file
    return None


def _segment(
    seg: Any,
    out: Path,
    profile: Profile,
    fps: int,
    lut: Path | None,
    story: bool,
    brand: Brand,
    work: Path,
    doc: AssDoc,
) -> None:
    w, h = profile.width, profile.height
    vf = [
        f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos:out_range=tv",
        f"crop={w}:{h}",
        f"fps={fps}",
    ]
    if lut is not None:
        vf.append(f"lut3d=file='{ff.escape_filter_path(lut)}'")
    if story and profile.grain:
        vf.append("noise=alls=5:allf=t")
    vf += ["setsar=1", "format=yuv420p"]
    args: list[str | Path] = ["-ss", f"{seg.src_start:.3f}", "-t", f"{seg.duration:.3f}", "-i", seg.clip]
    if seg.overlay:
        card = work / "overlays" / f"{seg.shot_id}.png"
        layout = graphics.overlay_card(brand, seg.overlay, card)
        small = card.with_name(f"{seg.shot_id}-{w}.png")
        Image.open(card).resize((w, h), Image.Resampling.LANCZOS).save(small)
        rise = max(2, int(h * 0.02))
        graph = (
            f"[0:v]{','.join(vf[:-1])}[base];"
            f"[1:v]format=rgba,fade=in:st=0:d=0.25:alpha=1[card];"
            f"[base][card]overlay=x=0:y='{rise}*max(0,1-t/0.3)':shortest=1,format=yuv420p[v]"
        )
        args += ["-loop", "1", "-t", f"{seg.duration:.3f}", "-i", small, "-filter_complex", graph, "-map", "[v]"]
        start = seg.out_start + 0.15
        end = seg.out_start + seg.duration
        texts = [str(x) for x in seg.overlay.get("lines", [])][: len(layout.lines)]
        highlight = str(seg.overlay.get("highlight", ""))
        for (x, y), text in zip(layout.lines, texts, strict=False):
            doc.at(start, end, x, y, text)
        if layout.button and highlight:
            bx0, by0, bx1, by1 = layout.button
            doc.at(start, end, (bx0 + bx1) // 2, (by0 + by1) // 2, highlight)
    else:
        args += ["-vf", ",".join(vf)]
    args += [
        "-an",
        "-c:v",
        "libx264",
        "-crf",
        str(profile.seg_crf),
        "-preset",
        "veryfast",
        "-pix_fmt",
        "yuv420p",
        "-color_range",
        "tv",
        "-r",
        str(fps),
        out,
    ]
    ff.run(args)


def _audio(
    plan: CutPlan, work: Path, assets: Path, kind: str, seed: str, music_gain: float = 1.0
) -> tuple[Path, Path, tuple[float, float] | None]:
    total = plan.total_s
    rate = 48000
    stem = work / f"{plan.name}-voice.wav"
    inputs: list[str | Path] = []
    chains: list[str] = []
    for i, line in enumerate(plan.lines):
        inputs += ["-i", line.file]
        chains.append(
            f"[{i}:a]aresample={rate},aformat=channel_layouts=mono,adelay={int(line.start * 1000)}:all=1[l{i}]"
        )
    n = len(plan.lines)
    if n:
        mixin = "".join(f"[l{i}]" for i in range(n))
        graph = ";".join(
            [*chains, f"{mixin}amix=inputs={n}:normalize=0:dropout_transition=0,apad,atrim=0:{total:.3f}[a]"]
        )
        ff.run([*inputs, "-filter_complex", graph, "-map", "[a]", "-ar", str(rate), "-ac", "1", stem])
    else:
        ff.run(["-f", "lavfi", "-i", f"anullsrc=r={rate}:cl=mono", "-t", f"{total:.3f}", stem])
    span = (plan.lines[0].start, plan.lines[-1].end) if plan.lines else None

    talk = [(max(0.0, ln.start - 0.15), ln.end + 0.2) for ln in plan.lines]
    duck = "+".join(f"between(t,{a:.2f},{b:.2f})" for a, b in talk) or "0"
    swell = f"between(t,{plan.climax_t - 0.3:.2f},{plan.climax_t + 2.5:.2f})" if plan.climax_t is not None else "0"
    level = MUSIC_LEVEL * max(0.3, min(2.0, music_gain))
    vol = f"{level:.3f}*(1-{1 - DUCK:.3f}*gt({duck},0))*(1+{SWELL - 1:.2f}*gt({swell},0))"
    mix_in: list[str | Path] = ["-i", stem]
    parts = ["[0:a]aresample=48000,aformat=channel_layouts=mono[v]"]
    labels = ["[v]"]
    idx = 1
    music = _music(assets, kind, seed)
    if music is not None:
        mix_in += ["-stream_loop", "-1", "-i", music]
        parts.append(
            f"[{idx}:a]aresample=48000,aformat=channel_layouts=mono,atrim=0:{total:.3f},asetpts=PTS-STARTPTS,"
            f"volume='{vol}':eval=frame,afade=t=in:d=0.4,afade=t=out:st={max(0.0, total - 1.2):.2f}:d=1.2[m]"
        )
        labels.append("[m]")
        idx += 1
    mix_in += ["-f", "lavfi", "-t", f"{total:.3f}", "-i", "anoisesrc=color=brown:amplitude=0.02:seed=11"]
    parts.append(f"[{idx}:a]aresample=48000,lowpass=f=500,volume=0.35[r]")
    labels.append("[r]")
    idx += 1
    for k, (t, name) in enumerate(plan.sfx):
        file = _sfx(assets, name)
        if file is None or t >= total:
            continue
        mix_in += ["-i", file]
        parts.append(
            f"[{idx}:a]aresample=48000,aformat=channel_layouts=mono,volume=0.5,adelay={int(t * 1000)}:all=1[s{k}]"
        )
        labels.append(f"[s{k}]")
        idx += 1
    graph = ";".join(
        [
            *parts,
            f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:dropout_transition=0,"
            f"alimiter=limit=0.89,apad,atrim=0:{total:.3f}[out]",
        ]
    )
    raw = work / f"{plan.name}-mix-raw.wav"
    ff.run([*mix_in, "-filter_complex", graph, "-map", "[out]", "-ar", "48000", "-ac", "1", raw])
    final = work / f"{plan.name}-mix.wav"
    _loudnorm(raw, final, total)
    return final, stem, span


def _loudnorm(src: Path, dest: Path, total: float) -> None:
    import json
    import re

    log = ff.analyse(["-i", src, "-af", "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json"])
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", log, re.S)
    if not m:
        ff.run(["-i", src, "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", dest])
        return
    d = json.loads(m.group(0))
    measured = (
        f"measured_I={d['input_i']}:measured_TP={d['input_tp']}:measured_LRA={d['input_lra']}:"
        f"measured_thresh={d['input_thresh']}:offset={d['target_offset']}:linear=true"
    )
    ff.run(
        [
            "-i",
            src,
            "-af",
            f"loudnorm=I=-14:TP=-1.5:LRA=11:{measured},aresample=48000,apad,atrim=0:{total:.3f}",
            "-ar",
            "48000",
            dest,
        ]
    )


def render_cut(
    plan: CutPlan,
    *,
    brand: Brand,
    assets: Path,
    fonts: Path,
    work: Path,
    dest: Path,
    kind: str,
    title: str,
    profile: Profile,
    keywords: set[str],
    seed: str,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Render one cut. ``options`` are the closed set of QA edit fixes: music_gain, caption_raise, caption_chars."""
    opts = options or {}
    folder = work / f"cut-{plan.name}"
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    lut = next(iter(sorted((assets / "luts").glob("*.cube"))), None)
    doc = AssDoc(brand, caption_raise=int(opts.get("caption_raise", 0)))
    segs: list[Path] = []
    for i, seg in enumerate(plan.shots):
        out = folder / f"seg{i:03d}.mp4"
        _segment(seg, out, profile, plan.fps, lut, kind == "story", brand, folder, doc)
        segs.append(out)
    if plan.endcard_s > 0:
        end = graphics.endcard_frames(
            brand, folder / "endcard", plan.endcard_s, plan.fps, (profile.width, profile.height)
        )
        segs.append(end)
    listing = folder / "concat.txt"
    listing.write_text("".join(f"file '{p.resolve().as_posix()}'\n" for p in segs), encoding="utf-8")
    raw = folder / "video-raw.mp4"
    ff.run(["-f", "concat", "-safe", "0", "-i", listing, "-c", "copy", raw])

    words = caption_words(plan)
    doc.captions(words, keywords=keywords, max_chars=int(opts.get("caption_chars", 30)))
    first = plan.shots[0]
    if plan.hook_text.strip():
        doc.on_screen(0.0, max(1.5, first.duration), plan.hook_text)
    for seg in plan.shots:
        if seg.on_screen_text.strip() and not (seg is first and seg.on_screen_text == plan.hook_text):
            doc.on_screen(seg.out_start, seg.out_start + seg.duration, seg.on_screen_text)
    t = plan.content_s
    for item in plan.endcard:
        doc.end_card(t, brand.data["wordmark_text"] if item == "wordmark" else item)
        t += 2.0
    ass_file = doc.write(folder / "text.ass")

    mix, stem, span = _audio(plan, folder, assets, kind, seed, float(opts.get("music_gain", 1.0)))
    maxrate = int(min(12_000_000, MAX_FILE_MB * 8_000_000 / max(plan.total_s, 1.0) * 0.85))
    vf = f"ass=filename='{ff.escape_filter_path(ass_file)}':fontsdir='{ff.escape_filter_path(fonts)}'"
    dest.parent.mkdir(parents=True, exist_ok=True)
    ff.run(
        [
            "-i",
            raw,
            "-i",
            mix,
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-crf",
            str(profile.final_crf),
            "-preset",
            profile.preset,
            "-profile:v",
            "high",
            "-maxrate",
            str(maxrate),
            "-bufsize",
            str(maxrate * 2),
            "-pix_fmt",
            "yuv420p",
            "-color_range",
            "tv",
            "-r",
            str(plan.fps),
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-t",
            f"{plan.total_s:.3f}",
            "-movflags",
            "+faststart",
            "-metadata",
            f"title={title}",
            "-metadata",
            f"comment={brand.data['disclosure']}",
            "-metadata",
            "description=AI-generated video. Made with real generated motion clips.",
            dest,
        ]
    )
    colours = colours_in(ass_file.read_text(encoding="utf-8")) | set(brand.used)
    holds = [(s.out_start, s.out_start + s.duration) for s in plan.shots if s.hold]
    return {
        "cut": plan.name,
        "file": dest,
        "sha256": sha256_file(dest),
        "duration": plan.total_s,
        "spans": plan.spans(),
        "holds": holds,
        "voice_stem": stem,
        "voice_span": span,
        "colours": sorted(colours),
        "ass": ass_file,
        "lines": [{"id": ln.line_id, "start": ln.start, "end": ln.end} for ln in plan.lines],
    }


def thumbnail(
    brand: Brand, source: Path, title: str, accent_word: str | None, fonts: Path, work: Path, dest: Path
) -> dict[str, Any]:
    base = graphics.thumbnail_base(brand, source, work / "thumb-base.png")
    doc = AssDoc(brand)
    doc.title(title, accent_word)
    doc.at(0, 10, 540, 1920 - 150, brand.data["wordmark_text"], style="Caption", fade=0)
    ass_file = doc.write(work / "thumb.ass")
    vf = f"ass=filename='{ff.escape_filter_path(ass_file)}':fontsdir='{ff.escape_filter_path(fonts)}'"
    dest.parent.mkdir(parents=True, exist_ok=True)
    ff.run(["-i", base, "-vf", vf, "-frames:v", "1", "-q:v", "1", dest])
    return {
        "file": dest,
        "sha256": sha256_file(dest),
        "colours": sorted(colours_in(ass_file.read_text(encoding="utf-8")) | set(brand.used)),
    }
