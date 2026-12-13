"""The real-motion check (hard rule 1): every shot must really move.

Two measurements on the clip (at its native frame rate, before any retiming):
- ffmpeg ``freezedetect`` (noise -50 dB, 1.0 s): any frozen span longer than 1.0 s fails;
- mean frame difference: ``tblend=difference`` + ``signalstats`` gives the mean absolute luma change between
  consecutive frames (0-255). Below the threshold = a still-looking shot. A shot also fails when more than half
  of its frame pairs are near-still.
Only a shot planned as ``hold`` and at most 1.0 s long is exempt.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pipeline import ff
from pipeline.qa import parsers

NEAR_STILL = 0.25


@dataclass
class MotionStats:
    mean_diff: float
    diffs: list[float]
    freeze_spans: list[tuple[float, float]]
    duration: float
    still_fraction: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "mean_diff": round(self.mean_diff, 3),
            "still_fraction": round(self.still_fraction, 3),
            "freeze_spans": [[round(a, 2), round(b, 2)] for a, b in self.freeze_spans],
            "duration": round(self.duration, 3),
        }


@dataclass
class MotionVerdict:
    ok: bool
    reasons: list[str] = field(default_factory=list)
    stats: dict[str, Any] = field(default_factory=dict)


def measure(
    clip: Path, *, start: float | None = None, length: float | None = None, noise_db: float = -50
) -> MotionStats:
    args: list[str | Path] = []
    if start is not None:
        args += ["-ss", f"{start:.3f}"]
    if length is not None:
        args += ["-t", f"{length:.3f}"]
    args += ["-i", clip, "-an"]
    total = length if length is not None else ff.duration(clip) - (start or 0.0)
    freeze_log = ff.analyse([*args, "-vf", f"freezedetect=n={noise_db}dB:d=1.0"])
    diff_log = ff.analyse(
        [*args, "-vf", "format=gray,tblend=all_mode=difference,signalstats,metadata=print:key=lavfi.signalstats.YAVG"]
    )
    diffs = parsers.yavg_values(diff_log)
    spans = [(s.start, s.end) for s in parsers.freezes(freeze_log, total)]
    mean = sum(diffs) / len(diffs) if diffs else 0.0
    still = sum(1 for d in diffs if d < NEAR_STILL) / len(diffs) if diffs else 1.0
    return MotionStats(mean, diffs, spans, total, still)


def judge(stats: MotionStats, *, hold: bool, threshold: float, freeze_max: float = 1.0) -> MotionVerdict:
    reasons: list[str] = []
    if hold and stats.duration <= 1.0 + 1e-6:
        return MotionVerdict(True, ["planned hold <= 1.0 s"], stats.as_dict())
    if hold:
        reasons.append(f"a hold shot may last at most 1.0 s (this one is {stats.duration:.2f} s)")
    for a, b in stats.freeze_spans:
        if b - a > freeze_max:
            reasons.append(f"frozen from {a:.2f} s to {b:.2f} s")
    if len(stats.diffs) < 4:
        reasons.append("too few frames to be a motion clip")
    if stats.mean_diff < threshold:
        reasons.append(f"mean frame difference {stats.mean_diff:.2f} is below {threshold} (still-looking shot)")
    if stats.still_fraction > 0.5:
        reasons.append(f"{stats.still_fraction:.0%} of frames are near-still")
    return MotionVerdict(not reasons, reasons, stats.as_dict())


def best_window(diffs: list[float], fps: float, length: float, skip_s: float = 0.15) -> float:
    """Start time of the ``length``-second window with the most motion (cut on motion), skipping the first frames."""
    if not diffs or fps <= 0:
        return 0.0
    window = max(1, round(length * fps))
    first = round(skip_s * fps)
    last = len(diffs) - window
    if last <= first:
        return max(0.0, min(skip_s, (len(diffs) + 1) / fps - length))
    best_i, best_sum = first, -1.0
    running = sum(diffs[first : first + window])
    for i in range(first, last + 1):
        if i > first:
            running += diffs[i + window - 1] - diffs[i - 1]
        if running > best_sum:
            best_i, best_sum = i, running
    return best_i / fps
