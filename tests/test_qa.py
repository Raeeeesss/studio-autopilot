"""QA log parsers and the real-motion check on real clips (made with ffmpeg test sources)."""

from __future__ import annotations

from pathlib import Path

import pytest

from pipeline import ff
from pipeline.clips import ClipError, frames_pack_to_mp4
from pipeline.qa import motion, parsers
from pipeline.testkit import make_clip

FREEZE_LOG = """
[freezedetect @ 0x1] lavfi.freezedetect.freeze_start: 2.5
[freezedetect @ 0x1] lavfi.freezedetect.freeze_duration: 1.2
[freezedetect @ 0x1] lavfi.freezedetect.freeze_end: 3.7
[freezedetect @ 0x1] lavfi.freezedetect.freeze_start: 9.0
"""


def test_freeze_parser_closes_open_freeze_at_the_end() -> None:
    spans = parsers.freezes(FREEZE_LOG, total=10.0)
    assert [(s.start, s.end) for s in spans] == [(2.5, 3.7), (9.0, 10.0)]


def test_black_silence_and_loudness_parsers() -> None:
    assert [(s.start, s.end) for s in parsers.blacks("black_start:0 black_end:0.6 black_duration:0.6")] == [(0.0, 0.6)]
    log = "silence_start: 4.0\nsilence_end: 5.5 | silence_duration: 1.5\nsilence_start: 8.2\n"
    assert [(s.start, s.end) for s in parsers.silences(log, 9.0)] == [(4.0, 5.5), (8.2, 9.0)]
    summary = "Summary:\n\n  Integrated loudness:\n    I:         -14.3 LUFS\n    Threshold: -24.5 LUFS\n"
    assert parsers.integrated_lufs(summary) == -14.3
    assert parsers.integrated_lufs("nothing here") is None


@pytest.fixture(scope="module")
def clips(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    folder = tmp_path_factory.mktemp("clips")
    return {
        "moving": make_clip(folder / "moving.mp4", 49, 24, seed=2),
        "frozen": make_clip(folder / "frozen.mp4", 49, 24, frozen=True, seed=2),
        "short_frozen": make_clip(folder / "short.mp4", 21, 24, frozen=True, seed=3),
    }


def test_real_motion_passes_and_a_frozen_clip_fails(clips: dict[str, Path]) -> None:
    moving = motion.judge(motion.measure(clips["moving"]), hold=False, threshold=0.6)
    assert moving.ok, moving.reasons
    frozen = motion.judge(motion.measure(clips["frozen"]), hold=False, threshold=0.6)
    assert not frozen.ok
    assert any("frozen" in r or "mean frame difference" in r for r in frozen.reasons)


def test_hold_is_exempt_only_up_to_one_second(clips: dict[str, Path]) -> None:
    short = motion.measure(clips["short_frozen"])
    assert short.duration <= 1.0
    assert motion.judge(short, hold=True, threshold=0.6).ok
    long = motion.measure(clips["frozen"])
    verdict = motion.judge(long, hold=True, threshold=0.6)
    assert not verdict.ok and any("at most 1.0 s" in r for r in verdict.reasons)


def test_frame_pack_checks(tmp_path: Path) -> None:
    pack = make_clip(tmp_path / "pack.json", 17, 16, seed=4, as_frames=True)
    info = frames_pack_to_mp4(pack, tmp_path / "out.mp4", tmp_path / "scratch")
    assert info["frames"] == 17 and ff.duration(tmp_path / "out.mp4") > 0.9
    (tmp_path / "few.json").write_text('{"fps": 16, "frames": ["a", "b"]}', encoding="utf-8")
    with pytest.raises(ClipError, match="fewer than 5 frames"):
        frames_pack_to_mp4(tmp_path / "few.json", tmp_path / "x.mp4", tmp_path / "scratch")
    (tmp_path / "bad.json").write_text(
        '{"fps": 16, "frames": ["aGVsbG8=", "aGVsbG8=", "aGVsbG8=", "aGVsbG8=", "aGVsbG8="]}', encoding="utf-8"
    )
    with pytest.raises(ClipError, match="not a PNG or JPEG"):
        frames_pack_to_mp4(tmp_path / "bad.json", tmp_path / "x.mp4", tmp_path / "scratch")


def test_end_card_moves_for_real(tmp_path: Path) -> None:
    from pipeline.brand import Brand
    from pipeline.config import Paths
    from pipeline.edit import graphics
    from pipeline.testkit import REPO

    brand = Brand.load(Paths(REPO))
    card = graphics.endcard_frames(brand, tmp_path / "end", 2.0, 24, (270, 480))
    stats = motion.measure(card)
    verdict = motion.judge(stats, hold=False, threshold=0.6)
    assert verdict.ok, verdict.reasons
    log = ff.analyse(["-i", card, "-vf", "freezedetect=n=-50dB:d=0.5"])
    assert "freeze_start" not in log
