"""Cut planning: which shots, which part of each clip (cut on motion), where every line of speech lands.

- Reel cut = shots flagged ``reel``; full cut = every shot (made only when the full video is longer than 60 s).
- Narrated videos: lines follow the beats; when the speech needs more time than the picture, shots are stretched
  inside the footage the iPad actually generated (never by freezing or zooming).
- Stories: a spoken line starts 0.25 s before the cut to its shot (J-cut), so sound leads the picture.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pipeline.qa.motion import best_window

J_CUT_S = 0.25
LINE_GAP_S = 0.12
MAX_NARRATION_GAP_S = 0.9


class PlanError(ValueError):
    pass


@dataclass
class ShotSeg:
    shot_id: str
    clip: Path
    beat_id: str
    purpose: str
    duration: float
    available: float
    src_start: float = 0.0
    out_start: float = 0.0
    hold: bool = False
    camera: str = ""
    on_screen_text: str = ""
    overlay: dict[str, Any] | None = None
    speaking_line: str | None = None


@dataclass
class LineSeg:
    line_id: str
    file: Path
    start: float
    duration: float
    words: list[dict[str, Any]]
    character: str | None
    beat_id: str

    @property
    def end(self) -> float:
        return self.start + self.duration


@dataclass
class CutPlan:
    name: str
    fps: int
    shots: list[ShotSeg]
    lines: list[LineSeg]
    content_s: float
    endcard: list[str]
    endcard_s: float
    climax_t: float | None
    rehook_t: float | None
    hook_text: str
    sfx: list[tuple[float, str]] = field(default_factory=list)

    @property
    def total_s(self) -> float:
        return self.content_s + self.endcard_s

    def spans(self) -> list[tuple[str, float, float]]:
        return [(s.shot_id, s.out_start, s.out_start + s.duration) for s in self.shots]


def quantise(seconds: float, fps: int) -> float:
    return max(1, round(seconds * fps)) / fps


def build(
    name: str,
    kind: str,
    script: dict[str, Any],
    shotlist: dict[str, Any],
    clips: dict[str, Path],
    motion: dict[str, dict[str, Any]],
    voice: dict[str, Any],
    voice_dir: Path,
    fps: int,
) -> CutPlan:
    beats = {b["id"]: b for b in script["beats"]}
    selected = [s for s in shotlist["shots"] if name == "full" or s["reel"]]
    if not selected:
        raise PlanError(f"no shots for the {name} cut")
    segs: list[ShotSeg] = []
    for s in selected:
        info = motion.get(s["id"], {})
        available = max(0.3, float(info.get("duration", s["duration_edit_s"])) - 0.15)
        segs.append(
            ShotSeg(
                shot_id=s["id"],
                clip=clips[s["id"]],
                beat_id=s["beat_id"],
                purpose=beats[s["beat_id"]]["purpose"],
                duration=min(float(s["duration_edit_s"]), available),
                available=available,
                hold=bool(s.get("hold")),
                camera=s["motion"]["camera"],
                on_screen_text=s.get("on_screen_text", ""),
                overlay=s.get("overlay"),
                speaking_line=(s.get("speaking") or {}).get("line_id"),
            )
        )
    in_cut = {s.beat_id for s in segs}
    lines = [ln for ln in voice["lines"] if ln["beat_id"] in in_cut]
    _layout(segs, fps)
    placed, short = _fit(segs, lines, voice_dir, fps, story=kind == "story")
    if short > 0.05:
        total = sum(s.duration for s in segs)
        raise PlanError(
            f"the {name} cut needs {total + short:.1f} s for speech but the generated footage gives "
            f"{total:.1f} s; regenerate longer shots or shorten lines"
        )
    for seg in segs:
        diffs = motion.get(seg.shot_id, {}).get("diffs") or []
        clip_fps = float(motion.get(seg.shot_id, {}).get("fps", 16) or 16)
        start = best_window(diffs, clip_fps, seg.duration)
        seg.src_start = max(0.0, min(start, seg.available + 0.15 - seg.duration))
    content = sum(s.duration for s in segs)
    climax = next((s.out_start for s in segs if s.purpose == "climax"), None)
    rehook = next((s.out_start for s in segs if s.purpose == "rehook"), None)
    if rehook is None and script.get("rehook"):
        target = float(script["rehook"]["at_s"])
        rehook = min((s.out_start for s in segs), key=lambda t: abs(t - target))
    endcard = list(script["ending"]["end_card"])
    endcard_s = 2.0 * len(endcard)
    sfx: list[tuple[float, str]] = []
    for prev, seg in itertools.pairwise(segs):
        if seg.camera == "whip pan" or prev.camera == "whip pan":
            sfx.append((max(0.0, seg.out_start - 0.2), "whoosh"))
    if rehook is not None:
        sfx.append((max(0.0, rehook - 0.15), "whoosh"))
        sfx.append((rehook, "hit"))
    if climax is not None:
        sfx.append((climax, "hit"))
    sfx.append((content, "hit"))
    return CutPlan(
        name,
        fps,
        segs,
        placed,
        content,
        endcard,
        endcard_s,
        climax,
        rehook,
        script["hook"].get("on_screen_text", ""),
        sorted(set(sfx)),
    )


def _layout(segs: list[ShotSeg], fps: int) -> None:
    t = 0.0
    for seg in segs:
        seg.duration = quantise(seg.duration, fps)
        seg.out_start = t
        t += seg.duration


def _shortfall(
    segs: list[ShotSeg], lines: list[dict[str, Any]], voice_dir: Path, fps: int, *, story: bool
) -> tuple[list[LineSeg], float]:
    _layout(segs, fps)
    placed = _place_lines(segs, lines, voice_dir, story=story)
    needed = max((p.end for p in placed), default=0.0) + 0.35
    return placed, needed - sum(s.duration for s in segs)


def _fit(
    segs: list[ShotSeg], lines: list[dict[str, Any]], voice_dir: Path, fps: int, *, story: bool
) -> tuple[list[LineSeg], float]:
    """Use more of each clip's real footage until the speech fits. Lines start at their beat, so lengthening an
    early shot only pushes later lines back; shots are tried from the end backwards and a change is kept only
    when it shrinks the shortfall. Never slows, loops or freezes footage: a shot never runs past its clip."""
    placed, short = _shortfall(segs, lines, voice_dir, fps, story=story)
    for _ in range(4 * len(segs) + 8):
        if short <= 0.05:
            break
        improved = False
        for seg in reversed(segs):
            if seg.hold or seg.available - seg.duration <= 0.02:
                continue
            old = seg.duration
            seg.duration = min(seg.available, old + short)
            trial, trial_short = _shortfall(segs, lines, voice_dir, fps, story=story)
            if trial_short < short - 1e-3:
                placed, short, improved = trial, trial_short, True
                break
            seg.duration = old
        if not improved:
            break
    placed, short = _shortfall(segs, lines, voice_dir, fps, story=story)
    return placed, short


def _place_lines(segs: list[ShotSeg], lines: list[dict[str, Any]], voice_dir: Path, *, story: bool) -> list[LineSeg]:
    beat_start: dict[str, float] = {}
    for seg in segs:
        beat_start.setdefault(seg.beat_id, seg.out_start)
    shot_for_line = {seg.speaking_line: seg for seg in segs if seg.speaking_line}
    placed: list[LineSeg] = []
    prev_end = 0.0
    for line in lines:
        want = beat_start.get(line["beat_id"], prev_end)
        seg = shot_for_line.get(line["id"])
        if story and seg is not None:
            want = max(0.0, seg.out_start - (J_CUT_S if seg.out_start > 0 else 0.0))
        start = max(want, prev_end + (LINE_GAP_S if placed else 0.0))
        if not story and placed:
            # narration never leaves more than ~0.9 s of silence (QA: no silence > 1.2 s in narration)
            start = min(start, prev_end + MAX_NARRATION_GAP_S)
        placed.append(
            LineSeg(
                line["id"],
                voice_dir / line["file"],
                round(start, 3),
                float(line["duration"]),
                line["words"],
                line.get("character"),
                line["beat_id"],
            )
        )
        prev_end = start + float(line["duration"])
    return placed


def caption_words(plan: CutPlan) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for line in plan.lines:
        for w in line.words:
            out.append({"w": w["w"], "start": line.start + float(w["start"]), "end": line.start + float(w["end"])})
    return out
