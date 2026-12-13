"""Owner rule of 2026-12-13: realistic live-action video and the most natural free voice.

- every picture/motion prompt gets the photorealistic look, and drawn/animated/rendered looks are sent back;
- series characters without reference frames get a reference sheet from the bible, kept for later episodes;
- online (Gemini) voice lines are cached, and a free-tier 429 is "later", never a crash or a paid retry.
"""

from __future__ import annotations

import io
import urllib.error
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from pipeline import series, stages, textcheck
from pipeline.config import Paths
from pipeline.github import LocalReleases
from pipeline.jsonio import write_json
from pipeline.tasks import creative
from pipeline.voice import backends
from pipeline.voice.backends import GeminiBackend, VoiceRateLimited
from pipeline.voice.render import ReleaseLineCache, line_key, synth_line


def test_realism_look_is_added_once() -> None:
    once = textcheck.ensure_realism("Arjun at his desk at night, rain on the window.")
    assert once.startswith("Arjun at his desk at night, rain on the window, photorealistic")
    assert textcheck.ensure_realism(once) == once
    motion = textcheck.ensure_realism("he looks up slowly", motion=True)
    assert motion.endswith(textcheck.REALISM_MOTION)
    # the look words themselves never trip the other prompt rules
    assert textcheck.contains_any(textcheck.REALISM_KEYFRAME, textcheck.BANNED_PROMPT_WORDS) == []
    assert textcheck.contains_any(textcheck.REALISM_KEYFRAME, textcheck.LIKENESS_WORDS) == []
    assert textcheck.stylized_words(textcheck.REALISM_KEYFRAME, textcheck.REALISM_MOTION) == []


def test_drawn_or_rendered_looks_are_sent_back() -> None:
    assert textcheck.stylized_words("cartoon style boy on a scooter") == ["cartoon*"]
    assert "3d render*" in textcheck.stylized_words("3D rendered office, soft light")
    assert textcheck.stylized_words("anime girl in the rain") == ["anime"]
    assert textcheck.stylized_words("stylized product shot") == ["stylized"]
    # ordinary film words are fine
    for ok in (
        "a man painting a wall in Thrissur",
        "clay pots at a market stall",
        "curtains drawn, morning light",
        "a sketchbook on the table",
    ):
        assert textcheck.stylized_words(ok) == [], ok
    problems = creative._likeness_problems("s3", "a cartoon office", "camera pushes in")
    assert len(problems) == 1 and "realistic" in problems[0]


def test_every_spec_sent_to_the_ipad_gets_the_look() -> None:
    spec = {
        "keyframe": {"mode": "edit", "prompt": "Sreedevi folding clothes by the window", "refs": ["Sreedevi"]},
        "motion": {"prompt": "she pauses and looks outside", "camera": "fixed camera"},
        "negative_prompt": "blurry",
    }
    out = stages._with_look(spec)
    assert "photorealistic live-action film still" in out["keyframe"]["prompt"]
    assert out["motion"]["prompt"].endswith(textcheck.REALISM_MOTION)
    assert "cartoon" in out["negative_prompt"] and "3d render" in out["negative_prompt"]
    assert out["keyframe"]["refs"] == ["Sreedevi"] and out["motion"]["camera"] == "fixed camera"
    assert spec["keyframe"]["prompt"] == "Sreedevi folding clothes by the window"  # the input is not changed
    assert stages._with_look(out) == out


def _series(root: Path, characters: list[dict[str, Any]]) -> Paths:
    paths = Paths(root)
    write_json(
        paths.series / "demo" / "bible.json",
        {"name": "demo", "dialogue_language": "en", "characters": characters, "next_episode": 1},
    )
    return paths


def test_series_without_frames_is_ready_when_the_bible_describes_the_faces(tmp_path: Path) -> None:
    paths = _series(
        tmp_path,
        [
            {"name": "Arjun", "main": True, "description": "a 24-year-old man from Kerala, thin glasses"},
            {"name": "Meera", "main": True, "description": ""},
        ],
    )
    ok, why = series.story_readiness(paths, "demo")
    assert not ok and "Meera" in why and "Arjun" not in why
    refs = paths.series / "demo" / "refs"
    refs.mkdir(parents=True)
    (refs / "meera-generated-2026-12-15.png").write_bytes(b"png")
    assert series.story_readiness(paths, "demo") == (True, "ready")
    # the owner's own frame always comes before a generated sheet
    (refs / "meera.jpg").write_bytes(b"jpg")
    assert series.character_refs(paths, "demo", "Meera")[0].endswith("refs/meera.jpg")


def test_line_cache_asks_the_online_voice_once(tmp_path: Path) -> None:
    class FakeOnline:
        name = "gemini"
        calls = 0

        def synth(self, text: str, cfg: dict[str, Any]) -> tuple[np.ndarray, int]:
            FakeOnline.calls += 1
            return np.full(2400, 0.25, dtype=np.float32), 24000

    cache = ReleaseLineCache(LocalReleases(tmp_path / "releases"), "clips-2026-12-15")
    cfg = {"backend": "gemini", "voice": "Kore", "style": "warm"}
    first = synth_line(FakeOnline(), "നമസ്കാരം", cfg, cache, tmp_path / "w1")
    again = synth_line(FakeOnline(), "നമസ്കാരം", cfg, ReleaseLineCache(cache.releases, cache.tag), tmp_path / "w2")
    assert FakeOnline.calls == 1
    assert again[1] == first[1] == 24000 and again[0].size == first[0].size
    # a different voice or text is a different line
    assert line_key("നമസ്കാരം", cfg) != line_key("നമസ്കാരം", {**cfg, "voice": "Puck"})
    synth_line(FakeOnline(), "വേറെ", cfg, cache, tmp_path / "w1")
    assert FakeOnline.calls == 2


def test_gemini_free_tier_limit_is_later_not_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def refuse(*_a: Any, **_k: Any) -> Any:
        raise urllib.error.HTTPError("https://generativelanguage.googleapis.com", 429, "quota", {}, io.BytesIO())  # type: ignore[arg-type]

    monkeypatch.setattr(backends.urllib.request, "urlopen", refuse)
    with pytest.raises(VoiceRateLimited):
        GeminiBackend(key="test-key").synth("ഹലോ", {"voice": "Kore"})
    assert issubclass(VoiceRateLimited, backends.VoiceError)


def test_tab_setup_carries_the_current_installer() -> None:
    root = Path(__file__).resolve().parent.parent
    code = (root / "ipad" / "install.js").read_text(encoding="utf-8").rstrip("\n")
    guide = (root / "TAB_SETUP.md").read_text(encoding="utf-8")
    assert f"```js\n{code}\n```" in guide
    # the installer talks to GitHub only, and keeps the token in the Keychain
    assert "127.0.0.1" not in code and 'Keychain.set("autopilot_github_token"' in code
    assert all(u.startswith("https://api.github.com/") for u in __import__("re").findall(r"https://[^`\"' ]+", code))
