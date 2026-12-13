"""Edit plan: speech is fitted to real footage by using more of each clip (never slow-motion, loops or freezes)."""

from __future__ import annotations

from pathlib import Path

import pytest

from pipeline.edit import plan as planlib


def _inputs(clip_seconds: tuple[float, float], line_seconds: tuple[float, float]) -> tuple:
    script = {
        "beats": [{"id": "b1", "purpose": "hook"}, {"id": "b2", "purpose": "payoff"}],
        "hook": {"on_screen_text": "Two branches"},
        "ending": {"end_card": ["wordmark"]},
    }
    shot = {
        "reel": True,
        "hold": False,
        "on_screen_text": "",
        "overlay": None,
        "speaking": None,
        "motion": {"camera": "fixed camera"},
    }
    shotlist = {
        "shots": [
            {**shot, "id": "s1", "beat_id": "b1", "duration_edit_s": 2.0},
            {**shot, "id": "s2", "beat_id": "b2", "duration_edit_s": 2.0},
        ]
    }
    clips = {"s1": Path("s1.mp4"), "s2": Path("s2.mp4")}
    motion = {
        sid: {"duration": secs, "fps": 24, "diffs": [2.0] * int(secs * 24)}
        for sid, secs in zip(("s1", "s2"), clip_seconds, strict=True)
    }
    words = [{"w": "x", "start": 0.0, "end": 0.3}]
    voice = {
        "lines": [
            {"id": "l1", "beat_id": "b1", "file": "l1.wav", "duration": line_seconds[0], "words": words},
            {"id": "l2", "beat_id": "b2", "file": "l2.wav", "duration": line_seconds[1], "words": words},
        ]
    }
    return script, shotlist, clips, motion, voice


def test_long_last_line_is_fitted_by_using_more_real_footage() -> None:
    script, shotlist, clips, motion, voice = _inputs((4.0, 3.0), (1.0, 2.8))
    cut = planlib.build("reel", "skill", script, shotlist, clips, motion, voice, Path("voice"), 24)
    total = sum(s.duration for s in cut.shots)
    last_end = max(line.start + line.duration for line in cut.lines)
    assert total >= last_end + 0.3
    for seg in cut.shots:
        assert seg.duration <= seg.available + 1 / 24 + 1e-6, "a shot never runs past its real clip"
        assert seg.src_start + seg.duration <= motion[seg.shot_id]["duration"] + 1e-6


def test_impossible_fit_asks_for_longer_clips_instead_of_freezing() -> None:
    script, shotlist, clips, motion, voice = _inputs((2.2, 2.2), (1.0, 6.0))
    with pytest.raises(planlib.PlanError, match="regenerate longer shots"):
        planlib.build("reel", "skill", script, shotlist, clips, motion, voice, Path("voice"), 24)
