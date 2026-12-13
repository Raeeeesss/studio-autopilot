"""Technical QA of a finished cut (playbook section 9 + ROCDUERT rules).

duration in range · no black > 0.5 s · no frozen segment > 1.0 s · no silence > 1.2 s (narration stem for
narrated videos, the final mix for stories) · -16 to -13 LUFS · A/V sync ±0.1 s · no repeated identical shots ·
1080x1920, 24/30 fps, H.264 · graphics colours only from the brand palette · AI disclosure in the metadata.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pipeline import ff
from pipeline.brand import off_palette
from pipeline.qa import parsers


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


@dataclass
class TechReport:
    cut: str
    checks: list[Check] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(c.ok for c in self.checks)

    def add(self, name: str, ok: bool, detail: str) -> None:
        self.checks.append(Check(name, ok, detail))

    def as_dict(self) -> dict[str, Any]:
        return {
            "cut": self.cut,
            "passed": self.passed,
            "checks": [{"name": c.name, "ok": c.ok, "detail": c.detail} for c in self.checks],
        }


def dhash(path: Path, at: float) -> int:
    """64-bit difference hash of the frame at ``at`` seconds (9x8 grey pixels through ffmpeg)."""
    raw = path.with_suffix(f".dh{int(at * 1000)}.gray")
    ff.run(
        [
            "-ss",
            f"{at:.3f}",
            "-i",
            path,
            "-frames:v",
            "1",
            "-vf",
            "scale=9:8:flags=area,format=gray",
            "-f",
            "rawvideo",
            raw,
        ]
    )
    data = raw.read_bytes()
    raw.unlink(missing_ok=True)
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (1 if data[row * 9 + col] > data[row * 9 + col + 1] else 0)
    return bits


def check_cut(
    video: Path,
    *,
    cut: str,
    duration_range: tuple[float, float],
    qa: dict[str, Any],
    shot_spans: list[tuple[str, float, float]],
    hold_spans: list[tuple[float, float]],
    narration_stem: Path | None,
    narration_span: tuple[float, float] | None,
    graphics_colours: set[str],
    palette: set[str],
    expect_size: tuple[int, int],
    disclosure: str,
) -> TechReport:
    report = TechReport(cut)
    info = ff.probe(video)
    total = float(info.get("format", {}).get("duration", 0) or 0)
    lo, hi = duration_range
    report.add("duration", lo - 0.05 <= total <= hi + 0.05, f"{total:.2f} s (allowed {lo:.0f}-{hi:.0f} s)")

    v = ff.stream(info, "video") or {}
    a = ff.stream(info, "audio") or {}
    size_ok = (int(v.get("width", 0)), int(v.get("height", 0))) == expect_size
    report.add(
        "format",
        size_ok and v.get("codec_name") == "h264" and v.get("pix_fmt") == "yuv420p",
        f"{v.get('width')}x{v.get('height')} {v.get('codec_name')} {v.get('pix_fmt')}",
    )
    fps = ff.fps_of(info)
    report.add("frame rate", round(fps) in (24, 25, 30), f"{fps:.2f} fps")
    comment = str(info.get("format", {}).get("tags", {}).get("comment", ""))
    report.add("AI disclosure metadata", disclosure.lower() in comment.lower(), comment[:80] or "missing")

    log = ff.analyse(["-i", video, "-an", "-vf", "blackdetect=d=0.5:pic_th=0.98"])
    black = [s for s in parsers.blacks(log) if s.duration > float(qa["black_max_s"])]
    report.add("black frames", not black, ", ".join(f"{s.start:.1f}-{s.end:.1f}s" for s in black) or "none > 0.5 s")

    log = ff.analyse(["-i", video, "-an", "-vf", f"freezedetect=n={qa['freeze_noise_db']}dB:d={qa['freeze_max_s']}"])
    frozen = []
    for s in parsers.freezes(log, total):
        if s.duration <= float(qa["freeze_max_s"]):
            continue
        if any(h0 - 0.05 <= s.start and s.end <= h1 + 0.05 for h0, h1 in hold_spans):
            continue
        frozen.append(s)
    report.add(
        "frozen segments", not frozen, ", ".join(f"{s.start:.1f}-{s.end:.1f}s" for s in frozen) or "none > 1.0 s"
    )

    if narration_stem is not None and narration_span is not None:
        nlog = ff.analyse(["-i", narration_stem, "-af", f"silencedetect=n=-45dB:d={qa['silence_max_s']}"])
        stem_total = ff.duration(narration_stem)
        gaps = [
            s
            for s in parsers.silences(nlog, stem_total)
            if s.start > narration_span[0] + 0.05 and s.end < narration_span[1] - 0.05
        ]
        report.add(
            "narration silence", not gaps, ", ".join(f"{s.start:.1f}-{s.end:.1f}s" for s in gaps) or "none > 1.2 s"
        )
    else:
        mlog = ff.analyse(["-i", video, "-vn", "-af", f"silencedetect=n=-55dB:d={qa['silence_max_s']}"])
        gaps = [s for s in parsers.silences(mlog, total) if s.end < total - 0.1]
        report.add("dead air", not gaps, ", ".join(f"{s.start:.1f}-{s.end:.1f}s" for s in gaps) or "none > 1.2 s")

    llog = ff.analyse(["-i", video, "-vn", "-af", "ebur128=framelog=quiet"])
    lufs = parsers.integrated_lufs(llog)
    ok = lufs is not None and float(qa["lufs_min"]) <= lufs <= float(qa["lufs_max"])
    report.add("loudness", ok, f"{lufs} LUFS (allowed {qa['lufs_min']} to {qa['lufs_max']})")

    vdur = float(v.get("duration", total) or total)
    adur = float(a.get("duration", 0) or 0)
    vstart = float(v.get("start_time", 0) or 0)
    astart = float(a.get("start_time", 0) or 0)
    drift = max(abs(vdur - adur), abs(vstart - astart))
    report.add("A/V sync", bool(a) and drift <= float(qa["av_sync_max_s"]), f"streams differ by {drift:.3f} s")

    hashes: list[tuple[str, int]] = []
    for shot_id, start, end in shot_spans:
        hashes.append((shot_id, dhash(video, (start + end) / 2)))
    repeats = []
    for i, (sa, ha) in enumerate(hashes):
        for sb, hb in hashes[i + 1 :]:
            if bin(ha ^ hb).count("1") <= 2:
                repeats.append(f"{sa}~{sb}")
    report.add("repeated identical shots", not repeats, ", ".join(repeats) or "none")

    bad = off_palette(graphics_colours, palette)
    report.add(
        "brand colours", not bad, f"off-palette: {bad}" if bad else f"{len(graphics_colours)} colours, all in palette"
    )
    return report
